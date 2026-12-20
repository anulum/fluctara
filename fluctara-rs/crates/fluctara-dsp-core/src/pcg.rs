// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Reproducible oscillator and harmony sampling

//! PCG XSL RR 128/64 with a multiplicative state transition.
//!
//! The seed expansion and order of normal draws are part of each solver's
//! replay format. Tonnetz and the complex oscillator solver use the folded
//! seed. The phase solver expands its seed with SplitMix64 and consumes one
//! normal per noisy oscillator, retaining the other across time steps.

/// Deterministic 128-bit PCG64-MCG stream for simulation and synthesis.
#[derive(Debug, Clone)]
pub struct Pcg64Mcg {
    state: u128,
}

impl Pcg64Mcg {
    const MULTIPLIER: u128 = 0x2360_ED05_1FC6_5DA4_4385_DF64_9FCC_F645;

    /// Expand the Tonnetz and Kuramoto V2 seed by folding the first product.
    #[must_use]
    pub fn from_seed(seed: u64) -> Self {
        let x = (u128::from(seed) | 1).wrapping_mul(Self::MULTIPLIER);
        Self {
            state: (x ^ (x >> 64)) | 1,
        }
    }

    #[inline]
    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_mul(Self::MULTIPLIER);
        let bits = ((self.state >> 64) ^ self.state) as u64;
        bits.rotate_right((self.state >> 122) as u32)
    }

    /// Draw a uniform sample in [0, 1) from the high 53 output bits.
    #[inline]
    pub fn next_unit_f64(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 * (1.0 / ((1_u64 << 53) as f64))
    }

    /// Draw the real and imaginary noise components of one Kuramoto V2 step.
    #[inline]
    pub fn next_normal_pair(&mut self) -> (f64, f64) {
        self.polar_pair(1.0e-30)
    }

    // The two solvers historically reject different radii near the origin.
    #[inline]
    fn polar_pair(&mut self, min_radius_squared: f64) -> (f64, f64) {
        loop {
            let u = 2.0 * self.next_unit_f64() - 1.0;
            let v = 2.0 * self.next_unit_f64() - 1.0;
            let s = u * u + v * v;
            if s > min_radius_squared && s < 1.0 {
                let scale = libm::sqrt(-2.0 * libm::log(s) / s);
                return (u * scale, v * scale);
            }
        }
    }
}

/// Scalar normal sampler preserving the Kuramoto V1 seed and spare draw.
#[derive(Debug, Clone)]
pub struct ScalarNormalStream {
    stream: Pcg64Mcg,
    spare: Option<f64>,
}

impl ScalarNormalStream {
    /// Expand the low and high state words with successive SplitMix64 draws.
    #[must_use]
    pub fn new(seed: u64) -> Self {
        const STEP: u64 = 0x9E37_79B9_7F4A_7C15;
        fn splitmix64(mut x: u64) -> u64 {
            x = x.wrapping_add(STEP);
            x = (x ^ (x >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
            x = (x ^ (x >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
            x ^ (x >> 31)
        }
        let low = u128::from(splitmix64(seed));
        let high = u128::from(splitmix64(seed.wrapping_add(STEP)));
        Self {
            stream: Pcg64Mcg {
                state: (high << 64) | low | 1,
            },
            spare: None,
        }
    }

    /// Return the next normal sample, consuming both members of each polar pair in order.
    #[inline]
    pub fn next_normal(&mut self) -> f64 {
        if let Some(value) = self.spare.take() {
            return value;
        }
        let (first, second) = self.stream.polar_pair(1.0e-300);
        self.spare = Some(second);
        first
    }
}

#[cfg(test)]
mod tests {
    use super::{Pcg64Mcg, ScalarNormalStream};

    // IEEE-754 words from the original three implementations, before consolidation.
    #[test]
    fn tonnetz_uniform_stream_preserves_the_zero_seed() {
        let mut stream = Pcg64Mcg::from_seed(0);
        let expected = [
            0x3fd8_001b_79d0_2c04,
            0x3fe0_9142_2d61_5e92,
            0x3fed_cd4e_8cce_e202,
            0x3fda_445e_84fb_4b72,
            0x3fc2_d271_3b22_9480,
            0x3fed_78e8_27e8_0a9b,
            0x3f98_09ba_8d7a_9020,
            0x3fec_1b40_d828_32f5,
        ];
        assert_eq!(expected, expected.map(|_| stream.next_unit_f64().to_bits()));
    }

    #[test]
    fn complex_noise_preserves_real_then_imaginary_order() {
        let mut stream = Pcg64Mcg::from_seed(42);
        let expected = [
            0xbffc_2deb_eed3_8751,
            0x3fb3_c72f_416e_026b,
            0x3fcb_c747_78cc_4278,
            0xbfc9_77c7_1206_beef,
            0xbfe0_a7f8_2e5c_0bc8,
            0x3fdf_e46f_0138_4b8b,
            0xbfe6_2b9d_9ca6_f668,
            0xbfe1_5d0c_e8cf_1a23,
        ];
        for &pair in expected.as_chunks::<2>().0 {
            let (re, im) = stream.next_normal_pair();
            assert_eq!(pair, [re.to_bits(), im.to_bits()]);
        }
    }

    #[test]
    fn phase_noise_preserves_wrapping_seed_and_pending_draw_on_clone() {
        let mut stream = ScalarNormalStream::new(u64::MAX);
        let expected = [
            0xbff5_c912_f278_b764,
            0x3fcb_b487_c872_0dfa,
            0xbfed_3f3e_3db8_5e7c,
            0xbff2_a370_f8a3_629f,
            0x3ffa_a672_d5a6_a93f,
            0x3feb_6bc0_4944_90d9,
            0x3fe6_7431_2483_7dd7,
            0xbfe8_ce0e_4cd1_cb84,
        ];
        assert_eq!(stream.next_normal().to_bits(), expected[0]);
        let mut replay = stream.clone();
        for &word in &expected[1..] {
            assert_eq!(stream.next_normal().to_bits(), word);
            assert_eq!(replay.next_normal().to_bits(), word);
        }
    }
}
