// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bipolar Stochastic Encoding and Logic

use std::fmt;

use rand::RngExt;

/// Fallback non-zero xorshift64 seed used if an unseeded OS RNG draw returns zero.
pub const NONZERO_DEFAULT_SEED: u64 = 0x9E37_79B9_7F4A_7C15;

/// Errors returned by validated bipolar bitstream and stochastic Kuramoto operations.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum StochasticError {
    /// A zero seed was supplied to a xorshift64 generator, whose zero state is absorbing.
    ZeroSeed,
    /// A bipolar bitstream input fell outside the representable closed interval `[-1.0, 1.0]` or was non-finite.
    OutOfRangeValue(f64),
    /// A Kuramoto coupling weight was non-finite (`NaN` or `±inf`).
    NonFiniteCoupling(f64),
    /// A Kuramoto oscillator state vector (`phases` or `omegas`) contained a non-finite value.
    NonFiniteState {
        /// Name of the state vector (`"phases"` or `"omegas"`).
        name: &'static str,
        /// The offending non-finite value.
        value: f64,
    },
    /// Integration step `dt` was non-finite or non-positive (`<= 0.0`).
    InvalidTimeStep(f64),
    /// A vector or matrix dimension disagreed with `num_oscillators`.
    DimensionMismatch,
}

impl fmt::Display for StochasticError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::ZeroSeed => {
                write!(f, "stochastic xorshift64 seed must be non-zero")
            }
            Self::OutOfRangeValue(v) => write!(
                f,
                "bipolar bitstream value {v} lies outside the representable range [-1.0, 1.0]"
            ),
            Self::NonFiniteCoupling(v) => {
                write!(f, "stochastic coupling weight must be finite, got {v}")
            }
            Self::NonFiniteState { name, value } => {
                write!(f, "stochastic state '{name}' must be finite, got {value}")
            }
            Self::InvalidTimeStep(dt) => {
                write!(
                    f,
                    "stochastic time step dt must be finite and positive, got {dt}"
                )
            }
            Self::DimensionMismatch => {
                write!(
                    f,
                    "oscillator vector or coupling matrix dimensions disagree with num_oscillators"
                )
            }
        }
    }
}

impl std::error::Error for StochasticError {}

#[inline]
pub(crate) fn xorshift64_next(state: &mut u64) -> u64 {
    debug_assert!(*state != 0, "xorshift64 state must be non-zero");
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

#[inline]
fn random_nonzero_seed() -> u64 {
    match rand::random::<u64>() {
        0 => NONZERO_DEFAULT_SEED,
        s => s,
    }
}

/// Represents a stochastic bitstream using packed 64-bit blocks for efficiency.
///
/// Bipolar stochastic streams represent real numbers within the closed
/// interval `[-1.0, 1.0]` via bit probability `p = (x + 1) / 2 in [0, 1]`.
/// Values outside `[-1.0, 1.0]` cannot be represented without explicit external
/// rescaling; use [`Bitstream::try_from_f64`] or [`Bitstream::from_f64_seeded`]
/// to refuse out-of-range inputs or zero seeds.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Bitstream {
    /// The bits, packed 64 to a block, least significant bit first within each
    /// block. When `bit_len` is not a multiple of 64 the final block's high bits
    /// are carriers of whatever the last operation left there rather than
    /// meaningful stream: [`Bitstream::mul`] sets them, because `!(0 ^ 0)` is
    /// all ones. Only [`Bitstream::to_f64`] masks them off, so a reader counting
    /// these blocks directly will not get the value the stream encodes.
    pub blocks: Vec<u64>,
    /// How many of the packed bits carry the value. The approximation error of
    /// every operation in this module falls with this length and with nothing
    /// else, so it is the one parameter that decides whether a result is worth
    /// reading.
    pub bit_len: usize,
}

impl Bitstream {
    /// Create an empty bitstream of `bit_len` bits initialised to zero.
    pub fn new(bit_len: usize) -> Self {
        let num_blocks = bit_len.div_ceil(64);
        Self {
            blocks: vec![0; num_blocks],
            bit_len,
        }
    }

