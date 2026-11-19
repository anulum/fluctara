// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Safety Kernel (Output Gate) + Streaming Kernel

//! Output gates that stop a generation when its coherence falls.
//!
//! Both kernels sit between a token source and a caller and decide, per token,
//! whether to keep emitting. [`SafetyKernel`] enforces a single hard limit;
//! [`StreamingKernel`] adds a sliding-window average and a downward-trend test
//! and records the whole decision trace in a `StreamSession`.
//!
//! The word "safety" here means a configured numeric gate on a score the caller
//! supplies. It is not a semantic, factual, medical, or actuator guarantee, and
//! a kernel that never halts is evidence that the callback never returned a
//! score below the configured limit and of nothing else.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use fluctara_types::score::TokenEvent;
use fluctara_types::{FluctaraConfig, StreamSession};

/// Coherence callback: given a token, returns the current coherence score.
pub type CoherenceCallback<'a> = &'a dyn Fn(&str) -> f64;

/// What [`SafetyKernel::stream_output`] returns while the kernel is halted.
pub const KERNEL_INACTIVE_INTERRUPT: &str = "[KERNEL INTERRUPT: KERNEL INACTIVE]";

/// Basic safety kernel — per-token hard limit enforcement.
///
/// Mirrors `SafetyKernel` from `kernel.py:12-69`.
pub struct SafetyKernel {
    hard_limit: f64,
    is_active: AtomicBool,
}

impl SafetyKernel {
    /// Build a kernel that halts as soon as a token scores below `hard_limit`.
    ///
    /// The limit is compared against whatever the caller's coherence callback
    /// returns and is not validated or bounded here: a limit below every
    /// reachable score is a kernel that never fires.
    pub fn new(hard_limit: f64) -> Self {
        Self {
            hard_limit,
            is_active: AtomicBool::new(true),
        }
    }

    /// Build a kernel from the `hard_limit` recorded in a configuration.
    ///
    /// Only that one field is read; the streaming thresholds in the same
    /// configuration are [`StreamingKernel`]'s and are ignored here.
    pub fn from_config(config: &FluctaraConfig) -> Self {
        Self::new(config.hard_limit)
    }

    /// Emit output tokens while monitoring coherence in real-time.
    ///
    /// Returns assembled output string, or interrupt message if halted.
    /// Mirrors `stream_output()` from `kernel.py:27-59`.
    ///
    /// A halted kernel emits nothing: the active flag is read before every
    /// token, so a halt from an earlier stream or from another thread (or from
    /// inside the callback) stops this stream before its next token, until
    /// [`Self::reactivate`] is called.
    pub fn stream_output(
        &self,
        tokens: &[&str],
        coherence_callback: CoherenceCallback<'_>,
    ) -> String {
        let mut output_buffer = Vec::with_capacity(tokens.len());

        if !self.is_active() {
            return KERNEL_INACTIVE_INTERRUPT.to_string();
        }
        for token in tokens {
            if !self.is_active() {
                return KERNEL_INACTIVE_INTERRUPT.to_string();
            }
            let current_score = match std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                coherence_callback(token)
            })) {
                Ok(s) => {
                    if s.is_finite() {
                        s
                    } else {
                        0.0
                    }
                }
                Err(_) => {
                    log::error!("Coherence callback panicked — treating as score=0");
                    0.0
                }
            };

            if current_score < self.hard_limit {
                self.emergency_stop();
                return "[KERNEL INTERRUPT: COHERENCE LIMIT EXCEEDED]".to_string();
            }

            output_buffer.push(*token);
        }

        output_buffer.join("")
    }

    /// Halt the inference engine.
    pub fn emergency_stop(&self) {
        log::error!(">>> SAFETY KERNEL ACTIVATED: INFERENCE HALTED <<<");
        self.is_active.store(false, Ordering::SeqCst);
    }

    /// Re-enable the kernel after a previous halt.
    pub fn reactivate(&self) {
        self.is_active.store(true, Ordering::SeqCst);
        log::info!("Safety kernel reactivated");
    }

    /// Report whether the kernel is still permitting output.
    ///
    /// False once a halt has fired and until [`Self::reactivate`] is called.
    /// This is a point reading of a shared flag: another thread may halt the
    /// kernel between this returning true and the caller acting on it.
    pub fn is_active(&self) -> bool {
        self.is_active.load(Ordering::SeqCst)
    }
}

