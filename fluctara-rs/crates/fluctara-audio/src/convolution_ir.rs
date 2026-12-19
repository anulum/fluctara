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

mod mirrored;

pub(crate) use mirrored::convolve_mirrored;
#[cfg(test)]
pub(crate) use mirrored::{
    FFT_CONVOLUTION_MIN_LEN, FFT_CONVOLUTION_MIN_TAPS, convolve_direct_mirrored,
    convolve_overlap_save_mirrored,
};

use std::f64::consts::{PI, TAU};
use std::mem::size_of;
use std::sync::Arc;

use fluctara_dsp_core::{LinearParameterRamp, studio_parameter_ramp_frames};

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

// Staggered forward-FFT and inverse-FFT quanta across all three tail stages so
// no two tail transforms ever collide on the same 128-frame quantum mod 64:
//   Stage 1 (Q= 4): FWD r= 0 (q≡0 mod 4),  MAC r=1,      INV r= 2 (q≡2 mod 4),  idle r=3
//   Stage 2 (Q=16): FWD r= 3 (q≡3 mod 16), MAC r=4..11,  INV r=11 (q≡11 mod 16), idle r=12..15
//   Stage 3 (Q=64): FWD r=15 (q≡15 mod 64), MAC r=16..63, INV r=63 (q≡63 mod 64)
// Notice Stage 1 is idle on q≡3 (mod 4) (covering all Stage 2 & 3 transforms) and
// Stage 2 is idle on q≡15 (mod 16) (covering both Stage 3 transforms).
const TAIL_SPECS: [(usize, usize, usize, usize, usize); 3] = [
    (1_024, 4_096, 512, 0, 2),
    (4_096, 16_384, 2_048, 3, 11),
    (16_384, MAX_IR_SAMPLES, 8_192, 15, 63),
];

#[inline]
fn sanitize_sample(sample: f32) -> f32 {
    if sample.is_finite() { sample } else { 0.0_f32 }
}

#[derive(Debug, Clone, Copy, Default)]
struct Complex32 {
    re: f32,
    im: f32,
}

impl Complex32 {
    #[inline]
    const fn new(re: f32, im: f32) -> Self {
        Self { re, im }
    }