    /// Deterministically encode a bipolar value in `[-1.0, 1.0]` using a non-zero xorshift64 `seed`.
    ///
    /// # Errors
    ///
    /// - [`StochasticError::ZeroSeed`] if `seed == 0` (xorshift64 locks permanently at zero).
    /// - [`StochasticError::OutOfRangeValue`] if `value` is non-finite or outside `[-1.0, 1.0]`.
    pub fn from_f64_seeded(value: f64, bit_len: usize, seed: u64) -> Result<Self, StochasticError> {
        if seed == 0 {
            return Err(StochasticError::ZeroSeed);
        }
        if !value.is_finite() || !(-1.0..=1.0).contains(&value) {
            return Err(StochasticError::OutOfRangeValue(value));
        }
        Ok(Self::encode_clamped_with_nonzero_seed(value, bit_len, seed))
    }

    /// Encode a bipolar value in `[-1.0, 1.0]` using a guaranteed non-zero random seed.
    ///
    /// # Errors
    ///
    /// Returns [`StochasticError::OutOfRangeValue`] if `value` is non-finite or
    /// outside the representable range `[-1.0, 1.0]`.
    pub fn try_from_f64(value: f64, bit_len: usize) -> Result<Self, StochasticError> {
        Self::from_f64_seeded(value, bit_len, random_nonzero_seed())
    }

    /// Generate a bipolar bitstream from a float in the representable range `[-1.0, 1.0]`.
    ///
    /// Uses a guaranteed non-zero xorshift64 seed (never locking at zero). For
    /// backwards compatibility with non-fallible callers, out-of-range inputs are
    /// clamped to `[-1.0, 1.0]`; callers that require explicit refusal of
    /// out-of-range values or deterministic seeding should call
    /// [`Self::try_from_f64`] or [`Self::from_f64_seeded`].
    pub fn from_f64(value: f64, bit_len: usize) -> Self {
        Self::encode_clamped_with_nonzero_seed(value, bit_len, random_nonzero_seed())
    }

    pub(crate) fn encode_clamped_with_nonzero_seed(value: f64, bit_len: usize, seed: u64) -> Self {
        let mut bs = Self::new(bit_len);
        let mut rng_state = if seed == 0 {
            NONZERO_DEFAULT_SEED
        } else {
            seed
        };
        let p = ((value + 1.0) / 2.0).clamp(0.0, 1.0);
        let threshold = (p * (u64::MAX as f64)) as u64;

        for block in &mut bs.blocks {
            let mut val = 0u64;
            for i in 0..64 {
                let sample = xorshift64_next(&mut rng_state);
                if sample < threshold {
                    val |= 1 << i;
                }
            }
            *block = val;
        }
        bs
    }

    /// Decode bipolar bitstream back to `f64` in `[-1.0, 1.0]` (`0.0` when `bit_len == 0`).
    pub fn to_f64(&self) -> f64 {
        if self.bit_len == 0 {
            return 0.0;
        }
        let mut ones = 0;
        let mut total = 0;

        for (i, &block) in self.blocks.iter().enumerate() {
            let bits = if i == self.blocks.len() - 1 && !self.bit_len.is_multiple_of(64) {
                // Mask the last block
                let mask = (1u64 << (self.bit_len % 64)) - 1;
                (block & mask).count_ones()
            } else {
                block.count_ones()
            };
            ones += bits;
            total += if i == self.blocks.len() - 1 && !self.bit_len.is_multiple_of(64) {
                self.bit_len % 64
            } else {
                64
            };
        }

        let p = ones as f64 / total as f64;
        // x = 2p - 1
        2.0 * p - 1.0
    }

    /// Stochastic multiplication using XNOR logic: `P(A XNOR B)` computes `A * B` in bipolar logic.
    pub fn mul(&self, other: &Self) -> Self {
        assert_eq!(self.bit_len, other.bit_len);
        let mut result = Self::new(self.bit_len);
        for i in 0..self.blocks.len() {
            // XNOR is NOT XOR
            result.blocks[i] = !(self.blocks[i] ^ other.blocks[i]);
        }
        result
    }

    /// Scaled addition `(A + B) / 2` using a random 0.5-probability MUX select line.
    pub fn add_scaled(&self, other: &Self) -> Self {
        assert_eq!(self.bit_len, other.bit_len);
        let mut result = Self::new(self.bit_len);
        let mut rng = rand::rng();

        for i in 0..self.blocks.len() {
            let sel = rng.random::<u64>(); // 50% probability mask
            result.blocks[i] = (self.blocks[i] & sel) | (other.blocks[i] & !sel);
        }
        result
    }

