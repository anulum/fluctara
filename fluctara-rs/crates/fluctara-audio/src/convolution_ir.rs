// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Non-Uniform Gardner Partitioned Overlap-Save FFT Convolver & Synthetic Modal IRs

//! Canonical real-time non-uniform Gardner (1995) partitioned overlap-save FFT
//! convolver (`128`-frame `AudioWorklet`-safe blocks, zero added latency, bounded
//! IR length `<= 8 s` at `48 kHz`) with precomputed pure-`libm` radix-2 FFT
//! twiddle tables, $H_\infty$ peak-spectral-magnitude real-time gain bounding,
//! and EBU R128 loudness-compensated offline wet/dry mixing.
//!
//! Designed as Fluctara's single shared partitioned convolution kernel for both
//! contemplative archaeoacoustic chamber simulation and binaural HRTF rendering.
//! Bundled presets are explicitly synthetic modal room-acoustics models
//! (`field_recording = false`); archival third-party impulse responses are never
//! fabricated or misattributed.

use std::f64::consts::{PI, TAU};

use crate::ebu::{integrated_loudness, true_peak_linear_at_rate, ungated_loudness};

/// Real-time audio quantum size in frames (matches the `128`-frame WebAudio quantum).
pub const CONVOLUTION_BLOCK_SIZE: usize = 128;
/// Head-stage overlap-save FFT transform length (`2 * CONVOLUTION_BLOCK_SIZE`).
pub const CONVOLUTION_FFT_SIZE: usize = 256;
/// Maximum admitted impulse-response duration in seconds (`8.0 s`).
pub const MAX_IR_DURATION_SECONDS: f64 = 8.0;
/// Maximum admitted impulse-response length in samples (`8 s` at `48 kHz`).
pub const MAX_IR_SAMPLES: usize = 384_000;
/// Maximum admitted true-peak ceiling in dBTP for loudness-compensated offline convolution.
pub const CONVOLUTION_CEILING_DBTP: f64 = -1.0;

// 4-stage Gardner non-uniform partition geometry (exact disjoint cover of [0, 384_000]):
//   Stage 0: B =  128 (FFT   256), offset      0, up to  8 partitions -> [0,      1_024)
//   Stage 1: B =  512 (FFT  1024), offset  1_024, up to  6 partitions -> [1_024,  4_096)
//   Stage 2: B = 2048 (FFT  4096), offset  4_096, up to  6 partitions -> [4_096, 16_384)
//   Stage 3: B = 8192 (FFT 16384), offset 16_384, up to 45 partitions -> [16_384, 385_024)
const HEAD_MAX_SAMPLES: usize = 1_024;

#[derive(Debug, Clone, Copy, Default)]
struct Complex {
    re: f64,
    im: f64,
}

impl Complex {
    #[inline]
    const fn new(re: f64, im: f64) -> Self {
        Self { re, im }
    }

    #[inline]
    fn mul(self, rhs: Self) -> Self {
        Self {
            re: self.re * rhs.re - self.im * rhs.im,
            im: self.re * rhs.im + self.im * rhs.re,
        }
    }

    #[inline]
    fn add(self, rhs: Self) -> Self {
        Self {
            re: self.re + rhs.re,
            im: self.im + rhs.im,
        }
    }

    #[inline]
    fn sub(self, rhs: Self) -> Self {
        Self {
            re: self.re - rhs.re,
            im: self.im - rhs.im,
        }
    }
}

/// Precomputed bit-reversal indices and radix-2 butterfly twiddle tables for
/// deterministic pure-`libm` cross-target FFT/IFFT with zero transcendentals
/// inside real-time audio blocks.
#[derive(Debug, Clone)]
struct FftPlan {
    size: usize,
    bit_rev: Vec<usize>,
    /// Stage twiddles packed sequentially for stage lengths `2, 4, ..., size`
    /// (total `size - 1` forward twiddle factors `exp(-i * 2*pi*k / len)`).
    fwd_twiddles: Vec<Complex>,
}

impl FftPlan {
    fn new(size: usize) -> Self {
        debug_assert!(size.is_power_of_two() && size >= 2);
        let mut bit_rev = vec![0_usize; size];
        let mut j = 0_usize;
        for slot in &mut bit_rev {
            *slot = j;
            let mut bit = size >> 1;
            while (j & bit) != 0 {
                j ^= bit;
                bit >>= 1;
            }
            j ^= bit;
        }

        let mut fwd_twiddles = Vec::with_capacity(size - 1);
        let mut len = 2_usize;
        while len <= size {
            let half = len >> 1;
            let step = -TAU / (len as f64);
            for k in 0..half {
                let (sin_a, cos_a) = libm::sincos(step * (k as f64));
                fwd_twiddles.push(Complex::new(cos_a, sin_a));
            }
            len <<= 1;
        }

        Self {
            size,
            bit_rev,
            fwd_twiddles,
        }
    }

    #[inline]
    fn transform_in_place(&self, buf: &mut [Complex], inverse: bool) {
        let n = self.size;
        debug_assert_eq!(buf.len(), n);
        for (i, &rev) in self.bit_rev.iter().enumerate() {
            if i < rev {
                buf.swap(i, rev);
            }
        }

        let mut tw_offset = 0_usize;
        let mut len = 2_usize;
        while len <= n {
            let half = len >> 1;
            let stage_tw = &self.fwd_twiddles[tw_offset..tw_offset + half];
            for start in (0..n).step_by(len) {
                for (k, &tw) in stage_tw.iter().enumerate() {
                    let w = if inverse {
                        Complex::new(tw.re, -tw.im)
                    } else {
                        tw
                    };
                    let u = buf[start + k];
                    let v = buf[start + k + half].mul(w);
                    buf[start + k] = u.add(v);
                    buf[start + k + half] = u.sub(v);
                }
            }
            tw_offset += half;
            len <<= 1;
        }

        if inverse {
            let inv_n = 1.0 / (n as f64);
            for c in buf.iter_mut() {
                c.re *= inv_n;
                c.im *= inv_n;
            }
        }
    }
}