    #[inline]
    const fn conj(self) -> Self {
        Self {
            re: self.re,
            im: -self.im,
        }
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

/// Precomputed packed length-`N/2` real-to-half-spectrum `f32` FFT plan.
///
/// Uses pure-`libm` twiddles computed in `f64` at plan construction and cast once to `f32`
/// so real-time quanta perform zero transcendentals, halve transform length relative to a
/// full complex FFT, store only `N/2 + 1` Hermitian bins (`Complex32`), and remain
/// deterministic across `x86_64`, PyO3, and `wasm32`.
#[derive(Debug, Clone)]
struct RealFftPlan32 {
    /// Real transform length `N` (power of two, `>= 4`).
    real_size: usize,
    /// Packed complex transform length `M = N / 2`.
    half_size: usize,
    /// Bit-reversal permutation for length-`M` complex FFT.
    bit_rev: Vec<usize>,
    /// Stage twiddles for length-`M` complex FFT (`exp(-i * 2*pi*k / len)`).
    fwd_twiddles: Vec<Complex32>,
    /// Unpack twiddles `W_N^k = exp(-i * 2*pi*k / N)` for `k in 0..M/2`.
    unpack_twiddles: Vec<Complex32>,
}

impl RealFftPlan32 {
    fn new(real_size: usize) -> Self {
        debug_assert!(real_size.is_power_of_two() && real_size >= 4);
        let half_size = real_size >> 1;
        let mut bit_rev = vec![0_usize; half_size];
        let mut j = 0_usize;
        for slot in &mut bit_rev {
            *slot = j;
            let mut bit = half_size >> 1;
            while (j & bit) != 0 {
                j ^= bit;
                bit >>= 1;
            }
            j ^= bit;
        }

        let mut fwd_twiddles = Vec::with_capacity(half_size - 1);
        let mut len = 2_usize;
        while len <= half_size {
            let half = len >> 1;
            let step = -TAU / (len as f64);
            for k in 0..half {
                let (sin_a, cos_a) = libm::sincos(step * (k as f64));
                fwd_twiddles.push(Complex32::new(cos_a as f32, sin_a as f32));
            }
            len <<= 1;
        }

        let quarter = half_size >> 1;
        let mut unpack_twiddles = Vec::with_capacity(quarter);
        let unpack_step = -TAU / (real_size as f64);
        for k in 0..quarter {
            let (sin_a, cos_a) = libm::sincos(unpack_step * (k as f64));
            unpack_twiddles.push(Complex32::new(cos_a as f32, sin_a as f32));
        }

        Self {
            real_size,
            half_size,
            bit_rev,
            fwd_twiddles,
            unpack_twiddles,
        }
    }

    #[inline]
    const fn spectrum_len(&self) -> usize {
        self.half_size + 1
    }

    fn estimated_memory_bytes(&self) -> usize {
        self.bit_rev.capacity() * size_of::<usize>()
            + (self.fwd_twiddles.capacity() + self.unpack_twiddles.capacity())
                * size_of::<Complex32>()
    }

    #[inline]
    fn complex_fft_in_place(&self, buf: &mut [Complex32], inverse: bool) {
        let m = self.half_size;
        debug_assert_eq!(buf.len(), m);
        for (i, &rev) in self.bit_rev.iter().enumerate() {
            if i < rev {
                buf.swap(i, rev);
            }
        }

        let mut tw_offset = 0_usize;
        let mut len = 2_usize;
        while len <= m {
            let half = len >> 1;
            let stage_tw = &self.fwd_twiddles[tw_offset..tw_offset + half];
            if inverse {
                for chunk in buf.chunks_exact_mut(len) {
                    let (lo, hi) = chunk.split_at_mut(half);
                    for ((u_slot, v_slot), &tw) in lo.iter_mut().zip(hi.iter_mut()).zip(stage_tw) {
                        let u = *u_slot;
                        let v_in = *v_slot;
                        let v = Complex32::new(
                            v_in.re * tw.re + v_in.im * tw.im,
                            v_in.im * tw.re - v_in.re * tw.im,
                        );
                        *u_slot = u.add(v);
                        *v_slot = u.sub(v);
                    }
                }
            } else {
                for chunk in buf.chunks_exact_mut(len) {
                    let (lo, hi) = chunk.split_at_mut(half);
                    for ((u_slot, v_slot), &tw) in lo.iter_mut().zip(hi.iter_mut()).zip(stage_tw) {
                        let u = *u_slot;
                        let v = (*v_slot).mul(tw);
                        *u_slot = u.add(v);
                        *v_slot = u.sub(v);
                    }
                }
            }
            tw_offset += half;
            len <<= 1;
        }

        if inverse {
            let inv_m = 1.0_f32 / (m as f32);
            for c in buf.iter_mut() {
                c.re *= inv_m;
                c.im *= inv_m;
            }
        }
    }

    /// Transform a packed even/odd real sequence in `scratch[0..N/2]` into its
    /// `N/2 + 1` Hermitian half-spectrum in `spec_out`.
    #[inline]
    fn forward_packed_to_half_spectrum(
        &self,
        scratch: &mut [Complex32],
        spec_out: &mut [Complex32],
    ) {
        let m = self.half_size;
        let quarter = m >> 1;
        debug_assert_eq!(scratch.len(), m);
        debug_assert_eq!(spec_out.len(), m + 1);

        self.complex_fft_in_place(scratch, false);

        let z0 = scratch[0];
        spec_out[0] = Complex32::new(z0.re + z0.im, 0.0);
        spec_out[m] = Complex32::new(z0.re - z0.im, 0.0);
        spec_out[quarter] = scratch[quarter].conj();

        for k in 1..quarter {
            let zk = scratch[k];
            let z_mk = scratch[m - k];
            let even = Complex32::new(0.5 * (zk.re + z_mk.re), 0.5 * (zk.im - z_mk.im));
            let odd = Complex32::new(0.5 * (zk.im + z_mk.im), 0.5 * (z_mk.re - zk.re));
            let rot = odd.mul(self.unpack_twiddles[k]);
            spec_out[k] = even.add(rot);
            spec_out[m - k] = even.sub(rot).conj();
        }
    }

    /// Transform a zero-padded real slice (`src.len() <= N`) into its `N/2 + 1`
    /// Hermitian half-spectrum using `scratch[0..N/2]`.
    fn forward_real_padded(
        &self,
        src: &[f32],
        scratch: &mut [Complex32],
        spec_out: &mut [Complex32],
    ) {
        debug_assert!(src.len() <= self.real_size);
        scratch.fill(Complex32::default());
        let pairs = src.len() >> 1;
        for (k, dst) in scratch.iter_mut().take(pairs).enumerate() {
            dst.re = src[2 * k];
            dst.im = src[2 * k + 1];
        }
        if (src.len() & 1) == 1 {
            scratch[pairs].re = src[src.len() - 1];
        }
        self.forward_packed_to_half_spectrum(scratch, spec_out);
    }

    /// Inverse-transform a `N/2 + 1` Hermitian half-spectrum and write only the
    /// overlap-save second half (`time[N/2..N]`, length `N/2`) into `second_half_out`.
    #[inline]
    fn inverse_half_spectrum_second_half(
        &self,
        spec_in: &[Complex32],
        scratch: &mut [Complex32],
        second_half_out: &mut [f32],
    ) {
        let m = self.half_size;
        let quarter = m >> 1;
        debug_assert_eq!(spec_in.len(), m + 1);
        debug_assert_eq!(scratch.len(), m);
        debug_assert_eq!(second_half_out.len(), m);

        let dc = spec_in[0].re;
        let nyq = spec_in[m].re;
        scratch[0] = Complex32::new(0.5 * (dc + nyq), 0.5 * (dc - nyq));
        scratch[quarter] = spec_in[quarter].conj();

        for k in 1..quarter {
            let xk = spec_in[k];
            let x_mk_conj = spec_in[m - k].conj();
            let even = Complex32::new(0.5 * (xk.re + x_mk_conj.re), 0.5 * (xk.im + x_mk_conj.im));
            let diff = Complex32::new(0.5 * (xk.re - x_mk_conj.re), 0.5 * (xk.im - x_mk_conj.im));
            let odd = diff.mul(self.unpack_twiddles[k].conj());
            // j * odd = (-odd.im, odd.re)
            let j_odd = Complex32::new(-odd.im, odd.re);
            scratch[k] = even.add(j_odd);
            scratch[m - k] = even.sub(j_odd).conj();
        }

        self.complex_fft_in_place(scratch, true);

        // Second half of the real buffer corresponds to packed indices `quarter..m`.
        for (idx, &pair) in scratch[quarter..m].iter().enumerate() {
            second_half_out[2 * idx] = pair.re;
            second_half_out[2 * idx + 1] = pair.im;
        }
    }

    /// Compute `max_{k in 0..=N/2} |X[k]|^2` in `f64` for a zero-padded real slice
    /// reusing `scratch[0..N/2]` without allocating a separate spectrum buffer.
    fn peak_magnitude_sq_f64(&self, src: &[f32], scratch: &mut [Complex32]) -> f64 {
        let m = self.half_size;
        let quarter = m >> 1;
        debug_assert!(src.len() <= self.real_size);
        debug_assert_eq!(scratch.len(), m);

        scratch.fill(Complex32::default());
        let pairs = src.len() >> 1;
        for (k, dst) in scratch.iter_mut().take(pairs).enumerate() {
            dst.re = src[2 * k];
            dst.im = src[2 * k + 1];
        }
        if (src.len() & 1) == 1 {
            scratch[pairs].re = src[src.len() - 1];
        }
        self.complex_fft_in_place(scratch, false);

        let dc = f64::from(scratch[0].re) + f64::from(scratch[0].im);
        let nyq = f64::from(scratch[0].re) - f64::from(scratch[0].im);
        let q_re = f64::from(scratch[quarter].re);
        let q_im = f64::from(scratch[quarter].im);
        let mut max_sq = (dc * dc).max(nyq * nyq).max(q_re * q_re + q_im * q_im);

        for k in 1..quarter {
            let zk = scratch[k];
            let z_mk = scratch[m - k];
            let even_re = 0.5 * (f64::from(zk.re) + f64::from(z_mk.re));
            let even_im = 0.5 * (f64::from(zk.im) - f64::from(z_mk.im));
            let odd_re = 0.5 * (f64::from(zk.im) + f64::from(z_mk.im));
            let odd_im = 0.5 * (f64::from(z_mk.re) - f64::from(zk.re));
            let tw = self.unpack_twiddles[k];
            let tw_re = f64::from(tw.re);
            let tw_im = f64::from(tw.im);
            let rot_re = odd_re * tw_re - odd_im * tw_im;
            let rot_im = odd_re * tw_im + odd_im * tw_re;

            let xk_re = even_re + rot_re;
            let xk_im = even_im + rot_im;
            let xmk_re = even_re - rot_re;
            let xmk_im = even_im - rot_im;
            let sq_k = xk_re * xk_re + xk_im * xk_im;
            let sq_mk = xmk_re * xmk_re + xmk_im * xmk_im;
            max_sq = max_sq.max(sq_k).max(sq_mk);
        }

        max_sq
    }
}

/// Shared set of Gardner-stage real FFT plans reused across stereo channels.
#[derive(Debug, Clone)]
struct ConvolverPlanSet {
    head: Arc<RealFftPlan32>,
    tails: Vec<Arc<RealFftPlan32>>,
}

impl ConvolverPlanSet {
    fn for_ir_len(ir_len: usize) -> Self {
        let head = Arc::new(RealFftPlan32::new(CONVOLUTION_FFT_SIZE));
        let mut tails = Vec::with_capacity(TAIL_SPECS.len());
        for (start, _max_end, block_size, _fft_q, _ifft_q) in TAIL_SPECS {
            if ir_len > start {
                tails.push(Arc::new(RealFftPlan32::new(block_size * 2)));
            }
        }
        Self { head, tails }
    }
}

/// One uniform head stage (`block = 128`, `fft = 256`, `129` half-spectrum `f32` bins)
/// covering IR `[0, 1024)`.
#[derive(Debug, Clone)]
struct HeadStage {
    plan: Arc<RealFftPlan32>,
    partitions: Vec<Vec<Complex32>>,
    fdl: Vec<Vec<Complex32>>,
    fdl_head: usize,
    prev_input: [f32; CONVOLUTION_BLOCK_SIZE],
    fft_scratch: Vec<Complex32>,
    accum: Vec<Complex32>,
    out_block: [f32; CONVOLUTION_BLOCK_SIZE],
}

impl HeadStage {
    fn new(ir_head: &[f32], plan: Arc<RealFftPlan32>) -> Self {
        let spec_len = plan.spectrum_len();
        let half_len = plan.half_size;
        let num_partitions = ir_head.len().div_ceil(CONVOLUTION_BLOCK_SIZE).max(1);
        let mut fft_scratch = vec![Complex32::default(); half_len];
        let mut partitions = Vec::with_capacity(num_partitions);
        for p in 0..num_partitions {
            let mut spec = vec![Complex32::default(); spec_len];
            let start = p * CONVOLUTION_BLOCK_SIZE;
            let end = (start + CONVOLUTION_BLOCK_SIZE).min(ir_head.len());
            plan.forward_real_padded(&ir_head[start..end], &mut fft_scratch, &mut spec);
            partitions.push(spec);
        }
        let fdl = vec![vec![Complex32::default(); spec_len]; num_partitions];
        Self {
            plan,
            partitions,
            fdl,
            fdl_head: 0,
            prev_input: [0.0; CONVOLUTION_BLOCK_SIZE],
            fft_scratch,
            accum: vec![Complex32::default(); spec_len],
            out_block: [0.0; CONVOLUTION_BLOCK_SIZE],
        }
    }

    fn estimated_state_memory_bytes(&self) -> usize {
        let part_bytes: usize = self
            .partitions
            .iter()
            .map(|v| v.capacity() * size_of::<Complex32>())
            .sum();
        let fdl_bytes: usize = self
            .fdl
            .iter()
            .map(|v| v.capacity() * size_of::<Complex32>())
            .sum();
        part_bytes
            + fdl_bytes
            + (self.fft_scratch.capacity() + self.accum.capacity()) * size_of::<Complex32>()
            + size_of::<[f32; CONVOLUTION_BLOCK_SIZE]>() * 2
    }

    fn reset(&mut self) {
        for slot in &mut self.fdl {
            slot.fill(Complex32::default());
        }
        self.fdl_head = 0;
        self.prev_input = [0.0; CONVOLUTION_BLOCK_SIZE];
        self.out_block = [0.0; CONVOLUTION_BLOCK_SIZE];
    }

    fn process_quantum(
        &mut self,
        input: &[f32; CONVOLUTION_BLOCK_SIZE],
        output: &mut [f64; CONVOLUTION_BLOCK_SIZE],
    ) {
        let half_pairs = CONVOLUTION_BLOCK_SIZE >> 1;
        for k in 0..half_pairs {
            self.fft_scratch[k] =
                Complex32::new(self.prev_input[2 * k], self.prev_input[2 * k + 1]);
            self.fft_scratch[half_pairs + k] = Complex32::new(input[2 * k], input[2 * k + 1]);
        }
        self.prev_input.copy_from_slice(input);

        let fdl_slot = &mut self.fdl[self.fdl_head];
        self.plan
            .forward_packed_to_half_spectrum(&mut self.fft_scratch, fdl_slot);

        self.accum.fill(Complex32::default());
        let p_count = self.partitions.len();
        for (p, h_spec) in self.partitions.iter().enumerate() {
            let slot = (self.fdl_head + p_count - p) % p_count;
            let x_spec = &self.fdl[slot];
            for ((acc, &x), &h) in self.accum.iter_mut().zip(x_spec).zip(h_spec) {
                acc.re += x.re * h.re - x.im * h.im;
                acc.im += x.re * h.im + x.im * h.re;
            }
        }
        self.plan.inverse_half_spectrum_second_half(
            &self.accum,
            &mut self.fft_scratch,
            &mut self.out_block,
        );

        for (dst, &src) in output.iter_mut().zip(&self.out_block) {
            *dst = f64::from(src);
        }

        self.fdl_head += 1;
        if self.fdl_head >= p_count {
            self.fdl_head = 0;
        }
    }
}

/// One non-uniform Gardner tail stage with block size `B = quanta_per_block * 128`,
/// real FFT size `2 * B`, `B + 1` Hermitian `Complex32` half-spectrum bins, and IR
/// start offset `2 * B` (exact 2-block causal delay so partition MACs, IFFT, and
/// forward FFT are spread across distinct quanta with zero added latency and bounded
/// per-quantum worst-case cost).
#[derive(Debug, Clone)]
struct TailStage {
    block_size: usize,
    quanta_per_block: usize,
    fft_quantum: usize,
    ifft_quantum: usize,
    plan: Arc<RealFftPlan32>,
    partitions: Vec<Vec<Complex32>>,
    fdl: Vec<Vec<Complex32>>,
    /// Index of the most recently stored input block `X_{m-1}` in `fdl`.
    fdl_latest: usize,
    in_prev: Vec<f32>,
    in_fft: Vec<f32>,
    in_curr: Vec<f32>,
    out_ready: Vec<f32>,
    out_next: Vec<f32>,
    fft_scratch: Vec<Complex32>,
    accum: Vec<Complex32>,
    sub_quantum: usize,
}

impl TailStage {
    fn new(
        ir_tail: &[f32],
        block_size: usize,
        fft_quantum: usize,
        ifft_quantum: usize,
        plan: Arc<RealFftPlan32>,
    ) -> Self {
        let quanta_per_block = block_size / CONVOLUTION_BLOCK_SIZE;
        debug_assert!(quanta_per_block >= 4);
        debug_assert!(fft_quantum + 1 < ifft_quantum && ifft_quantum < quanta_per_block);
        debug_assert_eq!(plan.real_size, block_size * 2);

        let spec_len = plan.spectrum_len();
        let num_partitions = ir_tail.len().div_ceil(block_size);
        let mut fft_scratch = vec![Complex32::default(); block_size];
        let mut partitions = Vec::with_capacity(num_partitions);
        for p in 0..num_partitions {
            let mut spec = vec![Complex32::default(); spec_len];
            let start = p * block_size;
            let end = (start + block_size).min(ir_tail.len());
            plan.forward_real_padded(&ir_tail[start..end], &mut fft_scratch, &mut spec);
            partitions.push(spec);
        }
        let fdl = vec![vec![Complex32::default(); spec_len]; num_partitions];
        Self {
            block_size,
            quanta_per_block,
            fft_quantum,
            ifft_quantum,
            plan,
            partitions,
            fdl,
            fdl_latest: 0,
            in_prev: vec![0.0; block_size],
            in_fft: vec![0.0; block_size],
            in_curr: vec![0.0; block_size],
            out_ready: vec![0.0; block_size],
            out_next: vec![0.0; block_size],
            fft_scratch,
            accum: vec![Complex32::default(); spec_len],
            sub_quantum: 0,
        }
    }

    fn estimated_state_memory_bytes(&self) -> usize {
        let part_bytes: usize = self
            .partitions
            .iter()
            .map(|v| v.capacity() * size_of::<Complex32>())
            .sum();
        let fdl_bytes: usize = self
            .fdl
            .iter()
            .map(|v| v.capacity() * size_of::<Complex32>())
            .sum();
        let time_bytes = (self.in_prev.capacity()
            + self.in_fft.capacity()
            + self.in_curr.capacity()
            + self.out_ready.capacity()
            + self.out_next.capacity())
            * size_of::<f32>();
        part_bytes
            + fdl_bytes
            + time_bytes
            + (self.fft_scratch.capacity() + self.accum.capacity()) * size_of::<Complex32>()
    }

    fn reset(&mut self) {
        for slot in &mut self.fdl {
            slot.fill(Complex32::default());
        }
        self.fdl_latest = 0;
        self.in_prev.fill(0.0);
        self.in_fft.fill(0.0);
        self.in_curr.fill(0.0);
        self.out_ready.fill(0.0);
        self.out_next.fill(0.0);
        self.accum.fill(Complex32::default());
        self.sub_quantum = 0;
    }

    fn process_quantum(
        &mut self,
        input: &[f32; CONVOLUTION_BLOCK_SIZE],
        output: &mut [f64; CONVOLUTION_BLOCK_SIZE],
    ) {
        let r = self.sub_quantum;
        let offset = r * CONVOLUTION_BLOCK_SIZE;

        // 1. Emit precomputed slice for block `m` and stage incoming 128 samples.
        for (dst, &ready) in output
            .iter_mut()
            .zip(&self.out_ready[offset..offset + CONVOLUTION_BLOCK_SIZE])
        {
            *dst += f64::from(ready);
        }
        self.in_curr[offset..offset + CONVOLUTION_BLOCK_SIZE].copy_from_slice(input);

        // 2. Dedicated staggered forward-FFT quantum for completed `[in_prev, in_fft]` -> FDL.
        let mac_start = self.fft_quantum + 1;
        let mac_quanta = self.ifft_quantum - mac_start;
        if r == self.fft_quantum {
            let half_pairs = self.block_size >> 1;
            for k in 0..half_pairs {
                self.fft_scratch[k] = Complex32::new(self.in_prev[2 * k], self.in_prev[2 * k + 1]);
                self.fft_scratch[half_pairs + k] =
                    Complex32::new(self.in_fft[2 * k], self.in_fft[2 * k + 1]);
            }
            let p_count = self.partitions.len();
            self.fdl_latest = (self.fdl_latest + 1) % p_count;
            let fdl_slot = &mut self.fdl[self.fdl_latest];
            self.plan
                .forward_packed_to_half_spectrum(&mut self.fft_scratch, fdl_slot);
            self.accum.fill(Complex32::default());
        } else if r >= mac_start && r < self.ifft_quantum {
            // 3. Spread frequency-domain MACs for next block `Y_{m+1}` evenly across `mac_start..ifft_quantum`.
            let step = r - mac_start;
            let p_count = self.partitions.len();
            let p_start = (p_count * step) / mac_quanta;
            let p_end = (p_count * (step + 1)) / mac_quanta;
            for p in p_start..p_end {
                let slot = (self.fdl_latest + p_count - p) % p_count;
                let x_spec = &self.fdl[slot];
                let h_spec = &self.partitions[p];
                for ((acc, &x), &h) in self.accum.iter_mut().zip(x_spec).zip(h_spec) {
                    acc.re += x.re * h.re - x.im * h.im;
                    acc.im += x.re * h.im + x.im * h.re;
                }
            }
        } else if r == self.ifft_quantum {
            // 4. Dedicated staggered IFFT quantum for `Y_{m+1}` -> `out_next`.
            self.plan.inverse_half_spectrum_second_half(
                &self.accum,
                &mut self.fft_scratch,
                &mut self.out_next,
            );
        }

        // 5. Final quantum of block `m`: O(1) 3-buffer rotation (zero FFT work here) & swap outputs.
        if r + 1 == self.quanta_per_block {
            // Rotate: in_prev <- in_fft, in_fft <- in_curr, in_curr <- old in_prev (overwritten next block).
            std::mem::swap(&mut self.in_prev, &mut self.in_fft);
            std::mem::swap(&mut self.in_fft, &mut self.in_curr);
            std::mem::swap(&mut self.out_ready, &mut self.out_next);
            self.sub_quantum = 0;
        } else {
            self.sub_quantum = r + 1;
        }
    }
}

/// Real-time single-channel non-uniform Gardner partitioned overlap-save FFT convolver.
///
/// Pre-allocates all `f32` Hermitian half-spectrum stage partitions, precomputed real-FFT
/// twiddle tables, frequency-domain delay lines, and scratch arrays in [`Self::new`] so
/// [`Self::process_block_128`] performs zero heap allocations on the audio thread with zero
/// added latency, non-finite sample sanitisation, and bounded per-quantum CPU time up to
/// `8.0 s` (`384,000` samples).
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
        Self::validate_ir(ir, sample_rate_hz)?;
        let plans = ConvolverPlanSet::for_ir_len(ir.len());
        Ok(Self::from_validated_with_plans(ir, &plans))
    }

