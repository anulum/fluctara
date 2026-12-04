// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Deterministic Precomputed Radix-2 and Real FFT Planner

//! Deterministic, `#![no_std]`-compatible radix-2 Cooley–Tukey and packed real FFT kernels.
//!
//! All twiddle factors are precomputed once at plan construction using pure-Rust
//! [`libm::sincos`] in `f64` and laid out contiguously per butterfly stage so:
//!
//! - Runtime transforms execute zero transcendental calls and zero per-call heap allocations.
//! - Arithmetic stays strictly scalar IEEE-754 across `x86_64`, `aarch64`, and `wasm32`
//!   with no architecture-dependent runtime SIMD dispatch.
//! - Allocation-free slice kernels ([`fill_bit_reversal`], [`fill_radix2_twiddles_f64`],
//!   [`fft_split_f64_with_tables`], [`fft_interleaved_f64_with_tables`]) are always available
//!   without `alloc`; reusable heap-backed plans ([`Radix2FftPlan64`], [`RealFftPlan64`])
//!   are provided under the `alloc` feature.

use core::f64::consts::TAU;

#[cfg(feature = "alloc")]
use alloc::vec;
#[cfg(feature = "alloc")]
use alloc::vec::Vec;

/// Exact number of stage-contiguous twiddle entries required for a length-`len` radix-2 FFT.
///
/// For power-of-two `len >= 2`, the sum of half-stage lengths `1 + 2 + 4 + ... + len/2`
/// equals `len - 1`. Length `0` and `1` require zero twiddle entries.
#[inline]
pub const fn radix2_twiddle_len(len: usize) -> usize {
    len.saturating_sub(1)
}

/// Populate `bit_rev` with the bit-reversal permutation for power-of-two length `bit_rev.len()`.
///
/// # Panics
///
/// Panics if `bit_rev.len()` is not a power of two.
pub fn fill_bit_reversal(bit_rev: &mut [usize]) {
    let n = bit_rev.len();
    assert!(
        n.is_power_of_two(),
        "FFT length must be a power of two, got {n}"
    );
    let mut j = 0_usize;
    for slot in bit_rev.iter_mut() {
        *slot = j;
        let mut bit = n >> 1;
        while (j & bit) != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
    }
}

/// Populate stage-contiguous forward twiddles `exp(-i * 2*pi*k / stage_len)` via [`libm::sincos`].
///
/// Both slices must have length `radix2_twiddle_len(fft_len) = fft_len - 1` for a power-of-two
/// `fft_len >= 1`. Stage `stage_len` occupies offset `(stage_len / 2 - 1)..(stage_len - 1)`.
///
/// # Panics
///
/// Panics if `tw_re.len() != tw_im.len()` or `tw_re.len() + 1` is not a power of two.
pub fn fill_radix2_twiddles_f64(tw_re: &mut [f64], tw_im: &mut [f64]) {
    assert_eq!(
        tw_re.len(),
        tw_im.len(),
        "twiddle real and imaginary tables must share the same length"
    );
    let n = tw_re.len() + 1;
    assert!(
        n.is_power_of_two(),
        "twiddle table length + 1 must be a power of two, got {n}"
    );
    let mut offset = 0_usize;
    let mut stage_len = 2_usize;
    while stage_len <= n {
        let half = stage_len >> 1;
        let step = -TAU / (stage_len as f64);
        for k in 0..half {
            let (sin_a, cos_a) = libm::sincos(step * (k as f64));
            tw_re[offset + k] = cos_a;
            tw_im[offset + k] = sin_a;
        }
        offset += half;
        stage_len <<= 1;
    }
}