/// One uniform head stage (`block = 128`, `fft = 256`) covering IR `[0, 1024)`.
#[derive(Debug, Clone)]
struct HeadStage {
    plan: FftPlan,
    partitions: Vec<Vec<Complex>>,
    fdl: Vec<Vec<Complex>>,
    fdl_head: usize,
    prev_input: [f64; CONVOLUTION_BLOCK_SIZE],
    work: Vec<Complex>,
    accum: Vec<Complex>,
}

impl HeadStage {
    fn new(ir_head: &[f32]) -> Self {
        let plan = FftPlan::new(CONVOLUTION_FFT_SIZE);
        let num_partitions = ir_head.len().div_ceil(CONVOLUTION_BLOCK_SIZE).max(1);
        let mut partitions = Vec::with_capacity(num_partitions);
        for p in 0..num_partitions {
            let mut spec = vec![Complex::default(); CONVOLUTION_FFT_SIZE];
            let start = p * CONVOLUTION_BLOCK_SIZE;
            let end = (start + CONVOLUTION_BLOCK_SIZE).min(ir_head.len());
            for (idx, &tap) in ir_head[start..end].iter().enumerate() {
                spec[idx] = Complex::new(f64::from(tap), 0.0);
            }
            plan.transform_in_place(&mut spec, false);
            partitions.push(spec);
        }
        let fdl = vec![vec![Complex::default(); CONVOLUTION_FFT_SIZE]; num_partitions];
        Self {
            plan,
            partitions,
            fdl,
            fdl_head: 0,
            prev_input: [0.0; CONVOLUTION_BLOCK_SIZE],
            work: vec![Complex::default(); CONVOLUTION_FFT_SIZE],
            accum: vec![Complex::default(); CONVOLUTION_FFT_SIZE],
        }
    }

    fn reset(&mut self) {
        for slot in &mut self.fdl {
            slot.fill(Complex::default());
        }
        self.fdl_head = 0;
        self.prev_input = [0.0; CONVOLUTION_BLOCK_SIZE];
    }

    fn process_quantum(&mut self, input: &[f32], output: &mut [f64; CONVOLUTION_BLOCK_SIZE]) {
        for (i, &sample) in input.iter().enumerate().take(CONVOLUTION_BLOCK_SIZE) {
            self.work[i] = Complex::new(self.prev_input[i], 0.0);
            let x = f64::from(sample);
            self.work[CONVOLUTION_BLOCK_SIZE + i] = Complex::new(x, 0.0);
            self.prev_input[i] = x;
        }
        self.plan.transform_in_place(&mut self.work, false);
        self.fdl[self.fdl_head].copy_from_slice(&self.work);

        self.accum.fill(Complex::default());
        let p_count = self.partitions.len();
        for (p, h_spec) in self.partitions.iter().enumerate() {
            let slot = (self.fdl_head + p_count - p) % p_count;
            let x_spec = &self.fdl[slot];
            for k in 0..CONVOLUTION_FFT_SIZE {
                let prod = x_spec[k].mul(h_spec[k]);
                self.accum[k].re += prod.re;
                self.accum[k].im += prod.im;
            }
        }
        self.plan.transform_in_place(&mut self.accum, true);

        for (dst, c) in output
            .iter_mut()
            .zip(&self.accum[CONVOLUTION_BLOCK_SIZE..CONVOLUTION_FFT_SIZE])
        {
            *dst = c.re;
        }

        self.fdl_head += 1;
        if self.fdl_head >= p_count {
            self.fdl_head = 0;
        }
    }
}

/// One non-uniform Gardner tail stage with block size `B = quanta_per_block * 128`,
/// FFT size `2 * B`, and IR start offset `2 * B` (exact 2-block causal delay so
/// partition MACs, IFFT, and forward FFT are spread across distinct quanta with
/// zero added latency and bounded per-quantum worst-case cost).
#[derive(Debug, Clone)]
struct TailStage {
    block_size: usize,
    fft_size: usize,
    quanta_per_block: usize,
    ifft_quantum: usize,
    plan: FftPlan,
    partitions: Vec<Vec<Complex>>,
    fdl: Vec<Vec<Complex>>,
    /// Index of the most recently stored input block `X_{m-1}` in `fdl`.
    fdl_latest: usize,
    in_prev: Vec<f64>,
    in_curr: Vec<f64>,
    out_ready: Vec<f64>,
    out_next: Vec<f64>,
    work: Vec<Complex>,
    accum: Vec<Complex>,
    sub_quantum: usize,
}

impl TailStage {
    fn new(ir_tail: &[f32], block_size: usize, ifft_quantum: usize) -> Self {
        let fft_size = block_size * 2;
        let quanta_per_block = block_size / CONVOLUTION_BLOCK_SIZE;
        debug_assert!(quanta_per_block >= 4);
        debug_assert!(ifft_quantum >= 1 && ifft_quantum + 1 < quanta_per_block);

        let plan = FftPlan::new(fft_size);
        let num_partitions = ir_tail.len().div_ceil(block_size);
        let mut partitions = Vec::with_capacity(num_partitions);
        for p in 0..num_partitions {
            let mut spec = vec![Complex::default(); fft_size];
            let start = p * block_size;
            let end = (start + block_size).min(ir_tail.len());
            for (idx, &tap) in ir_tail[start..end].iter().enumerate() {
                spec[idx] = Complex::new(f64::from(tap), 0.0);
            }
            plan.transform_in_place(&mut spec, false);
            partitions.push(spec);
        }
        let fdl = vec![vec![Complex::default(); fft_size]; num_partitions];
        Self {
            block_size,
            fft_size,
            quanta_per_block,
            ifft_quantum,
            plan,
            partitions,
            fdl,
            fdl_latest: 0,
            in_prev: vec![0.0; block_size],
            in_curr: vec![0.0; block_size],
            out_ready: vec![0.0; block_size],
            out_next: vec![0.0; block_size],
            work: vec![Complex::default(); fft_size],
            accum: vec![Complex::default(); fft_size],
            sub_quantum: 0,
        }
    }