    fn validate_ir(ir: &[f32], sample_rate_hz: u32) -> Result<(), String> {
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
        Ok(())
    }

    fn from_validated_with_plans(ir: &[f32], plans: &ConvolverPlanSet) -> Self {
        let head_end = ir.len().min(HEAD_MAX_SAMPLES);
        let head = HeadStage::new(&ir[..head_end], Arc::clone(&plans.head));

        let mut tails = Vec::with_capacity(plans.tails.len());
        let mut plan_idx = 0_usize;
        for (start, max_end, block_size, fft_q, ifft_q) in TAIL_SPECS {
            if ir.len() > start {
                let end = ir.len().min(max_end);
                tails.push(TailStage::new(
                    &ir[start..end],
                    block_size,
                    fft_q,
                    ifft_q,
                    Arc::clone(&plans.tails[plan_idx]),
                ));
                plan_idx += 1;
            }
        }

        Self {
            ir_len: ir.len(),
            head,
            tails,
            mix_buf: [0.0; CONVOLUTION_BLOCK_SIZE],
        }
    }

    /// Return the length of the loaded impulse response in samples.
    pub fn ir_len(&self) -> usize {
        self.ir_len
    }

    /// Return the total number of FFT partitions across all active Gardner stages.
    pub fn num_partitions(&self) -> usize {
        self.head.partitions.len() + self.tails.iter().map(|t| t.partitions.len()).sum::<usize>()
    }