/// Run an in-place split-array radix-2 FFT or IFFT using caller-supplied precomputed tables.
///
/// Forward (`inverse == false`) computes the unnormalised transform with negative exponent
/// `exp(-i * 2*pi*k*n / N)`. Inverse (`inverse == true`) conjugates stage twiddles and divides
/// by `N`. Stage `2` and stage `4` execute multiplication-free butterflies.
///
/// # Panics
///
/// Panics in debug or release if buffer and table lengths do not match a common power of two.
pub fn fft_split_f64_with_tables(
    real: &mut [f64],
    imag: &mut [f64],
    bit_rev: &[usize],
    tw_re: &[f64],
    tw_im: &[f64],
    inverse: bool,
) {
    let n = real.len();
    assert_eq!(imag.len(), n, "split FFT real/imag length mismatch");
    assert_eq!(bit_rev.len(), n, "split FFT bit-reversal table mismatch");
    assert_eq!(
        tw_re.len(),
        radix2_twiddle_len(n),
        "split FFT twiddle real table mismatch"
    );
    assert_eq!(
        tw_im.len(),
        radix2_twiddle_len(n),
        "split FFT twiddle imag table mismatch"
    );
    if n <= 1 {
        return;
    }

    for (i, &rev) in bit_rev.iter().enumerate() {
        if i < rev {
            real.swap(i, rev);
            imag.swap(i, rev);
        }
    }

    // Stage 2: twiddle is identically (1, 0), so no multiplications are needed.
    for (re_chunk, im_chunk) in real
        .as_chunks_mut::<2>()
        .0
        .iter_mut()
        .zip(imag.as_chunks_mut::<2>().0.iter_mut())
    {
        let ur = re_chunk[0];
        let vr = re_chunk[1];
        let ui = im_chunk[0];
        let vi = im_chunk[1];
        re_chunk[0] = ur + vr;
        re_chunk[1] = ur - vr;
        im_chunk[0] = ui + vi;
        im_chunk[1] = ui - vi;
    }

    // Stage 4: twiddles are (1, 0) and (0, -1) for forward or (0, +1) for inverse.
    if n >= 4 {
        if inverse {
            for (re_chunk, im_chunk) in real
                .as_chunks_mut::<4>()
                .0
                .iter_mut()
                .zip(imag.as_chunks_mut::<4>().0.iter_mut())
            {
                let u0r = re_chunk[0];
                let u0i = im_chunk[0];
                let v0r = re_chunk[2];
                let v0i = im_chunk[2];
                re_chunk[0] = u0r + v0r;
                im_chunk[0] = u0i + v0i;
                re_chunk[2] = u0r - v0r;
                im_chunk[2] = u0i - v0i;

                // Multiply (re_chunk[3], im_chunk[3]) by +i -> (-im, +re).
                let u1r = re_chunk[1];
                let u1i = im_chunk[1];
                let t1r = -im_chunk[3];
                let t1i = re_chunk[3];
                re_chunk[1] = u1r + t1r;
                im_chunk[1] = u1i + t1i;
                re_chunk[3] = u1r - t1r;
                im_chunk[3] = u1i - t1i;
            }
        } else {
            for (re_chunk, im_chunk) in real
                .as_chunks_mut::<4>()
                .0
                .iter_mut()
                .zip(imag.as_chunks_mut::<4>().0.iter_mut())
            {
                let u0r = re_chunk[0];
                let u0i = im_chunk[0];
                let v0r = re_chunk[2];
                let v0i = im_chunk[2];
                re_chunk[0] = u0r + v0r;
                im_chunk[0] = u0i + v0i;
                re_chunk[2] = u0r - v0r;
                im_chunk[2] = u0i - v0i;

                // Multiply (re_chunk[3], im_chunk[3]) by -i -> (+im, -re).
                let u1r = re_chunk[1];
                let u1i = im_chunk[1];
                let t1r = im_chunk[3];
                let t1i = -re_chunk[3];
                re_chunk[1] = u1r + t1r;
                im_chunk[1] = u1i + t1i;
                re_chunk[3] = u1r - t1r;
                im_chunk[3] = u1i - t1i;
            }
        }
    }

    // General stages len = 8, 16, ..., n with stage-contiguous twiddles.
    let mut tw_offset = 3_usize; // skips stage-2 (1) and stage-4 (2) entries
    let mut stage_len = 8_usize;
    while stage_len <= n {
        let half = stage_len >> 1;
        let stage_re = &tw_re[tw_offset..tw_offset + half];
        let stage_im = &tw_im[tw_offset..tw_offset + half];
        if inverse {
            for (re_chunk, im_chunk) in real
                .chunks_exact_mut(stage_len)
                .zip(imag.chunks_exact_mut(stage_len))
            {
                let (re_lo, re_hi) = re_chunk.split_at_mut(half);
                let (im_lo, im_hi) = im_chunk.split_at_mut(half);
                for k in 0..half {
                    let wr = stage_re[k];
                    let wi = stage_im[k];
                    let vr = re_hi[k];
                    let vi = im_hi[k];
                    // Conjugate twiddle (wr, -wi): (vr + i*vi)*(wr - i*wi)
                    let tr = wr * vr + wi * vi;
                    let ti = wr * vi - wi * vr;
                    let ur = re_lo[k];
                    let ui = im_lo[k];
                    re_lo[k] = ur + tr;
                    im_lo[k] = ui + ti;
                    re_hi[k] = ur - tr;
                    im_hi[k] = ui - ti;
                }
            }
        } else {
            for (re_chunk, im_chunk) in real
                .chunks_exact_mut(stage_len)
                .zip(imag.chunks_exact_mut(stage_len))
            {
                let (re_lo, re_hi) = re_chunk.split_at_mut(half);
                let (im_lo, im_hi) = im_chunk.split_at_mut(half);
                for k in 0..half {
                    let wr = stage_re[k];
                    let wi = stage_im[k];
                    let vr = re_hi[k];
                    let vi = im_hi[k];
                    let tr = wr * vr - wi * vi;
                    let ti = wi * vr + wr * vi;
                    let ur = re_lo[k];
                    let ui = im_lo[k];
                    re_lo[k] = ur + tr;
                    im_lo[k] = ui + ti;
                    re_hi[k] = ur - tr;
                    im_hi[k] = ui - ti;
                }
            }
        }
        tw_offset += half;
        stage_len <<= 1;
    }

    if inverse {
        let inv_n = 1.0 / (n as f64);
        for (r, im) in real.iter_mut().zip(imag.iter_mut()) {
            *r *= inv_n;
            *im *= inv_n;
        }
    }
}