    fn reset(&mut self) {
        for slot in &mut self.fdl {
            slot.fill(Complex::default());
        }
        self.fdl_latest = 0;
        self.in_prev.fill(0.0);
        self.in_curr.fill(0.0);
        self.out_ready.fill(0.0);
        self.out_next.fill(0.0);
        self.accum.fill(Complex::default());
        self.sub_quantum = 0;
    }

    fn process_quantum(&mut self, input: &[f32], output: &mut [f64; CONVOLUTION_BLOCK_SIZE]) {
        let r = self.sub_quantum;
        let offset = r * CONVOLUTION_BLOCK_SIZE;

        // 1. Emit precomputed slice for block `m` and stage incoming 128 samples.
        for i in 0..CONVOLUTION_BLOCK_SIZE {
            output[i] += self.out_ready[offset + i];
            self.in_curr[offset + i] = f64::from(input[i]);
        }

        // 2. Spread frequency-domain MACs for next block `Y_{m+1}` evenly across `0..ifft_quantum`.
        if r == 0 {
            self.accum.fill(Complex::default());
        }
        if r < self.ifft_quantum {
            let p_count = self.partitions.len();
            let p_start = (p_count * r) / self.ifft_quantum;
            let p_end = (p_count * (r + 1)) / self.ifft_quantum;
            for p in p_start..p_end {
                let slot = (self.fdl_latest + p_count - p) % p_count;
                let x_spec = &self.fdl[slot];
                let h_spec = &self.partitions[p];
                for k in 0..self.fft_size {
                    let prod = x_spec[k].mul(h_spec[k]);
                    self.accum[k].re += prod.re;
                    self.accum[k].im += prod.im;
                }
            }
        } else if r == self.ifft_quantum {
            // 3. Dedicated IFFT quantum for `Y_{m+1}` -> `out_next` (staggered across stages).
            self.plan.transform_in_place(&mut self.accum, true);
            for (dst, c) in self
                .out_next
                .iter_mut()
                .zip(&self.accum[self.block_size..self.fft_size])
            {
                *dst = c.re;
            }
        }

        // 4. Final quantum of block `m`: forward FFT of `[in_prev, in_curr]` -> FDL, swap outputs.
        if r + 1 == self.quanta_per_block {
            for i in 0..self.block_size {
                self.work[i] = Complex::new(self.in_prev[i], 0.0);
                self.work[self.block_size + i] = Complex::new(self.in_curr[i], 0.0);
            }
            self.plan.transform_in_place(&mut self.work, false);
            let p_count = self.partitions.len();
            self.fdl_latest = (self.fdl_latest + 1) % p_count;
            self.fdl[self.fdl_latest].copy_from_slice(&self.work);
            std::mem::swap(&mut self.in_prev, &mut self.in_curr);
            std::mem::swap(&mut self.out_ready, &mut self.out_next);
            self.sub_quantum = 0;
        } else {
            self.sub_quantum = r + 1;
        }
    }
}

/// Real-time single-channel non-uniform Gardner partitioned overlap-save FFT convolver.
///
/// Pre-allocates all stage partition spectra, precomputed FFT twiddle tables,
/// frequency-domain delay lines, and scratch arrays in [`Self::new`] so
/// [`Self::process_block_128`] performs zero heap allocations on the audio thread
/// with zero added latency and bounded per-quantum CPU time up to `8.0 s` (`384,000` samples).
#[derive(Debug, Clone)]
pub struct PartitionedConvolver {
    ir_len: usize,
    head: HeadStage,
    tails: Vec<TailStage>,
    mix_buf: [f64; CONVOLUTION_BLOCK_SIZE],
}

impl PartitionedConvolver {
    /// Construct a non-uniform Gardner partitioned overlap-save convolver from `ir`.
    ///
    /// # Errors
    /// Rejects empty impulse responses, lengths above [`MAX_IR_SAMPLES`],
    /// durations above [`MAX_IR_DURATION_SECONDS`] at `sample_rate_hz`,
    /// unsupported sample rates (`8_000..=192_000`), or non-finite taps.
    pub fn new(ir: &[f32], sample_rate_hz: u32) -> Result<Self, String> {
        if !(8_000..=192_000).contains(&sample_rate_hz) {
            return Err("sample_rate_hz must lie in 8000..=192000".into());
        }
        if ir.is_empty() {
            return Err("impulse response must be non-empty".into());
        }
        let max_by_rate = (MAX_IR_DURATION_SECONDS * f64::from(sample_rate_hz)).round() as usize;
        let cap = MAX_IR_SAMPLES.min(max_by_rate);
        if ir.len() > cap {
            return Err(format!(
                "impulse response length {} exceeds bound {} samples (<= 8 s / 384000)",
                ir.len(),
                cap
            ));
        }
        if ir.iter().any(|s| !s.is_finite()) {
            return Err("impulse response must contain only finite samples".into());
        }

        let head_end = ir.len().min(HEAD_MAX_SAMPLES);
        let head = HeadStage::new(&ir[..head_end]);

        // Staggered IFFT quanta: Stage 1 (r=1 mod 4), Stage 2 (r=10 mod 16), Stage 3 (r=56 mod 64)
        // never collide on the same quantum.
        const TAIL_SPECS: [(usize, usize, usize, usize); 3] = [
            (1_024, 4_096, 512, 1),
            (4_096, 16_384, 2_048, 10),
            (16_384, MAX_IR_SAMPLES, 8_192, 56),
        ];
        let mut tails = Vec::with_capacity(3);
        for (start, max_end, block_size, ifft_q) in TAIL_SPECS {
            if ir.len() > start {
                let end = ir.len().min(max_end);
                tails.push(TailStage::new(&ir[start..end], block_size, ifft_q));
            }
        }

        Ok(Self {
            ir_len: ir.len(),
            head,
            tails,
            mix_buf: [0.0; CONVOLUTION_BLOCK_SIZE],
        })
    }

