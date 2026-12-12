// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Safety flight ring

//! Hash-chained flight ring written by the physiological safety supervisor.
//!
//! The supervisor decides when a sample is worth keeping. This module owns the
//! retained series and the SHA-256 of each entry. The browser worklet keeps its
//! own series, so the ring exists only on the native target.

#[cfg(not(target_arch = "wasm32"))]
use std::collections::VecDeque;

#[cfg(not(target_arch = "wasm32"))]
use super::{MAX_FLIGHT_RECORD_ENTRIES, SafetyActuatorScales};
use super::{SafetySupervisorState, SafetyTriggerReason};

/// One hash-chained flight entry.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SafetyFlightRecordEntry {
    /// Monotonic timestamp in milliseconds.
    pub ts_ms: f64,
    /// State code.
    pub state: SafetySupervisorState,
    /// Reason code.
    pub reason: SafetyTriggerReason,
    /// Optical scale.
    pub optical_scale: f64,
    /// Audio scale.
    pub audio_scale: f64,
    /// Haptic scale.
    pub haptic_scale: f64,
    /// Previous entry hash, or 32 zero bytes for the first entry in the window.
    pub prev_hash: [u8; 32],
    /// SHA-256 of the canonical entry bytes.
    pub entry_hash: [u8; 32],
}

/// Canonical SHA-256 of one flight entry. Little-endian `f64`, then state, reason, then the previous hash.
#[cfg(not(target_arch = "wasm32"))]
#[must_use]
pub fn canonical_flight_entry_hash(
    ts_ms: f64,
    state: SafetySupervisorState,
    reason: SafetyTriggerReason,
    optical: f64,
    audio: f64,
    haptic: f64,
    prev_hash: &[u8; 32],
) -> [u8; 32] {
    let mut payload = [0_u8; 8 + 1 + 1 + 24 + 32];
    payload[..8].copy_from_slice(&ts_ms.to_le_bytes());
    payload[8] = state as u8;
    payload[9] = reason as u8;
    payload[10..18].copy_from_slice(&optical.to_le_bytes());
    payload[18..26].copy_from_slice(&audio.to_le_bytes());
    payload[26..34].copy_from_slice(&haptic.to_le_bytes());
    payload[34..66].copy_from_slice(prev_hash);
    sha256(&payload)
}