/// Run an in-place complex radix-2 FFT or IFFT over any caller complex type `T` without copying.
///
/// The accessor closures `get` and `set` monomorphise directly to field access on types such as
/// `num_complex::Complex64` or `(f64, f64)` without introducing external dependencies.
///
/// # Panics
///
/// Panics if buffer and table lengths do not match a common power of two.
pub fn fft_interleaved_f64_with_tables<T: Copy>(
    buf: &mut [T],
    bit_rev: &[usize],
    tw_re: &[f64],
    tw_im: &[f64],
    inverse: bool,
    get: impl Fn(T) -> (f64, f64),
    set: impl Fn(f64, f64) -> T,
) {
    let n = buf.len();
    assert_eq!(bit_rev.len(), n, "complex FFT bit-reversal table mismatch");
    assert_eq!(
        tw_re.len(),
        radix2_twiddle_len(n),
        "complex FFT twiddle real table mismatch"
    );
    assert_eq!(
        tw_im.len(),
        radix2_twiddle_len(n),
        "complex FFT twiddle imag table mismatch"
    );
    if n <= 1 {
        return;
    }

    for (i, &rev) in bit_rev.iter().enumerate() {
        if i < rev {
            buf.swap(i, rev);
        }
    }

    // Stage 2: multiplication-free butterflies.
    for chunk in buf.as_chunks_mut::<2>().0 {
        let (ur, ui) = get(chunk[0]);
        let (vr, vi) = get(chunk[1]);
        chunk[0] = set(ur + vr, ui + vi);
        chunk[1] = set(ur - vr, ui - vi);
    }

    // Stage 4: multiplication-free butterflies.
    if n >= 4 {
        if inverse {
            for chunk in buf.as_chunks_mut::<4>().0 {
                let (u0r, u0i) = get(chunk[0]);
                let (v0r, v0i) = get(chunk[2]);
                chunk[0] = set(u0r + v0r, u0i + v0i);
                chunk[2] = set(u0r - v0r, u0i - v0i);

                let (u1r, u1i) = get(chunk[1]);
                let (v1r, v1i) = get(chunk[3]);
                let (t1r, t1i) = (-v1i, v1r);
                chunk[1] = set(u1r + t1r, u1i + t1i);
                chunk[3] = set(u1r - t1r, u1i - t1i);
            }
        } else {
            for chunk in buf.as_chunks_mut::<4>().0 {
                let (u0r, u0i) = get(chunk[0]);
                let (v0r, v0i) = get(chunk[2]);
                chunk[0] = set(u0r + v0r, u0i + v0i);
                chunk[2] = set(u0r - v0r, u0i - v0i);

                let (u1r, u1i) = get(chunk[1]);
                let (v1r, v1i) = get(chunk[3]);
                let (t1r, t1i) = (v1i, -v1r);
                chunk[1] = set(u1r + t1r, u1i + t1i);
                chunk[3] = set(u1r - t1r, u1i - t1i);
            }
        }
    }

    let mut tw_offset = 3_usize;
    let mut stage_len = 8_usize;
    while stage_len <= n {
        let half = stage_len >> 1;
        let stage_re = &tw_re[tw_offset..tw_offset + half];
        let stage_im = &tw_im[tw_offset..tw_offset + half];
        if inverse {
            for chunk in buf.chunks_exact_mut(stage_len) {
                let (lo, hi) = chunk.split_at_mut(half);
                for k in 0..half {
                    let (ur, ui) = get(lo[k]);
                    let (vr, vi) = get(hi[k]);
                    let wr = stage_re[k];
                    let wi = stage_im[k];
                    let tr = wr * vr + wi * vi;
                    let ti = wr * vi - wi * vr;
                    lo[k] = set(ur + tr, ui + ti);
                    hi[k] = set(ur - tr, ui - ti);
                }
            }
        } else {
            for chunk in buf.chunks_exact_mut(stage_len) {
                let (lo, hi) = chunk.split_at_mut(half);
                for k in 0..half {
                    let (ur, ui) = get(lo[k]);
                    let (vr, vi) = get(hi[k]);
                    let wr = stage_re[k];
                    let wi = stage_im[k];
                    let tr = wr * vr - wi * vi;
                    let ti = wi * vr + wr * vi;
                    lo[k] = set(ur + tr, ui + ti);
                    hi[k] = set(ur - tr, ui - ti);
                }
            }
        }
        tw_offset += half;
        stage_len <<= 1;
    }

    if inverse {
        let inv_n = 1.0 / (n as f64);
        for slot in buf.iter_mut() {
            let (r, im) = get(*slot);
            *slot = set(r * inv_n, im * inv_n);
        }
    }
}