    /// Return the length of the loaded impulse response in samples.
    pub fn ir_len(&self) -> usize {
        self.ir_len
    }

    /// Return the total number of FFT partitions across all active Gardner stages.
    pub fn num_partitions(&self) -> usize {
        self.head.partitions.len() + self.tails.iter().map(|t| t.partitions.len()).sum::<usize>()
    }

    /// Reset input overlap memory, stage buffers, and frequency-domain delay lines to zero.
    pub fn reset(&mut self) {
        self.head.reset();
        for tail in &mut self.tails {
            tail.reset();
        }
        self.mix_buf = [0.0; CONVOLUTION_BLOCK_SIZE];
    }

    /// Convolve one exact `128`-sample block into `output` with zero heap allocations.
    ///
    /// # Errors
    /// Rejects slice lengths other than [`CONVOLUTION_BLOCK_SIZE`] (`128`).
    pub fn process_block_128(&mut self, input: &[f32], output: &mut [f32]) -> Result<(), String> {
        if input.len() != CONVOLUTION_BLOCK_SIZE || output.len() != CONVOLUTION_BLOCK_SIZE {
            return Err("process_block_128 requires 128-sample input and output slices".into());
        }
        self.head.process_quantum(input, &mut self.mix_buf);
        for tail in &mut self.tails {
            tail.process_quantum(input, &mut self.mix_buf);
        }
        for (dst, &src) in output.iter_mut().zip(&self.mix_buf) {
            *dst = src as f32;
        }
        Ok(())
    }

    /// Convolve an arbitrary-length slice by padding the final partial block with zeros.
    pub fn process_slice(&mut self, input: &[f32]) -> Vec<f32> {
        let mut out = Vec::with_capacity(input.len());
        let mut in_blk = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
        let mut out_blk = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
        for chunk in input.chunks(CONVOLUTION_BLOCK_SIZE) {
            in_blk.fill(0.0);
            in_blk[..chunk.len()].copy_from_slice(chunk);
            let _ = self.process_block_128(&in_blk, &mut out_blk);
            out.extend_from_slice(&out_blk[..chunk.len()]);
        }
        out
    }
}

/// Compute a strict upper bound on the continuous-frequency $H_\infty$ peak magnitude
/// `sup_w |H(e^{jw})|` of a finite impulse response via zero-padded radix-2 FFT.
fn ir_peak_spectral_magnitude_bound(ir: &[f32]) -> f64 {
    if ir.len() <= 1 {
        return ir.first().map_or(0.0, |&s| f64::from(s).abs());
    }
    let target = (ir.len().saturating_mul(4)).clamp(1_024, 524_288);
    let n_fft = target.next_power_of_two().min(524_288);
    let plan = FftPlan::new(n_fft);
    let mut buf = vec![Complex::default(); n_fft];
    for (dst, &tap) in buf.iter_mut().zip(ir.iter()) {
        dst.re = f64::from(tap);
    }
    plan.transform_in_place(&mut buf, false);
    let mut max_sq = 0.0_f64;
    for c in &buf[..=(n_fft / 2)] {
        let mag_sq = c.re * c.re + c.im * c.im;
        if mag_sq > max_sq {
            max_sq = mag_sq;
        }
    }
    // Guard against inter-bin scalloping loss between adjacent DFT bins:
    // at >= 4x zero-padding worst-case sinc(1/8) = 0.9745 (1.03x covers it cleanly);
    // for 8 s IRs (n_fft = 524_288, ~1.36x zero-padding) 1.15x guards the narrower spacing.
    let scalloping_guard = if n_fft >= ir.len().saturating_mul(2) {
        1.04
    } else {
        1.15
    };
    libm::sqrt(max_sq) * scalloping_guard
}

/// Stereo non-uniform Gardner partitioned convolver with $H_\infty$-bounded wet/dry blending.
///
/// Normalises the wet convolution branch by `1 / max(H_inf(IR), rms_energy(IR))`
/// and combines dry and wet convexly (`(1 - wet_mix) * dry + wet_mix * wet_norm`),
/// guaranteeing `<= 0 dB` real-time modal gain at every sinusoid frequency so
/// resonant room modes can never cause sudden loudness jumps or clipping on the
/// AudioWorklet hot path.
#[derive(Debug, Clone)]
pub struct StereoPartitionedConvolver {
    left: PartitionedConvolver,
    right: PartitionedConvolver,
    wet_mix: f64,
    wet_norm_gain: f64,
    scratch_l: [f32; CONVOLUTION_BLOCK_SIZE],
    scratch_r: [f32; CONVOLUTION_BLOCK_SIZE],
}