    /// Deterministic scaled addition `(A + B) / 2` using a non-zero xorshift64 `seed`.
    ///
    /// # Errors
    ///
    /// Returns [`StochasticError::ZeroSeed`] if `seed == 0`.
    ///
    /// # Panics
    ///
    /// Panics if `self.bit_len != other.bit_len`.
    pub fn add_scaled_seeded(&self, other: &Self, seed: u64) -> Result<Self, StochasticError> {
        if seed == 0 {
            return Err(StochasticError::ZeroSeed);
        }
        assert_eq!(self.bit_len, other.bit_len);
        let mut result = Self::new(self.bit_len);
        let mut state = seed;
        for i in 0..self.blocks.len() {
            let sel = xorshift64_next(&mut state);
            result.blocks[i] = (self.blocks[i] & sel) | (other.blocks[i] & !sel);
        }
        Ok(result)
    }
}

/// Intended namespace for bipolar stochastic arithmetic. **Needs inspection.**
///
/// This type has never had an implementation. It was declared in the commit
/// that created the crate, on 2026-04-01, and every revision of this file since
/// has carried the same bare declaration and no `impl` block. It has no
/// methods, no fields, and no caller anywhere in the workspace.
///
/// The commit that introduced it described three things — bipolar encoding,
/// XNOR multiplication and MUX addition — and all three landed in that same
/// commit as [`Bitstream::from_f64`], [`Bitstream::mul`] and
/// [`Bitstream::add_scaled`]. So the capability this name was reserved for
/// exists; it is reached through [`Bitstream`] instead.
///
/// It is retained rather than removed because a name placed deliberately may
/// carry an intent the code does not record, and that intent is worth
/// recovering before it is discarded. What is open is which of two things this
/// should become: a stateless facade over [`Bitstream`], giving the operations
/// named entry points, or nothing at all. Documenting it as it stands settles
/// neither — it records that the question is open and that no caller is
/// currently relying on the answer.
pub struct BipolarStochastic;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn zero_seed_is_refused_and_nonzero_seed_is_deterministic() {
        assert_eq!(
            Bitstream::from_f64_seeded(0.25, 1024, 0),
            Err(StochasticError::ZeroSeed)
        );
        let a = Bitstream::from_f64_seeded(0.25, 16_384, 0xCAFE_BABE).expect("valid seed");
        let b = Bitstream::from_f64_seeded(0.25, 16_384, 0xCAFE_BABE).expect("valid seed");
        assert_eq!(a, b);
        assert!((a.to_f64() - 0.25).abs() < 0.03, "decoded {}", a.to_f64());

        // Zero seed on add_scaled_seeded is also refused.
        assert_eq!(a.add_scaled_seeded(&b, 0), Err(StochasticError::ZeroSeed));
        let sum = a
            .add_scaled_seeded(&b, 0x1234_5678)
            .expect("valid mux seed");
        assert!((sum.to_f64() - 0.25).abs() < 0.04);
    }

    #[test]
    fn out_of_range_and_non_finite_values_are_refused() {
        for bad in [
            -1.0001,
            1.0001,
            5.0,
            f64::NAN,
            f64::INFINITY,
            f64::NEG_INFINITY,
        ] {
            assert!(matches!(
                Bitstream::try_from_f64(bad, 1024),
                Err(StochasticError::OutOfRangeValue(_))
            ));
            assert!(matches!(
                Bitstream::from_f64_seeded(bad, 1024, 42),
                Err(StochasticError::OutOfRangeValue(_))
            ));
        }
        // Boundary endpoints -1.0 and +1.0 are strictly representable.
        let neg_one = Bitstream::from_f64_seeded(-1.0, 1024, 7).expect("-1.0 valid");
        let pos_one = Bitstream::from_f64_seeded(1.0, 1024, 7).expect("+1.0 valid");
        assert_eq!(neg_one.to_f64(), -1.0);
        assert_eq!(pos_one.to_f64(), 1.0);
        assert_eq!(Bitstream::new(0).to_f64(), 0.0);
    }
}