/// Reusable precomputed `f64` radix-2 complex FFT plan backed by `libm` twiddles.
#[cfg(feature = "alloc")]
#[derive(Debug, Clone)]
pub struct Radix2FftPlan64 {
    len: usize,
    bit_rev: Vec<usize>,
    tw_re: Vec<f64>,
    tw_im: Vec<f64>,
}

#[cfg(feature = "alloc")]
impl Radix2FftPlan64 {
    /// Construct a precomputed plan for power-of-two `len >= 1`, returning `None` otherwise.
    pub fn try_new(len: usize) -> Option<Self> {
        if !len.is_power_of_two() {
            return None;
        }
        let mut bit_rev = vec![0_usize; len];
        fill_bit_reversal(&mut bit_rev);
        let tw_len = radix2_twiddle_len(len);
        let mut tw_re = vec![0.0_f64; tw_len];
        let mut tw_im = vec![0.0_f64; tw_len];
        if len >= 2 {
            fill_radix2_twiddles_f64(&mut tw_re, &mut tw_im);
        }
        Some(Self {
            len,
            bit_rev,
            tw_re,
            tw_im,
        })
    }

    /// Construct a precomputed plan for power-of-two `len >= 1`.
    ///
    /// # Panics
    ///
    /// Panics if `len` is zero or not a power of two.
    pub fn new(len: usize) -> Self {
        Self::try_new(len).expect("Radix2FftPlan64 requires a power-of-two length >= 1")
    }