impl StereoPartitionedConvolver {
    /// Construct a stereo partitioned convolver from `(ir_left, ir_right)` with
    /// $H_\infty$ peak-spectral-magnitude normalisation and `wet_mix` in `[0.0, 1.0]`.
    ///
    /// # Errors
    /// Rejects invalid impulse responses, mismatched IR lengths, silent IRs, or
    /// `wet_mix` outside `[0.0, 1.0]`.
    pub fn new(
        ir_left: &[f32],
        ir_right: &[f32],
        sample_rate_hz: u32,
        wet_mix: f64,
    ) -> Result<Self, String> {
        if ir_left.len() != ir_right.len() {
            return Err("stereo impulse response channels must have equal length".into());
        }
        if !wet_mix.is_finite() || !(0.0..=1.0).contains(&wet_mix) {
            return Err("wet_mix must lie in 0.0..=1.0".into());
        }
        let left = PartitionedConvolver::new(ir_left, sample_rate_hz)?;
        let right = PartitionedConvolver::new(ir_right, sample_rate_hz)?;

        let energy_l: f64 = ir_left.iter().map(|&s| f64::from(s) * f64::from(s)).sum();
        let energy_r: f64 = ir_right.iter().map(|&s| f64::from(s) * f64::from(s)).sum();
        let mean_energy = 0.5 * (energy_l + energy_r);
        if mean_energy <= 1e-18 {
            return Err("impulse response must have non-zero energy".into());
        }
        let h_inf = ir_peak_spectral_magnitude_bound(ir_left)
            .max(ir_peak_spectral_magnitude_bound(ir_right));
        let rms_gain = libm::sqrt(mean_energy);
        let wet_norm_gain = 1.0 / h_inf.max(rms_gain).max(1e-9);
        Ok(Self {
            left,
            right,
            wet_mix,
            wet_norm_gain,
            scratch_l: [0.0; CONVOLUTION_BLOCK_SIZE],
            scratch_r: [0.0; CONVOLUTION_BLOCK_SIZE],
        })
    }

    /// Return the configured wet mix in `[0.0, 1.0]`.
    pub fn wet_mix(&self) -> f64 {
        self.wet_mix
    }

    /// Return the $H_\infty$-bounded wet-branch normalisation scalar.
    pub fn wet_norm_gain(&self) -> f64 {
        self.wet_norm_gain
    }

    /// Update wet mix in `[0.0, 1.0]`.
    ///
    /// # Errors
    /// Rejects non-finite values or values outside `[0.0, 1.0]`.
    pub fn set_wet_mix(&mut self, wet_mix: f64) -> Result<(), String> {
        if !wet_mix.is_finite() || !(0.0..=1.0).contains(&wet_mix) {
            return Err("wet_mix must lie in 0.0..=1.0".into());
        }
        self.wet_mix = wet_mix;
        Ok(())
    }

    /// Reset left and right convolver histories.
    pub fn reset(&mut self) {
        self.left.reset();
        self.right.reset();
    }

    /// Process one exact `128`-frame stereo block in place with zero heap allocations.
    ///
    /// # Errors
    /// Rejects slice lengths other than `128`.
    pub fn process_stereo_block_128(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
    ) -> Result<(), String> {
        if left.len() != CONVOLUTION_BLOCK_SIZE || right.len() != CONVOLUTION_BLOCK_SIZE {
            return Err("process_stereo_block_128 requires 128-frame L and R slices".into());
        }
        self.left.process_block_128(left, &mut self.scratch_l)?;
        self.right.process_block_128(right, &mut self.scratch_r)?;

        let dry_g = 1.0 - self.wet_mix;
        let wet_g = self.wet_mix * self.wet_norm_gain;
        for i in 0..CONVOLUTION_BLOCK_SIZE {
            left[i] = (dry_g * f64::from(left[i]) + wet_g * f64::from(self.scratch_l[i])) as f32;
            right[i] = (dry_g * f64::from(right[i]) + wet_g * f64::from(self.scratch_r[i])) as f32;
        }
        Ok(())
    }
}

/// Result of offline EBU R128 loudness-compensated stereo IR convolution.
#[derive(Debug, Clone, PartialEq)]
pub struct ConvolvedStereoResult {
    /// Loudness-matched output left channel.
    pub left: Vec<f32>,
    /// Loudness-matched output right channel.
    pub right: Vec<f32>,
    /// Measured input dry loudness in LUFS.
    pub dry_lufs: f64,
    /// Measured output convolved loudness in LUFS (within `±0.5 LUFS` of `dry_lufs` unless ceiling-clamped).
    pub output_lufs: f64,
    /// Resulting output true peak in dBTP (`<= -1.0 dBTP`).
    pub output_true_peak_dbtp: f64,
    /// Scalar loudness compensation gain applied in dB.
    pub compensation_gain_db: f64,
}