    fn estimated_state_memory_bytes(&self) -> usize {
        self.head.estimated_state_memory_bytes()
            + self
                .tails
                .iter()
                .map(TailStage::estimated_state_memory_bytes)
                .sum::<usize>()
            + size_of::<[f64; CONVOLUTION_BLOCK_SIZE]>()
    }

    fn estimated_plan_memory_bytes(&self) -> usize {
        self.head.plan.estimated_memory_bytes()
            + self
                .tails
                .iter()
                .map(|t| t.plan.estimated_memory_bytes())
                .sum::<usize>()
    }

    /// Return estimated heap memory footprint in bytes (spectra, delay lines, scratch, and FFT plans).
    pub fn estimated_memory_bytes(&self) -> usize {
        self.estimated_state_memory_bytes() + self.estimated_plan_memory_bytes()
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
    /// Non-finite input samples (`NaN`, `±Inf`) are sanitised to `0.0` before entering the
    /// frequency-domain delay lines so a transient corrupt sample cannot poison the reverb tail.
    ///
    /// # Errors
    /// Rejects slice lengths other than [`CONVOLUTION_BLOCK_SIZE`] (`128`).
    pub fn process_block_128(&mut self, input: &[f32], output: &mut [f32]) -> Result<(), String> {
        if input.len() != CONVOLUTION_BLOCK_SIZE || output.len() != CONVOLUTION_BLOCK_SIZE {
            return Err("process_block_128 requires 128-sample input and output slices".into());
        }
        let mut clean = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
        for (dst, &src) in clean.iter_mut().zip(input.iter()) {
            *dst = sanitize_sample(src);
        }
        self.head.process_quantum(&clean, &mut self.mix_buf);
        for tail in &mut self.tails {
            tail.process_quantum(&clean, &mut self.mix_buf);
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

/// Compute a strict upper bound on `max(sup_w |H_L(e^{jw})|, sup_w |H_R(e^{jw})|)`
/// using one shared packed real `f32` FFT plan and one reused length-`N/2` scratch buffer.
fn stereo_ir_peak_spectral_magnitude_bound(ir_left: &[f32], ir_right: &[f32]) -> f64 {
    let ir_len = ir_left.len();
    if ir_len <= 1 {
        let l = ir_left.first().map_or(0.0, |&s| f64::from(s).abs());
        let r = ir_right.first().map_or(0.0, |&s| f64::from(s).abs());
        return l.max(r);
    }
    let target = (ir_len.saturating_mul(4)).clamp(1_024, 524_288);
    let n_fft = target.next_power_of_two().min(524_288);
    let plan = RealFftPlan32::new(n_fft);
    let mut scratch = vec![Complex32::default(); plan.half_size];
    let max_sq = plan
        .peak_magnitude_sq_f64(ir_left, &mut scratch)
        .max(plan.peak_magnitude_sq_f64(ir_right, &mut scratch));
    // Guard against inter-bin scalloping loss between adjacent DFT bins:
    // at >= 4x zero-padding worst-case sinc(1/8) = 0.9745 (1.04x covers it cleanly);
    // for 8 s IRs (n_fft = 524_288, ~1.36x zero-padding) 1.15x guards the narrower spacing.
    let scalloping_guard = if n_fft >= ir_len.saturating_mul(2) {
        1.04
    } else {
        1.15
    };
    libm::sqrt(max_sq) * scalloping_guard
}

/// Stereo non-uniform Gardner partitioned convolver with $H_\infty$-bounded wet/dry blending.
///
/// Shares one immutable set of packed real-FFT plans across both channels, stores `f32`
/// Hermitian half-spectra (`~4x` lower memory than full-spectrum `f64`), normalises the wet
/// convolution branch by `1 / max(H_inf(IR), rms_energy(IR))`, and combines dry and wet
/// convexly (`(1 - wet_mix) * dry + wet_mix * wet_norm`), guaranteeing `<= 0 dB` real-time
/// modal gain at every sinusoid frequency so resonant room modes can never cause sudden
/// loudness jumps or clipping on the AudioWorklet hot path.
#[derive(Debug, Clone)]
pub struct StereoPartitionedConvolver {
    left: PartitionedConvolver,
    right: PartitionedConvolver,
    wet_mix: f64,
    wet_mix_ramp: LinearParameterRamp,
    ramp_frames: usize,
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
        PartitionedConvolver::validate_ir(ir_left, sample_rate_hz)?;
        PartitionedConvolver::validate_ir(ir_right, sample_rate_hz)?;

        let energy_l: f64 = ir_left.iter().map(|&s| f64::from(s) * f64::from(s)).sum();
        let energy_r: f64 = ir_right.iter().map(|&s| f64::from(s) * f64::from(s)).sum();
        let mean_energy = 0.5 * (energy_l + energy_r);
        if mean_energy <= 1e-18 {
            return Err("impulse response must have non-zero energy".into());
        }

        let plans = ConvolverPlanSet::for_ir_len(ir_left.len());
        let left = PartitionedConvolver::from_validated_with_plans(ir_left, &plans);
        let right = PartitionedConvolver::from_validated_with_plans(ir_right, &plans);

        let h_inf = stereo_ir_peak_spectral_magnitude_bound(ir_left, ir_right);
        let rms_gain = libm::sqrt(mean_energy);
        let wet_norm_gain = 1.0 / h_inf.max(rms_gain).max(1e-9);
        Ok(Self {
            left,
            right,
            wet_mix,
            wet_mix_ramp: LinearParameterRamp::new(wet_mix),
            ramp_frames: studio_parameter_ramp_frames(sample_rate_hz),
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

    /// Return estimated total heap memory footprint in bytes, counting shared FFT plans once.
    pub fn estimated_memory_bytes(&self) -> usize {
        self.left.estimated_state_memory_bytes()
            + self.right.estimated_state_memory_bytes()
            + self.left.estimated_plan_memory_bytes()
            + size_of::<[f32; CONVOLUTION_BLOCK_SIZE]>() * 2
    }

    /// Update wet mix in `[0.0, 1.0]`, ramping smoothly over 12 ms to avoid clicks.
    ///
    /// # Errors
    /// Rejects non-finite values or values outside `[0.0, 1.0]`.
    pub fn set_wet_mix(&mut self, wet_mix: f64) -> Result<(), String> {
        if !wet_mix.is_finite() || !(0.0..=1.0).contains(&wet_mix) {
            return Err("wet_mix must lie in 0.0..=1.0".into());
        }
        self.wet_mix = wet_mix;
        self.wet_mix_ramp.set_target(wet_mix, self.ramp_frames);
        Ok(())
    }

    /// Reset left and right convolver histories and snap the wet-mix smoother to its target.
    pub fn reset(&mut self) {
        self.left.reset();
        self.right.reset();
        self.wet_mix_ramp.snap(self.wet_mix);
    }

    /// Process one exact `128`-frame stereo block in place with zero heap allocations.
    ///
    /// Non-finite dry samples (`NaN`, `±Inf`) are sanitised to `0.0` in both the dry blend
    /// and wet convolution branches so corrupt frames cannot poison the stereo reverb tail.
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

        for i in 0..CONVOLUTION_BLOCK_SIZE {
            let wet_mix = self.wet_mix_ramp.next_sample();
            let dry_g = 1.0 - wet_mix;
            let wet_g = wet_mix * self.wet_norm_gain;
            let dry_l = f64::from(sanitize_sample(left[i]));
            let dry_r = f64::from(sanitize_sample(right[i]));
            left[i] = (dry_g * dry_l + wet_g * f64::from(self.scratch_l[i])) as f32;
            right[i] = (dry_g * dry_r + wet_g * f64::from(self.scratch_r[i])) as f32;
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

    #[test]
    fn eight_second_stereo_convolver_uses_half_spectrum_f32_and_shares_fft_plans() {
        let sr = 48_000_u32;
        let (ir_l, ir_r) =
            generate_synthetic_room_ir(SyntheticRoomPreset::HypogeumModal, sr, 8.0).expect("8s ir");
        assert_eq!(ir_l.len(), MAX_IR_SAMPLES);
        let conv = StereoPartitionedConvolver::new(&ir_l, &ir_r, sr, 0.5).expect("8s stereo conv");

        // Left and right channels must share identical Arc<RealFftPlan32> instances across all stages.
        assert!(Arc::ptr_eq(&conv.left.head.plan, &conv.right.head.plan));
        assert_eq!(conv.left.tails.len(), 3);
        assert_eq!(conv.right.tails.len(), 3);
        for (tl, tr) in conv.left.tails.iter().zip(conv.right.tails.iter()) {
            assert!(Arc::ptr_eq(&tl.plan, &tr.plan));
        }

        // Permanent 8 s stereo memory drops from ~48 MB (full f64 spectra + duplicated plans)
        // to ~13 MB (half-spectrum Complex32 + shared plans).
        let stereo_bytes = conv.estimated_memory_bytes();
        let mono_bytes = conv.left.estimated_memory_bytes();
        assert!(
            stereo_bytes < 14_000_000,
            "8 s stereo convolver memory {stereo_bytes} B exceeded 14 MB bound"
        );
        assert!(
            stereo_bytes < mono_bytes * 2,
            "shared stereo plans must cost strictly less than 2x mono ({stereo_bytes} vs 2*{mono_bytes})"
        );
        assert_eq!(conv.left.ir_len(), MAX_IR_SAMPLES);
    }

    #[test]
    fn realtime_convolver_sanitises_non_finite_samples_without_poisoning_fdl() {
        let sr = 48_000_u32;
        // 2,500-sample odd-length IR exercises head (128) + tail stage 1 (512) + odd-length padding.
        let ir: Vec<f32> = (0..2_501)
            .map(|i| {
                (libm::exp(-0.002 * i as f64) * libm::cos(0.11 * i as f64)
                    + if i == 0 { 0.8 } else { 0.0 }) as f32
            })
            .collect();
        let mut mono = PartitionedConvolver::new(&ir, sr).expect("mono conv");
        let mut stereo = StereoPartitionedConvolver::new(&ir, &ir, sr, 0.5).expect("stereo conv");

        // Block 0 injects NaN, +Inf, and -Inf alongside valid audio.
        let mut bad_in = [0.2_f32; CONVOLUTION_BLOCK_SIZE];
        bad_in[0] = f32::NAN;
        bad_in[17] = f32::INFINITY;
        bad_in[93] = f32::NEG_INFINITY;
        let mut mono_out = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
        mono.process_block_128(&bad_in, &mut mono_out)
            .expect("mono bad block");
        assert!(
            mono_out.iter().all(|s| s.is_finite()),
            "mono output contained non-finite samples after NaN/Inf input"
        );

        let mut st_l = bad_in;
        let mut st_r = bad_in;
        stereo
            .process_stereo_block_128(&mut st_l, &mut st_r)
            .expect("stereo bad block");
        assert!(
            st_l.iter().chain(st_r.iter()).all(|s| s.is_finite()),
            "stereo output contained non-finite samples after NaN/Inf input"
        );

        // Subsequent finite blocks through both head and tail stages must stay 100% finite
        // and produce non-trivial audio energy (no poisoned FDL).
        let mut energy = 0.0_f64;
        for blk_idx in 0..32 {
            let mut blk = [0.0_f32; CONVOLUTION_BLOCK_SIZE];
            for (i, dst) in blk.iter_mut().enumerate() {
                let n = (blk_idx * CONVOLUTION_BLOCK_SIZE + i) as f64;
                *dst = (0.25 * libm::sin(TAU * 220.0 * n / f64::from(sr))) as f32;
            }
            mono.process_block_128(&blk, &mut mono_out)
                .expect("mono recovery");
            assert!(mono_out.iter().all(|s| s.is_finite()));

            let mut l = blk;
            let mut r = blk;
            stereo
                .process_stereo_block_128(&mut l, &mut r)
                .expect("stereo recovery");
            assert!(l.iter().chain(r.iter()).all(|s| s.is_finite()));
            energy += l.iter().map(|&v| f64::from(v) * f64::from(v)).sum::<f64>();
        }
        assert!(energy > 1.0, "recovered stereo output unexpectedly silent");

        // Single-tap IR edge case (exercises ir_len <= 1 bound and odd-length padding).
        let mut unit =
            StereoPartitionedConvolver::new(&[1.0_f32], &[1.0_f32], sr, 0.5).expect("1-tap stereo");
        let mut l = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
        let mut r = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
        unit.process_stereo_block_128(&mut l, &mut r)
            .expect("1-tap block");
        assert!((l[0] - 0.5).abs() < 1e-5 && (r[0] - 0.5).abs() < 1e-5);
        unit.reset();
        let mut l2 = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
        let mut r2 = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
        unit.process_stereo_block_128(&mut l2, &mut r2)
            .expect("1-tap after reset");
        assert_eq!(l, l2);
        assert_eq!(r, r2);
    }

    #[test]
    fn convolver_validation_rejects_invalid_inputs_cleanly() {
        assert!(PartitionedConvolver::new(&[1.0], 4_000).is_err());
        assert!(PartitionedConvolver::new(&[], 48_000).is_err());
        assert!(PartitionedConvolver::new(&[f32::NAN], 48_000).is_err());
        assert!(PartitionedConvolver::new(&vec![0.1; 80_000], 8_000).is_err());
        assert!(StereoPartitionedConvolver::new(&[1.0], &[1.0, 0.0], 48_000, 0.5).is_err());
        assert!(StereoPartitionedConvolver::new(&[1.0], &[1.0], 48_000, 1.5).is_err());
        assert!(StereoPartitionedConvolver::new(&[0.0], &[0.0], 48_000, 0.5).is_err());

        let mut mono = PartitionedConvolver::new(&[1.0], 48_000).expect("mono");
        let mut short_out = [0.0_f32; 64];
        assert!(mono.process_block_128(&[0.0; 64], &mut short_out).is_err());

        let mut stereo = StereoPartitionedConvolver::new(&[1.0], &[1.0], 48_000, 0.5).expect("st");
        assert!(stereo.set_wet_mix(f64::NAN).is_err());
        assert!(stereo.set_wet_mix(0.25).is_ok());
        assert!((stereo.wet_mix() - 0.25).abs() < 1e-12);
        let mut short_l = [0.0_f32; 64];
        let mut short_r = [0.0_f32; 64];
        assert!(
            stereo
                .process_stereo_block_128(&mut short_l, &mut short_r)
                .is_err()
        );
    }

    #[test]
    fn tail_stage_forward_and_inverse_ffts_never_collide_across_64_quanta() {
        for q in 0..64usize {
            let mut active_transforms = 0usize;
            for &(_, _, block_size, fft_q, ifft_q) in &TAIL_SPECS {
                let quanta_per_block = block_size / CONVOLUTION_BLOCK_SIZE;
                let r = q % quanta_per_block;
                if r == fft_q || r == ifft_q {
                    active_transforms += 1;
                }
            }
            assert!(
                active_transforms <= 1,
                "quantum {q} collided {active_transforms} tail FFT/IFFT transforms"
            );
        }
        // On Stage 3's heaviest quanta (15 and 63), both Stage 1 and Stage 2 must be completely idle.
        for heavy_q in [15usize, 63usize] {
            let r1 = heavy_q % 4;
            let r2 = heavy_q % 16;
            assert!(
                r1 > TAIL_SPECS[0].4,
                "Stage 1 active on heavy quantum {heavy_q}"
            );
            assert!(
                r2 > TAIL_SPECS[1].4,
                "Stage 2 active on heavy quantum {heavy_q}"
            );
        }
    }

    #[test]
    fn stereo_set_wet_mix_ramps_smoothly_over_12ms_without_step_clicks() {
        let sr = 48_000_u32;
        // Delayed unit-impulse IR (10-sample delay) so dry and wet differ sharply on a constant tone.
        let mut ir = vec![0.0_f32; 64];
        ir[10] = -1.0;
        let mut conv = StereoPartitionedConvolver::new(&ir, &ir, sr, 0.0).expect("stereo conv");
        let mut out_l = Vec::new();
        // Warm up steady dry signal (DC = 0.5).
        for _ in 0..2 {
            let mut l = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
            let mut r = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
            conv.process_stereo_block_128(&mut l, &mut r).unwrap();
            out_l.extend_from_slice(&l);
        }
        // Switch wet_mix 0.0 -> 1.0 (instantaneous step would jump by ~1.0 in one sample).
        conv.set_wet_mix(1.0).unwrap();
        for _ in 0..8 {
            let mut l = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
            let mut r = [0.5_f32; CONVOLUTION_BLOCK_SIZE];
            conv.process_stereo_block_128(&mut l, &mut r).unwrap();
            out_l.extend_from_slice(&l);
        }
        let max_step = out_l
            .windows(2)
            .map(|w| (w[1] - w[0]).abs())
            .fold(0.0_f32, f32::max);
        assert!(
            max_step < 0.01,
            "set_wet_mix produced audible step discontinuity {max_step}"
        );
        // After 12 ms (576 frames), output has settled to full wet (-0.5 * wet_norm_gain).
        let expected_wet = (conv.wet_norm_gain() * -0.5) as f32;
        let tail = *out_l.last().unwrap();
        assert!(
            (tail - expected_wet).abs() < 1e-4,
            "expected settled wet {expected_wet}, got {tail}"
        );
    }
}