    /// Transform length in complex samples.
    #[inline]
    pub const fn len(&self) -> usize {
        self.len
    }

    /// Always `false` for valid plans (`len >= 1`).
    #[inline]
    pub const fn is_empty(&self) -> bool {
        self.len == 0
    }

    /// Execute the unnormalised forward FFT in place over split `(real, imag)` slices.
    pub fn fft_split_in_place(&self, real: &mut [f64], imag: &mut [f64]) {
        fft_split_f64_with_tables(real, imag, &self.bit_rev, &self.tw_re, &self.tw_im, false);
    }

    /// Execute the `1/N`-normalised inverse FFT in place over split `(real, imag)` slices.
    pub fn ifft_split_in_place(&self, real: &mut [f64], imag: &mut [f64]) {
        fft_split_f64_with_tables(real, imag, &self.bit_rev, &self.tw_re, &self.tw_im, true);
    }

    /// Execute the unnormalised forward FFT in place over a caller complex slice.
    pub fn fft_complex_in_place<T: Copy>(
        &self,
        buf: &mut [T],
        get: impl Fn(T) -> (f64, f64),
        set: impl Fn(f64, f64) -> T,
    ) {
        fft_interleaved_f64_with_tables(
            buf,
            &self.bit_rev,
            &self.tw_re,
            &self.tw_im,
            false,
            get,
            set,
        );
    }

    /// Execute the `1/N`-normalised inverse FFT in place over a caller complex slice.
    pub fn ifft_complex_in_place<T: Copy>(
        &self,
        buf: &mut [T],
        get: impl Fn(T) -> (f64, f64),
        set: impl Fn(f64, f64) -> T,
    ) {
        fft_interleaved_f64_with_tables(
            buf,
            &self.bit_rev,
            &self.tw_re,
            &self.tw_im,
            true,
            get,
            set,
        );
    }
}

/// Reusable precomputed packed length-`N/2` real-to-half-spectrum `f64` FFT plan.
///
/// Packs even/odd samples of a power-of-two length-`N` (`N >= 4`) real signal into a
/// length-`N/2` complex transform via [`Radix2FftPlan64`], halving butterfly work and
/// producing the exact `N/2 + 1` Hermitian bins deterministically across architectures.
#[cfg(feature = "alloc")]
#[derive(Debug, Clone)]
pub struct RealFftPlan64 {
    real_len: usize,
    half_plan: Radix2FftPlan64,
    unpack_re: Vec<f64>,
    unpack_im: Vec<f64>,
}

#[cfg(feature = "alloc")]
impl RealFftPlan64 {
    /// Construct a real FFT plan for power-of-two `real_len >= 4`, returning `None` otherwise.
    pub fn try_new(real_len: usize) -> Option<Self> {
        if real_len < 4 || !real_len.is_power_of_two() {
            return None;
        }
        let half_len = real_len >> 1;
        let quarter = half_len >> 1;
        let half_plan = Radix2FftPlan64::new(half_len);
        let mut unpack_re = Vec::with_capacity(quarter);
        let mut unpack_im = Vec::with_capacity(quarter);
        let step = -TAU / (real_len as f64);
        for k in 0..quarter {
            let (sin_a, cos_a) = libm::sincos(step * (k as f64));
            unpack_re.push(cos_a);
            unpack_im.push(sin_a);
        }
        Some(Self {
            real_len,
            half_plan,
            unpack_re,
            unpack_im,
        })
    }