/// Convolve stereo PCM with `(ir_left, ir_right)` at `wet_mix` and apply exact EBU R128
/// loudness compensation so convolution never raises integrated loudness (`±0.5 LUFS`) or
/// exceeds `-1.0 dBTP`.
///
/// # Errors
/// Rejects unsupported EBU rates (`44.1, 48, 88.2, 96, 192 kHz`), silent/empty inputs,
/// invalid IRs, or non-finite samples.
pub fn convolve_stereo_loudness_compensated(
    left: &[f32],
    right: &[f32],
    ir_left: &[f32],
    ir_right: &[f32],
    sample_rate_hz: u32,
    wet_mix: f64,
) -> Result<ConvolvedStereoResult, String> {
    if left.is_empty() || left.len() != right.len() {
        return Err("left and right channels must be non-empty and equal length".into());
    }
    if left.iter().chain(right.iter()).any(|s| !s.is_finite()) {
        return Err("audio samples must be finite".into());
    }
    let mut conv = StereoPartitionedConvolver::new(ir_left, ir_right, sample_rate_hz, wet_mix)?;

    let dry_channels = vec![left.to_vec(), right.to_vec()];
    let (dry_lufs, use_gated) = match integrated_loudness(&dry_channels, sample_rate_hz) {
        Some(v) => (v, true),
        None => (
            ungated_loudness(&dry_channels, sample_rate_hz)
                .ok_or_else(|| "cannot measure loudness of silent audio".to_string())?,
            false,
        ),
    };

    let n = left.len();
    let mut out_l = Vec::with_capacity(n);
    let mut out_r = Vec::with_capacity(n);
    let mut blk_l = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
    let mut blk_r = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
    let mut offset = 0_usize;
    while offset < n {
        let len = (n - offset).min(CONVOLUTION_BLOCK_SIZE);
        blk_l.fill(0.0);
        blk_r.fill(0.0);
        blk_l[..len].copy_from_slice(&left[offset..offset + len]);
        blk_r[..len].copy_from_slice(&right[offset..offset + len]);
        conv.process_stereo_block_128(&mut blk_l, &mut blk_r)?;
        out_l.extend_from_slice(&blk_l[..len]);
        out_r.extend_from_slice(&blk_r[..len]);
        offset += len;
    }

    let raw_channels = vec![out_l.clone(), out_r.clone()];
    let raw_lufs = if use_gated {
        integrated_loudness(&raw_channels, sample_rate_hz)
            .or_else(|| ungated_loudness(&raw_channels, sample_rate_hz))
    } else {
        ungated_loudness(&raw_channels, sample_rate_hz)
    }
    .ok_or_else(|| "convolved output is silent".to_string())?;

    let raw_tp = true_peak_linear_at_rate(&out_l, sample_rate_hz)?
        .max(true_peak_linear_at_rate(&out_r, sample_rate_hz)?);
    let ceiling_lin = libm::pow(10.0, CONVOLUTION_CEILING_DBTP / 20.0);
    let desired_gain = libm::pow(10.0, (dry_lufs - raw_lufs) / 20.0);
    let max_tp_gain = if raw_tp > 1e-18 {
        ceiling_lin / raw_tp
    } else {
        1.0
    };
    let gain = desired_gain.min(max_tp_gain);
    let compensation_gain_db = 20.0 * libm::log10(gain.max(1e-18));

    for s in &mut out_l {
        *s = (f64::from(*s) * gain) as f32;
    }
    for s in &mut out_r {
        *s = (f64::from(*s) * gain) as f32;
    }

    let final_channels = vec![out_l.clone(), out_r.clone()];
    let output_lufs = if use_gated {
        integrated_loudness(&final_channels, sample_rate_hz)
            .or_else(|| ungated_loudness(&final_channels, sample_rate_hz))
            .unwrap_or(raw_lufs + compensation_gain_db)
    } else {
        ungated_loudness(&final_channels, sample_rate_hz).unwrap_or(raw_lufs + compensation_gain_db)
    };
    let final_tp = true_peak_linear_at_rate(&out_l, sample_rate_hz)?
        .max(true_peak_linear_at_rate(&out_r, sample_rate_hz)?);
    let output_true_peak_dbtp = 20.0 * libm::log10(final_tp.max(1e-18));

    Ok(ConvolvedStereoResult {
        left: out_l,
        right: out_r,
        dry_lufs,
        output_lufs,
        output_true_peak_dbtp,
        compensation_gain_db,
    })
}

/// Deterministic synthetic modal room-acoustics presets (`field_recording = false`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SyntheticRoomPreset {
    /// Synthetic limestone-chamber inspired resonant modal decay (`~110 Hz` primary mode, `RT60 ~ 2.4 s`).
    HypogeumModal,
    /// Synthetic cylindrical stone-dome modal decay (`RT60 ~ 1.8 s`).
    StoneDomeModal,
    /// Synthetic damped timber meditation-hall modal decay (`RT60 ~ 1.1 s`).
    TimberHallModal,
    /// Synthetic tight early-reflection acoustic chamber (`RT60 ~ 0.45 s`).
    IntimateChamberModal,
}

impl SyntheticRoomPreset {
    /// Parse a snake_case preset identifier.
    ///
    /// # Errors
    /// Rejects unknown preset names.
    pub fn parse(name: &str) -> Result<Self, String> {
        match name {
            "hypogeum_modal" => Ok(Self::HypogeumModal),
            "stone_dome_modal" => Ok(Self::StoneDomeModal),
            "timber_hall_modal" => Ok(Self::TimberHallModal),
            "intimate_chamber_modal" => Ok(Self::IntimateChamberModal),
            other => Err(format!("unsupported_room_preset:{other}")),
        }
    }

    /// Stable snake_case identifier.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::HypogeumModal => "hypogeum_modal",
            Self::StoneDomeModal => "stone_dome_modal",
            Self::TimberHallModal => "timber_hall_modal",
            Self::IntimateChamberModal => "intimate_chamber_modal",
        }
    }

    /// Target reverberation time (`RT60`) in seconds.
    pub const fn rt60_seconds(self) -> f64 {
        match self {
            Self::HypogeumModal => 2.4,
            Self::StoneDomeModal => 1.8,
            Self::TimberHallModal => 1.1,
            Self::IntimateChamberModal => 0.45,
        }
    }

    /// Provenance declaration confirming this is a synthetic modal model, not an archival recording.
    pub const fn provenance(self) -> &'static str {
        "synthetic_modal_acoustics_model_not_archival_field_recording"
    }
}