/// FIPS 180-4 SHA-256 of `message`. The worklet target does not link this.
#[cfg(not(target_arch = "wasm32"))]
pub(super) fn sha256(message: &[u8]) -> [u8; 32] {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];
    let mut state = [
        0x6a09e667_u32,
        0xbb67ae85,
        0x3c6ef372,
        0xa54ff53a,
        0x510e527f,
        0x9b05688c,
        0x1f83d9ab,
        0x5be0cd19,
    ];
    let bit_len = (message.len() as u64).saturating_mul(8);
    let mut block = [0_u8; 64];
    let mut offset = 0;
    while offset + 64 <= message.len() {
        block.copy_from_slice(&message[offset..offset + 64]);
        compress(&mut state, &block, &K);
        offset += 64;
    }
    block.fill(0);
    let tail = message.len() - offset;
    block[..tail].copy_from_slice(&message[offset..]);
    block[tail] = 0x80;
    if tail >= 56 {
        compress(&mut state, &block, &K);
        block.fill(0);
    }
    block[56..].copy_from_slice(&bit_len.to_be_bytes());
    compress(&mut state, &block, &K);
    let mut out = [0_u8; 32];
    for (index, word) in state.iter().enumerate() {
        out[index * 4..index * 4 + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

#[cfg(not(target_arch = "wasm32"))]
fn compress(state: &mut [u32; 8], block: &[u8; 64], k: &[u32; 64]) {
    let mut w = [0_u32; 64];
    for index in 0..16 {
        let mut bytes = [0_u8; 4];
        bytes.copy_from_slice(&block[index * 4..index * 4 + 4]);
        w[index] = u32::from_be_bytes(bytes);
    }
    for index in 16..64 {
        let s0 =
            w[index - 15].rotate_right(7) ^ w[index - 15].rotate_right(18) ^ (w[index - 15] >> 3);
        let s1 =
            w[index - 2].rotate_right(17) ^ w[index - 2].rotate_right(19) ^ (w[index - 2] >> 10);
        w[index] = w[index - 16]
            .wrapping_add(s0)
            .wrapping_add(w[index - 7])
            .wrapping_add(s1);
    }
    let mut a = state[0];
    let mut b = state[1];
    let mut c = state[2];
    let mut d = state[3];
    let mut e = state[4];
    let mut f = state[5];
    let mut g = state[6];
    let mut h = state[7];
    for index in 0..64 {
        let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
        let ch = (e & f) ^ (!e & g);
        let temp1 = h
            .wrapping_add(s1)
            .wrapping_add(ch)
            .wrapping_add(k[index])
            .wrapping_add(w[index]);
        let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
        let maj = (a & b) ^ (a & c) ^ (b & c);
        let temp2 = s0.wrapping_add(maj);
        h = g;
        g = f;
        f = e;
        e = d.wrapping_add(temp1);
        d = c;
        c = b;
        b = a;
        a = temp1.wrapping_add(temp2);
    }
    state[0] = state[0].wrapping_add(a);
    state[1] = state[1].wrapping_add(b);
    state[2] = state[2].wrapping_add(c);
    state[3] = state[3].wrapping_add(d);
    state[4] = state[4].wrapping_add(e);
    state[5] = state[5].wrapping_add(f);
    state[6] = state[6].wrapping_add(g);
    state[7] = state[7].wrapping_add(h);
}

/// Inputs for appending one sample to [`SafetyFlightRing`].
#[cfg(not(target_arch = "wasm32"))]
#[derive(Debug, Clone, Copy)]
pub(super) struct SafetyFlightSample {
    /// Monotonic timestamp in milliseconds.
    pub(super) ts_ms: f64,
    /// Supervisor state at `ts_ms`.
    pub(super) state: SafetySupervisorState,
    /// Active trigger reason at `ts_ms`.
    pub(super) reason: SafetyTriggerReason,
    /// Actuator scales at `ts_ms`.
    pub(super) scales: SafetyActuatorScales,
    /// Rolling retention window length in milliseconds.
    pub(super) window_ms: f64,
    /// Minimum interval between retained entries in milliseconds.
    pub(super) cadence_ms: f64,
}

/// Retained flight series. The supervisor does not store the bytes itself.
#[cfg(not(target_arch = "wasm32"))]
#[derive(Debug, Clone)]
pub struct SafetyFlightRing {
    entries: VecDeque<SafetyFlightRecordEntry>,
    last_recorded_ms: Option<f64>,
    head_hash: [u8; 32],
}

#[cfg(not(target_arch = "wasm32"))]
impl SafetyFlightRing {
    /// An empty series.
    #[must_use]
    pub fn new() -> Self {
        Self {
            entries: VecDeque::with_capacity(MAX_FLIGHT_RECORD_ENTRIES),
            last_recorded_ms: None,
            head_hash: [0; 32],
        }
    }

    /// Hash of the newest retained entry.
    #[must_use]
    pub fn head_hash(&self) -> &[u8; 32] {
        &self.head_hash
    }

    /// Hash of the oldest retained entry.
    #[must_use]
    pub fn window_anchor_hash(&self) -> [u8; 32] {
        self.entries
            .front()
            .map(|entry| entry.entry_hash)
            .unwrap_or([0; 32])
    }

    /// Retained entries, oldest first.
    #[must_use]
    pub fn records(&self) -> &VecDeque<SafetyFlightRecordEntry> {
        &self.entries
    }

    /// Milliseconds from the oldest retained timestamp to the newest.
    #[must_use]
    pub fn span_ms(&self) -> f64 {
        match (self.entries.front(), self.entries.back()) {
            (Some(first), Some(last)) => (last.ts_ms - first.ts_ms).max(0.0),
            _ => 0.0,
        }
    }

    /// Drop every retained entry.
    pub fn erase(&mut self) {
        self.entries.clear();
        self.last_recorded_ms = None;
        self.head_hash = [0; 32];
    }

    /// Append one entry when the cadence has elapsed, and drop entries outside the window.
    pub(super) fn record(&mut self, sample: SafetyFlightSample) {
        if let Some(previous) = self.last_recorded_ms
            && sample.ts_ms - previous < sample.cadence_ms
        {
            return;
        }
        while self
            .entries
            .front()
            .is_some_and(|entry| sample.ts_ms - entry.ts_ms > sample.window_ms)
        {
            self.entries.pop_front();
        }
        let prev_hash = self
            .entries
            .back()
            .map(|entry| entry.entry_hash)
            .unwrap_or([0; 32]);
        let entry_hash = canonical_flight_entry_hash(
            sample.ts_ms,
            sample.state,
            sample.reason,
            sample.scales.optical,
            sample.scales.audio,
            sample.scales.haptic,
            &prev_hash,
        );
        if self.entries.len() == MAX_FLIGHT_RECORD_ENTRIES {
            self.entries.pop_front();
        }
        self.entries.push_back(SafetyFlightRecordEntry {
            ts_ms: sample.ts_ms,
            state: sample.state,
            reason: sample.reason,
            optical_scale: sample.scales.optical,
            audio_scale: sample.scales.audio,
            haptic_scale: sample.scales.haptic,
            prev_hash,
            entry_hash,
        });
        self.head_hash = entry_hash;
        self.last_recorded_ms = Some(sample.ts_ms);
    }
}

#[cfg(test)]
mod tests {
    use super::sha256;

    #[test]
    fn sha256_matches_the_empty_message_vector() {
        assert_eq!(
            sha256(b""),
            [
                0xe3, 0xb0, 0xc4, 0x42, 0x98, 0xfc, 0x1c, 0x14, 0x9a, 0xfb, 0xf4, 0xc8, 0x99, 0x6f,
                0xb9, 0x24, 0x27, 0xae, 0x41, 0xe4, 0x64, 0x9b, 0x93, 0x4c, 0xa4, 0x95, 0x99, 0x1b,
                0x78, 0x52, 0xb8, 0x55,
            ]
        );
        let abc = sha256(b"abc");
        assert_eq!(
            abc,
            [
                0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea, 0x41, 0x41, 0x40, 0xde, 0x5d, 0xae,
                0x22, 0x23, 0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17, 0x7a, 0x9c, 0xb4, 0x10, 0xff, 0x61,
                0xf2, 0x00, 0x15, 0xad,
            ]
        );
    }
}