    /// Construct a real FFT plan for power-of-two `real_len >= 4`.
    ///
    /// # Panics
    ///
    /// Panics if `real_len < 4` or is not a power of two.
    pub fn new(real_len: usize) -> Self {
        Self::try_new(real_len).expect("RealFftPlan64 requires a power-of-two length >= 4")
    }

    /// Real-domain frame length `N`.
    #[inline]
    pub const fn real_len(&self) -> usize {
        self.real_len
    }

    /// Half-spectrum bin count `N / 2 + 1`.
    #[inline]
    pub const fn spectrum_len(&self) -> usize {
        (self.real_len >> 1) + 1
    }

    /// Scratch buffer length `N / 2` required for `scratch_re` and `scratch_im`.
    #[inline]
    pub const fn scratch_len(&self) -> usize {
        self.real_len >> 1
    }

    /// Compute the unnormalised forward half-spectrum (`N/2 + 1` bins) of `input` into
    /// `(out_re, out_im)` using caller-supplied length-`N/2` scratch slices (zero allocation).
    ///
    /// # Panics
    ///
    /// Panics if any slice length does not match the plan dimensions.
    pub fn rfft_split(
        &self,
        input: &[f64],
        out_re: &mut [f64],
        out_im: &mut [f64],
        scratch_re: &mut [f64],
        scratch_im: &mut [f64],
    ) {
        let n = self.real_len;
        let m = n >> 1;
        assert_eq!(input.len(), n, "rfft input length mismatch");
        assert_eq!(out_re.len(), m + 1, "rfft out_re length mismatch");
        assert_eq!(out_im.len(), m + 1, "rfft out_im length mismatch");
        assert_eq!(scratch_re.len(), m, "rfft scratch_re length mismatch");
        assert_eq!(scratch_im.len(), m, "rfft scratch_im length mismatch");

        for (idx, pair) in input.as_chunks::<2>().0.iter().enumerate() {
            scratch_re[idx] = pair[0];
            scratch_im[idx] = pair[1];
        }
        self.half_plan.fft_split_in_place(scratch_re, scratch_im);

        let z0_re = scratch_re[0];
        let z0_im = scratch_im[0];
        out_re[0] = z0_re + z0_im;
        out_im[0] = 0.0;
        out_re[m] = z0_re - z0_im;
        out_im[m] = 0.0;

        let quarter = m >> 1;
        out_re[quarter] = scratch_re[quarter];
        out_im[quarter] = -scratch_im[quarter];

        for k in 1..quarter {
            let mirror = m - k;
            let zk_re = scratch_re[k];
            let zk_im = scratch_im[k];
            let zm_re = scratch_re[mirror];
            let zm_im = scratch_im[mirror];

            let e_re = 0.5 * (zk_re + zm_re);
            let e_im = 0.5 * (zk_im - zm_im);
            let o_re = 0.5 * (zk_im + zm_im);
            let o_im = 0.5 * (zm_re - zk_re);

            let wr = self.unpack_re[k];
            let wi = self.unpack_im[k];
            let t_re = wr * o_re - wi * o_im;
            let t_im = wr * o_im + wi * o_re;

            out_re[k] = e_re + t_re;
            out_im[k] = e_im + t_im;
            out_re[mirror] = e_re - t_re;
            out_im[mirror] = t_im - e_im;
        }
    }