/// Synthesise a deterministic, stereo-decorrelated synthetic modal room impulse response.
///
/// Uses pure-`libm` damped modal oscillators + Schroeder-style early reflections with
/// fixed harmonic ratios (zero third-party recordings, bit-identical across `x86_64` and `wasm32`).
///
/// # Errors
/// Rejects unsupported sample rates (`8_000..=192_000`) or durations outside `[0.05, 8.0]` s.
pub fn generate_synthetic_room_ir(
    preset: SyntheticRoomPreset,
    sample_rate_hz: u32,
    duration_s: f64,
) -> Result<(Vec<f32>, Vec<f32>), String> {
    if !(8_000..=192_000).contains(&sample_rate_hz) {
        return Err("sample_rate_hz must lie in 8000..=192000".into());
    }
    if !duration_s.is_finite() || !(0.05..=MAX_IR_DURATION_SECONDS).contains(&duration_s) {
        return Err("duration_s must lie in 0.05..=8.0".into());
    }
    let frames = ((duration_s * f64::from(sample_rate_hz)).round() as usize)
        .clamp(CONVOLUTION_BLOCK_SIZE, MAX_IR_SAMPLES);
    let rt60 = preset.rt60_seconds();
    // Modal frequencies (Hz) and relative amplitudes tuned to each synthetic geometry.
    let modes: [(f64, f64); 8] = match preset {
        SyntheticRoomPreset::HypogeumModal => [
            (110.0, 1.00),
            (165.0, 0.55),
            (220.0, 0.45),
            (293.3, 0.35),
            (385.0, 0.28),
            (517.0, 0.22),
            (742.0, 0.16),
            (1120.0, 0.10),
        ],
        SyntheticRoomPreset::StoneDomeModal => [
            (132.0, 0.85),
            (211.0, 0.65),
            (317.0, 0.50),
            (461.0, 0.40),
            (653.0, 0.32),
            (929.0, 0.24),
            (1381.0, 0.18),
            (2111.0, 0.12),
        ],
        SyntheticRoomPreset::TimberHallModal => [
            (145.0, 0.70),
            (241.0, 0.60),
            (379.0, 0.50),
            (571.0, 0.38),
            (853.0, 0.28),
            (1277.0, 0.18),
            (1847.0, 0.11),
            (2659.0, 0.06),
        ],
        SyntheticRoomPreset::IntimateChamberModal => [
            (196.0, 0.65),
            (331.0, 0.55),
            (523.0, 0.45),
            (787.0, 0.35),
            (1181.0, 0.24),
            (1721.0, 0.16),
            (2477.0, 0.10),
            (3511.0, 0.05),
        ],
    };

    let inv_sr = 1.0 / f64::from(sample_rate_hz);
    let mut left = vec![0.0_f64; frames];
    let mut right = vec![0.0_f64; frames];

    // Direct impulse + discrete early reflections.
    left[0] = 1.0;
    right[0] = 1.0;
    let early_ms: [(f64, f64, f64); 4] = [
        (7.3, 0.42, 0.35),
        (14.9, 0.31, -0.34),
        (23.7, -0.24, 0.26),
        (37.1, 0.18, -0.19),
    ];
    for (ms, gl, gr) in early_ms {
        let idx = (ms * 1e-3 * f64::from(sample_rate_hz)).round() as usize;
        if idx < frames {
            left[idx] += gl;
            right[idx] += gr;
        }
    }

    // Damped resonant modal tail with frequency-dependent air absorption and stereo phase spread.
    let base_decay = 6.907_755_278_982_137 / rt60; // ln(1000) / RT60
    let mut energy = 0.0_f64;
    for i in 1..frames {
        let t = i as f64 * inv_sr;
        let mut sl = 0.0_f64;
        let mut sr_val = 0.0_f64;
        for (m, &(freq_hz, weight)) in modes.iter().enumerate() {
            // Higher modes damp faster (realistic frequency-dependent absorption).
            let damp = base_decay * (1.0 + 0.0004 * freq_hz);
            let env = libm::exp(-damp * t) * (1.0 - libm::exp(-t / 0.008));
            let phase_l = TAU * freq_hz * t + (m as f64) * 0.71;
            let phase_r = TAU * freq_hz * 1.0013 * t + (m as f64) * 1.93 + 0.5 * PI;
            sl += weight * env * libm::sin(phase_l);
            sr_val += weight * env * libm::sin(phase_r);
        }
        left[i] += 0.04 * sl;
        right[i] += 0.04 * sr_val;
        energy += 0.5 * (left[i] * left[i] + right[i] * right[i]);
    }
    energy += 0.5 * (left[0] * left[0] + right[0] * right[0]);
    let norm = 1.0 / libm::sqrt(energy.max(1e-18));

    let out_l: Vec<f32> = left.into_iter().map(|v| (v * norm) as f32).collect();
    let out_r: Vec<f32> = right.into_iter().map(|v| (v * norm) as f32).collect();
    Ok((out_l, out_r))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn partitioned_convolver_recovers_exact_multi_stage_impulse_response() {
        let sr = 48_000_u32;
        // Exercise BOTH short head-only IR (700 samples) and full 4-stage Gardner IR (25,000 samples).
        for (ir_len, expected_parts) in [(700_usize, 6_usize), (25_000_usize, 22_usize)] {
            let ir: Vec<f32> = (0..ir_len)
                .map(|i| {
                    (libm::exp(-0.0004 * i as f64) * libm::cos(0.17 * i as f64)
                        + if i == 0 { 0.5 } else { 0.0 }) as f32
                })
                .collect();
            let mut conv = PartitionedConvolver::new(&ir, sr).expect("conv");
            assert_eq!(conv.num_partitions(), expected_parts);

            let total = ir_len + 2_048;
            let mut impulse = vec![0.0_f32; total];
            impulse[0] = 1.0;
            let out = conv.process_slice(&impulse);
            for i in 0..ir.len() {
                let err = (out[i] - ir[i]).abs();
                assert!(
                    err < 2e-5,
                    "len={ir_len} impulse mismatch at sample {i}: got {}, expected {} (err={err:.2e})",
                    out[i],
                    ir[i]
                );
            }
            for (i, &tail) in out.iter().enumerate().skip(ir.len()) {
                assert!(
                    tail.abs() < 2e-5,
                    "len={ir_len} unexpected non-zero tail at sample {i}: {tail:.2e}"
                );
            }
        }
    }

    #[test]
    fn partitioned_convolver_matches_direct_time_domain_convolution_across_stages() {
        let sr = 48_000_u32;
        // 5,000-sample IR exercises Stage 0 (128), Stage 1 (512), and Stage 2 (2048) simultaneously.
        let ir: Vec<f32> = (0..5_000)
            .map(|i| (libm::exp(-0.0012 * i as f64) * libm::sin(0.23 * (i + 1) as f64)) as f32)
            .collect();
        let x: Vec<f32> = (0..6_400)
            .map(|i| (0.4 * libm::sin(0.05 * i as f64) + 0.3 * libm::cos(0.31 * i as f64)) as f32)
            .collect();

        let mut conv = PartitionedConvolver::new(&ir, sr).expect("conv");
        let y_fft = conv.process_slice(&x);

        let mut max_err = 0.0_f64;
        for n in (0..x.len()).step_by(7) {
            let mut acc = 0.0_f64;
            for k in 0..ir.len().min(n + 1) {
                acc += f64::from(x[n - k]) * f64::from(ir[k]);
            }
            max_err = max_err.max((f64::from(y_fft[n]) - acc).abs());
        }
        assert!(
            max_err < 2e-4,
            "multi-stage Gardner FFT deviated from direct convolution by {max_err:.3e}"
        );
    }

    #[test]
    fn realtime_stereo_convolver_bounds_resonant_modal_gain_for_every_preset() {
        // Pins B1 hearing safety and kills NC-8 (removing wet_norm_gain causes +24..+36 dB blowup).
        let sr = 48_000_u32;
        let amp = 0.30_f64;
        let cases = [
            (SyntheticRoomPreset::HypogeumModal, 110.0_f64),
            (SyntheticRoomPreset::StoneDomeModal, 132.0_f64),
            (SyntheticRoomPreset::TimberHallModal, 145.0_f64),
            (SyntheticRoomPreset::IntimateChamberModal, 196.0_f64),
        ];

        for (preset, mode_hz) in cases {
            let (ir_l, ir_r) = generate_synthetic_room_ir(preset, sr, 2.0).expect("ir");
            let mut conv =
                StereoPartitionedConvolver::new(&ir_l, &ir_r, sr, 0.5).expect("stereo conv");
            assert!(
                conv.wet_norm_gain() < 0.25,
                "{preset:?} must apply H-inf modal attenuation, got wet_norm_gain={}",
                conv.wet_norm_gain()
            );

            // Feed 3 seconds (past RT60 buildup) of a 0.30 sine directly on the strongest mode.
            let n_blocks = (sr as usize * 3) / CONVOLUTION_BLOCK_SIZE;
            let mut blk_l = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
            let mut blk_r = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
            let mut peak = 0.0_f32;
            for b in 0..n_blocks {
                for i in 0..CONVOLUTION_BLOCK_SIZE {
                    let t = (b * CONVOLUTION_BLOCK_SIZE + i) as f64 / f64::from(sr);
                    let s = (amp * libm::sin(TAU * mode_hz * t)) as f32;
                    blk_l[i] = s;
                    blk_r[i] = s;
                }
                conv.process_stereo_block_128(&mut blk_l, &mut blk_r)
                    .expect("block");
                for (&l, &r) in blk_l.iter().zip(blk_r.iter()) {
                    peak = peak.max(l.abs()).max(r.abs());
                }
            }
            assert!(
                f64::from(peak) <= amp + 0.015,
                "{preset:?} at resonant mode {mode_hz} Hz amplified 0.30 sine to peak {peak:.4} (must stay <= {:.3})",
                amp + 0.015
            );
        }
    }

    #[test]
    fn loudness_compensated_wet_dry_sweep_and_true_peak_ceiling_enforcement() {
        let sr = 48_000_u32;
        let (ir_l, ir_r) =
            generate_synthetic_room_ir(SyntheticRoomPreset::HypogeumModal, sr, 1.0).expect("ir");
        let n = sr as usize * 2;
        let left: Vec<f32> = (0..n)
            .map(|i| {
                let t = i as f64 / f64::from(sr);
                (0.22 * libm::sin(TAU * 220.0 * t) + 0.12 * libm::sin(TAU * 330.0 * t)) as f32
            })
            .collect();
        let right: Vec<f32> = (0..n)
            .map(|i| {
                let t = i as f64 / f64::from(sr);
                (0.22 * libm::sin(TAU * 226.0 * t) + 0.12 * libm::sin(TAU * 330.0 * t)) as f32
            })
            .collect();

        for wet in [0.0_f64, 0.25, 0.5, 0.75, 1.0] {
            let res = convolve_stereo_loudness_compensated(&left, &right, &ir_l, &ir_r, sr, wet)
                .expect("convolve");
            let lufs_err = (res.output_lufs - res.dry_lufs).abs();
            assert!(
                lufs_err <= 0.5,
                "wet={wet}: loudness drift {lufs_err:.3} LUFS exceeded 0.5 LUFS (dry={:.2}, out={:.2})",
                res.dry_lufs,
                res.output_lufs
            );
            assert!(
                res.output_true_peak_dbtp <= CONVOLUTION_CEILING_DBTP + 1e-3,
                "wet={wet}: true peak {:.3} dBTP exceeded ceiling",
                res.output_true_peak_dbtp
            );
        }

        // Kills NC-7 (true-peak ceiling ignored): hot input (-1.5 dBFS near-full-scale sine)
        // with dry_lufs > raw_lufs would push raw_tp well above -1 dBTP unless max_tp_gain binds.
        let hot: Vec<f32> = (0..n)
            .map(|i| {
                let t = i as f64 / f64::from(sr);
                (0.95 * libm::sin(TAU * 220.0 * t)) as f32
            })
            .collect();
        let hot_res =
            convolve_stereo_loudness_compensated(&hot, &hot, &ir_l, &ir_r, sr, 0.5).expect("hot");
        assert!(
            hot_res.output_true_peak_dbtp <= CONVOLUTION_CEILING_DBTP + 1e-3,
            "hot signal must be clamped to <= -1.0 dBTP, got {:.4} dBTP",
            hot_res.output_true_peak_dbtp
        );
        // Confirm the ceiling actually bound (output_lufs is held strictly below dry_lufs).
        assert!(
            hot_res.output_lufs < hot_res.dry_lufs - 0.1,
            "hot signal should trigger ceiling clamping (dry={:.2}, out={:.2}, tp={:.2})",
            hot_res.dry_lufs,
            hot_res.output_lufs,
            hot_res.output_true_peak_dbtp
        );
    }
}