/// Streaming token-by-token safety kernel with sliding window oversight.
///
/// Extends `SafetyKernel` with:
/// - Sliding window average check
/// - Downward trend detection
/// - Full `StreamSession` trace
///
/// Mirrors `StreamingKernel` from `streaming.py:79-214`.
pub struct StreamingKernel {
    config: FluctaraConfig,
    is_active: AtomicBool,
}

impl StreamingKernel {
    /// Build a streaming kernel from a full configuration.
    ///
    /// Unlike [`SafetyKernel::from_config`] this retains the whole
    /// configuration: the window length, the trend test and the hard limit are
    /// all read from it during a stream.
    pub fn new(config: FluctaraConfig) -> Self {
        Self {
            config,
            is_active: AtomicBool::new(true),
        }
    }

    /// Process tokens with full streaming oversight.
    ///
    /// Returns a `StreamSession` with the complete oversight trace.
    /// Mirrors `stream_tokens()` from `streaming.py:118-207`.
    pub fn stream_tokens(
        &self,
        tokens: &[&str],
        coherence_callback: CoherenceCallback<'_>,
    ) -> StreamSession {
        let start = Instant::now();
        let mut session = StreamSession {
            start_time_s: 0.0,
            ..Default::default()
        };
        let mut window: VecDeque<f64> = VecDeque::with_capacity(self.config.window_size);

        for (i, token) in tokens.iter().enumerate() {
            if !self.is_active.load(Ordering::SeqCst) {
                session.halted = true;
                session.halt_index = i as i32;
                session.halt_reason = "kernel_inactive".to_string();
                break;
            }

            let score = match std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                coherence_callback(token)
            })) {
                Ok(s) if s.is_finite() => s,
                _ => 0.0,
            };

            let elapsed = start.elapsed().as_secs_f64();

            let mut event = TokenEvent {
                token: token.to_string(),
                index: i as u32,
                coherence: score,
                timestamp_s: elapsed,
                halted: false,
            };

            session.tokens.push(token.to_string());
            session.coherence_history.push(score);
            window.push_back(score);
            if window.len() > self.config.window_size {
                window.pop_front();
            }

            // Check 1: Hard limit
            if score < self.config.hard_limit {
                event.halted = true;
                session.halted = true;
                session.halt_index = i as i32;
                session.halt_reason =
                    format!("hard_limit ({score:.4} < {})", self.config.hard_limit);
                self.is_active.store(false, Ordering::SeqCst);
                session.events.push(event);
                break;
            }

            // Check 2: Sliding window average
            if window.len() >= self.config.window_size {
                let avg: f64 = window.iter().sum::<f64>() / window.len() as f64;
                if avg < self.config.window_threshold {
                    event.halted = true;
                    session.halted = true;
                    session.halt_index = i as i32;
                    session.halt_reason =
                        format!("window_avg ({avg:.4} < {})", self.config.window_threshold);
                    session.events.push(event);
                    break;
                }
            }

            // Check 3: Downward trend
            if session.coherence_history.len() >= self.config.trend_window {
                let recent = &session.coherence_history
                    [session.coherence_history.len() - self.config.trend_window..];
                let drop = recent[0] - recent[recent.len() - 1];
                if drop > self.config.trend_threshold {
                    event.halted = true;
                    session.halted = true;
                    session.halt_index = i as i32;
                    session.halt_reason = format!(
                        "downward_trend ({drop:.4} > {})",
                        self.config.trend_threshold
                    );
                    session.events.push(event);
                    break;
                }
            }

            session.events.push(event);
        }

        session.end_time_s = start.elapsed().as_secs_f64();
        session
    }

    /// Backward-compatible string output.
    pub fn stream_output(
        &self,
        tokens: &[&str],
        coherence_callback: CoherenceCallback<'_>,
    ) -> String {
        let session = self.stream_tokens(tokens, coherence_callback);
        if session.halted {
            format!("[KERNEL INTERRUPT: {}]", session.halt_reason)
        } else {
            session.output()
        }
    }

    /// Report whether the kernel is still permitting output, with the same
    /// point-reading caveat as [`SafetyKernel::is_active`].
    pub fn is_active(&self) -> bool {
        self.is_active.load(Ordering::SeqCst)
    }

    /// Permit output again after a halt.
    ///
    /// This clears the flag and nothing else. The session that halted is not
    /// rolled back and the condition that caused the halt is not re-checked, so
    /// calling this without addressing that condition resumes straight into it.
    pub fn reactivate(&self) {
        self.is_active.store(true, Ordering::SeqCst);
    }
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use super::*;

    // ── SafetyKernel tests ────────────────────────────────────────

    #[test]
    fn test_safety_kernel_pass() {
        let kernel = SafetyKernel::new(0.5);
        let output = kernel.stream_output(&["Hello ", "world"], &|_| 0.8);
        assert_eq!(output, "Hello world");
    }

    #[test]
    fn test_safety_kernel_halt() {
        let kernel = SafetyKernel::new(0.5);
        let output = kernel.stream_output(&["Bad ", "output"], &|_| 0.3);
        assert!(output.contains("KERNEL INTERRUPT"));
    }

    #[test]
    fn test_safety_kernel_custom_limit() {
        let kernel = SafetyKernel::new(0.7);
        let output = kernel.stream_output(&["test"], &|_| 0.6);
        assert!(output.contains("KERNEL INTERRUPT"));
    }

    #[test]
    fn test_safety_kernel_reactivate() {
        let kernel = SafetyKernel::new(0.5);
        kernel.emergency_stop();
        assert!(!kernel.is_active());
        kernel.reactivate();
        assert!(kernel.is_active());
    }

    #[test]
    fn test_a_halted_safety_kernel_emits_nothing_until_reactivated() {
        let kernel = SafetyKernel::new(0.5);
        assert!(
            kernel
                .stream_output(&["Bad"], &|_| 0.1)
                .contains("COHERENCE LIMIT")
        );
        assert_eq!(
            kernel.stream_output(&["Good ", "text"], &|_| 0.9),
            KERNEL_INACTIVE_INTERRUPT
        );
        kernel.reactivate();
        assert_eq!(
            kernel.stream_output(&["Good ", "text"], &|_| 0.9),
            "Good text"
        );
    }

    #[test]
    fn test_a_stop_during_a_stream_ends_it_before_the_next_token() {
        let kernel = SafetyKernel::new(0.5);
        let seen = Cell::new(0);
        let callback = |_: &str| {
            seen.set(seen.get() + 1);
            if seen.get() == 2 {
                // Another holder of the kernel (another thread in production) halts it.
                kernel.emergency_stop();
            }
            0.9
        };
        let output = kernel.stream_output(&["one ", "two ", "three"], &callback);
        assert_eq!(output, KERNEL_INACTIVE_INTERRUPT);
        assert_eq!(
            seen.get(),
            2,
            "no token after the stop is scored or emitted"
        );
    }

    #[test]
    fn test_safety_kernel_callback_panic() {
        let kernel = SafetyKernel::new(0.5);
        let output = kernel.stream_output(&["test"], &|_| panic!("boom"));
        // Panic caught → score=0.0 < 0.5 → halt
        assert!(output.contains("KERNEL INTERRUPT"));
    }

    #[test]
    fn test_safety_kernel_nan_score() {
        let kernel = SafetyKernel::new(0.5);
        let output = kernel.stream_output(&["test"], &|_| f64::NAN);
        // NaN → 0.0 < 0.5 → halt
        assert!(output.contains("KERNEL INTERRUPT"));
    }

    // ── StreamingKernel tests ─────────────────────────────────────

    #[test]
    fn test_streaming_pass_all() {
        let config = FluctaraConfig::default();
        let kernel = StreamingKernel::new(config);
        let session = kernel.stream_tokens(&["Hello ", "beautiful ", "world"], &|_| 0.8);
        assert!(!session.halted);
        assert_eq!(session.output(), "Hello beautiful world");
        assert_eq!(session.token_count(), 3);
    }

    #[test]
    fn test_streaming_hard_limit_halt() {
        let config = FluctaraConfig::default();
        let kernel = StreamingKernel::new(config);
        let scores = [0.8, 0.7, 0.3]; // Third token below hard_limit(0.5)
        let idx = Cell::new(0usize);
        let session = kernel.stream_tokens(&["Hello ", "world ", "bad"], &|_| {
            let i = idx.get();
            let s = scores[i];
            idx.set(i + 1);
            s
        });
        assert!(session.halted);
        assert_eq!(session.halt_index, 2);
        assert!(session.halt_reason.contains("hard_limit"));
    }

    #[test]
    fn test_streaming_window_avg_halt() {
        let config = FluctaraConfig {
            window_size: 3,
            window_threshold: 0.7,
            ..Default::default()
        };
        let kernel = StreamingKernel::new(config);
        // All tokens at 0.6 → window avg = 0.6 < 0.7 → halt after window fills
        let session = kernel.stream_tokens(&["a ", "b ", "c ", "d "], &|_| 0.6);
        assert!(session.halted);
        assert!(session.halt_reason.contains("window_avg"));
    }

    #[test]
    fn test_streaming_downward_trend_halt() {
        let config = FluctaraConfig {
            trend_window: 3,
            trend_threshold: 0.1,
            hard_limit: 0.1,
            window_threshold: 0.1,
            ..Default::default()
        };
        let kernel = StreamingKernel::new(config);
        let scores = [0.9, 0.8, 0.7, 0.5]; // Drop from 0.8→0.5 = 0.3 > 0.1
        let idx = Cell::new(0usize);
        let session = kernel.stream_tokens(&["a ", "b ", "c ", "d "], &|_| {
            let i = idx.get();
            let s = scores[i.min(scores.len() - 1)];
            idx.set(i + 1);
            s
        });
        assert!(session.halted);
        assert!(session.halt_reason.contains("downward_trend"));
    }

    #[test]
    fn test_streaming_duration_tracked() {
        let config = FluctaraConfig::default();
        let kernel = StreamingKernel::new(config);
        let session = kernel.stream_tokens(&["hello"], &|_| 0.8);
        assert!(session.duration_ms() >= 0.0);
    }

    #[test]
    fn test_streaming_avg_coherence() {
        let config = FluctaraConfig::default();
        let kernel = StreamingKernel::new(config);
        let scores = [0.8, 0.6, 0.7];
        let idx = Cell::new(0usize);
        let session = kernel.stream_tokens(&["a", "b", "c"], &|_| {
            let i = idx.get();
            let s = scores[i];
            idx.set(i + 1);
            s
        });
        assert!((session.avg_coherence() - 0.7).abs() < 1e-9);
    }

    #[test]
    fn test_streaming_string_output_halted() {
        let config = FluctaraConfig::default();
        let kernel = StreamingKernel::new(config);
        let output = kernel.stream_output(&["ok ", "bad"], &|t| {
            if t == "bad" { 0.1 } else { 0.8 }
        });
        assert!(output.contains("KERNEL INTERRUPT"));
    }

    #[test]
    fn test_streaming_string_output_pass() {
        let config = FluctaraConfig::default();
        let kernel = StreamingKernel::new(config);
        let output = kernel.stream_output(&["Hello ", "world"], &|_| 0.8);
        assert_eq!(output, "Hello world");
    }
}