    /// Compute the `1/N`-normalised inverse real transform from `N/2 + 1` Hermitian bins
    /// `(in_re, in_im)` into `out` using caller-supplied length-`N/2` scratch slices.
    ///
    /// # Panics
    ///
    /// Panics if any slice length does not match the plan dimensions.
    pub fn irfft_split(
        &self,
        in_re: &[f64],
        in_im: &[f64],
        out: &mut [f64],
        scratch_re: &mut [f64],
        scratch_im: &mut [f64],
    ) {
        let n = self.real_len;
        let m = n >> 1;
        assert_eq!(in_re.len(), m + 1, "irfft in_re length mismatch");
        assert_eq!(in_im.len(), m + 1, "irfft in_im length mismatch");
        assert_eq!(out.len(), n, "irfft out length mismatch");
        assert_eq!(scratch_re.len(), m, "irfft scratch_re length mismatch");
        assert_eq!(scratch_im.len(), m, "irfft scratch_im length mismatch");

        scratch_re[0] = 0.5 * (in_re[0] + in_re[m]);
        scratch_im[0] = 0.5 * (in_re[0] - in_re[m]);

        let quarter = m >> 1;
        scratch_re[quarter] = in_re[quarter];
        scratch_im[quarter] = -in_im[quarter];

        for k in 1..quarter {
            let mirror = m - k;
            let xk_re = in_re[k];
            let xk_im = in_im[k];
            let xm_re = in_re[mirror];
            let xm_im = in_im[mirror];

            let e_re = 0.5 * (xk_re + xm_re);
            let e_im = 0.5 * (xk_im - xm_im);
            let d_re = 0.5 * (xk_re - xm_re);
            let d_im = 0.5 * (xk_im + xm_im);

            let wr = self.unpack_re[k];
            let wi = self.unpack_im[k];
            let o_re = d_re * wr + d_im * wi;
            let o_im = d_im * wr - d_re * wi;

            scratch_re[k] = e_re - o_im;
            scratch_im[k] = e_im + o_re;
            scratch_re[mirror] = e_re + o_im;
            scratch_im[mirror] = o_re - e_im;
        }

        self.half_plan.ifft_split_in_place(scratch_re, scratch_im);

        for (idx, pair) in out.as_chunks_mut::<2>().0.iter_mut().enumerate() {
            pair[0] = scratch_re[idx];
            pair[1] = scratch_im[idx];
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reference_dft(re: &[f64], im: &[f64]) -> ([(f64, f64); 16], usize) {
        let n = re.len();
        assert!(n <= 16);
        let mut out = [(0.0, 0.0); 16];
        for (k, slot) in out.iter_mut().take(n).enumerate() {
            let mut sr = 0.0;
            let mut si = 0.0;
            for j in 0..n {
                let angle = -TAU * (k as f64) * (j as f64) / (n as f64);
                let (s, c) = libm::sincos(angle);
                sr += re[j] * c - im[j] * s;
                si += re[j] * s + im[j] * c;
            }
            *slot = (sr, si);
        }
        (out, n)
    }

    #[test]
    fn no_alloc_split_and_interleaved_match_reference_dft_and_roundtrip() {
        let mut bit_rev = [0_usize; 16];
        let mut tw_re = [0.0_f64; 15];
        let mut tw_im = [0.0_f64; 15];
        fill_bit_reversal(&mut bit_rev);
        fill_radix2_twiddles_f64(&mut tw_re, &mut tw_im);

        let mut re = [0.0_f64; 16];
        let mut im = [0.0_f64; 16];
        let mut pairs = [(0.0_f64, 0.0_f64); 16];
        for i in 0..16 {
            re[i] = libm::sin(0.37 * (i as f64)) + 0.25 * (i as f64);
            im[i] = libm::cos(0.61 * (i as f64)) - 0.1 * (i as f64);
            pairs[i] = (re[i], im[i]);
        }
        let orig_re = re;
        let orig_im = im;
        let (expected, _) = reference_dft(&re, &im);

        fft_split_f64_with_tables(&mut re, &mut im, &bit_rev, &tw_re, &tw_im, false);
        fft_interleaved_f64_with_tables(
            &mut pairs,
            &bit_rev,
            &tw_re,
            &tw_im,
            false,
            |p| p,
            |r, i| (r, i),
        );

        for k in 0..16 {
            assert!((re[k] - expected[k].0).abs() < 1e-12, "re mismatch at {k}");
            assert!((im[k] - expected[k].1).abs() < 1e-12, "im mismatch at {k}");
            assert_eq!(re[k].to_bits(), pairs[k].0.to_bits());
            assert_eq!(im[k].to_bits(), pairs[k].1.to_bits());
        }

        fft_split_f64_with_tables(&mut re, &mut im, &bit_rev, &tw_re, &tw_im, true);
        fft_interleaved_f64_with_tables(
            &mut pairs,
            &bit_rev,
            &tw_re,
            &tw_im,
            true,
            |p| p,
            |r, i| (r, i),
        );

        for i in 0..16 {
            assert!((re[i] - orig_re[i]).abs() < 1e-12);
            assert!((im[i] - orig_im[i]).abs() < 1e-12);
            assert_eq!(re[i].to_bits(), pairs[i].0.to_bits());
            assert_eq!(im[i].to_bits(), pairs[i].1.to_bits());
        }
    }

    #[cfg(feature = "alloc")]
    #[test]
    fn real_fft_plan_matches_complex_fft_and_roundtrips_across_sizes() {
        for n in [4_usize, 8, 16, 64, 256, 1024] {
            let real_plan = RealFftPlan64::new(n);
            let complex_plan = Radix2FftPlan64::new(n);

            let input: Vec<f64> = (0..n)
                .map(|i| {
                    let x = i as f64 / n as f64;
                    0.7 * libm::sin(TAU * 3.0 * x) - 0.4 * libm::cos(TAU * 11.0 * x)
                        + 0.15 * ((i % 7) as f64 - 3.0)
                })
                .collect();

            let mut c_re = input.clone();
            let mut c_im = vec![0.0_f64; n];
            complex_plan.fft_split_in_place(&mut c_re, &mut c_im);

            let mut out_re = vec![0.0_f64; real_plan.spectrum_len()];
            let mut out_im = vec![0.0_f64; real_plan.spectrum_len()];
            let mut sc_re = vec![0.0_f64; real_plan.scratch_len()];
            let mut sc_im = vec![0.0_f64; real_plan.scratch_len()];
            real_plan.rfft_split(&input, &mut out_re, &mut out_im, &mut sc_re, &mut sc_im);

            for k in 0..=n / 2 {
                assert!(
                    (out_re[k] - c_re[k]).abs() < 1e-11,
                    "n={n} bin={k} re: {} vs {}",
                    out_re[k],
                    c_re[k]
                );
                assert!(
                    (out_im[k] - c_im[k]).abs() < 1e-11,
                    "n={n} bin={k} im: {} vs {}",
                    out_im[k],
                    c_im[k]
                );
            }

            let mut recon = vec![0.0_f64; n];
            real_plan.irfft_split(&out_re, &out_im, &mut recon, &mut sc_re, &mut sc_im);
            for i in 0..n {
                assert!(
                    (recon[i] - input[i]).abs() < 1e-12,
                    "n={n} i={i}: {} vs {}",
                    recon[i],
                    input[i]
                );
            }
        }
    }

    #[cfg(feature = "alloc")]
    #[test]
    fn plan_constructors_reject_non_power_of_two_and_small_sizes() {
        assert!(Radix2FftPlan64::try_new(0).is_none());
        assert!(Radix2FftPlan64::try_new(3).is_none());
        assert!(Radix2FftPlan64::try_new(1).is_some());
        assert!(Radix2FftPlan64::try_new(2).is_some());
        assert!(RealFftPlan64::try_new(0).is_none());
        assert!(RealFftPlan64::try_new(2).is_none());
        assert!(RealFftPlan64::try_new(6).is_none());
        assert!(RealFftPlan64::try_new(4).is_some());
    }
}
