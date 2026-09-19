// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bipolar Stochastic Encoding and Logic

use rand::RngExt;

/// Represents a stochastic bitstream using packed 64-bit blocks for efficiency.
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
    /// Create an empty bitstream
    pub fn new(bit_len: usize) -> Self {
        let num_blocks = bit_len.div_ceil(64);
        Self {
            blocks: vec![0; num_blocks],
            bit_len,
        }
    }

    /// Generate a bipolar bitstream from a float in [-1.0, 1.0]
    pub fn from_f64(value: f64, bit_len: usize) -> Self {
        let mut bs = Self::new(bit_len);
        let mut rng_state = rand::random::<u64>();
        let p = ((value + 1.0) / 2.0).clamp(0.0, 1.0);
        let threshold = (p * (u64::MAX as f64)) as u64;

        for block in &mut bs.blocks {
            let mut val = 0u64;
            for i in 0..64 {
                // Xorshift64
                rng_state ^= rng_state << 13;
                rng_state ^= rng_state >> 7;
                rng_state ^= rng_state << 17;
                if rng_state < threshold {
                    val |= 1 << i;
                }
            }
            *block = val;
        }
        bs
    }

    /// Decode bipolar bitstream back to f64
    pub fn to_f64(&self) -> f64 {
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

    /// Stochastic Multiplication using XNOR logic
    /// P(A XNOR B) correctly computes A * B in bipolar logic.
    pub fn mul(&self, other: &Self) -> Self {
        assert_eq!(self.bit_len, other.bit_len);
        let mut result = Self::new(self.bit_len);
        for i in 0..self.blocks.len() {
            // XNOR is NOT XOR
            result.blocks[i] = !(self.blocks[i] ^ other.blocks[i]);
        }
        result
    }

    /// Scaled Addition using a MUX (multiplexer)
    /// Performs (A + B) / 2 using a random 0.5 probability select line
    pub fn add_scaled(&self, other: &Self) -> Self {
        assert_eq!(self.bit_len, other.bit_len);
        let mut result = Self::new(self.bit_len);
        let mut rng = rand::rng();

        for i in 0..self.blocks.len() {
            let sel = rng.random::<u64>(); // 50% probability mask
                                           // MUX logic: (A AND sel) OR (B AND NOT sel)
            result.blocks[i] = (self.blocks[i] & sel) | (other.blocks[i] & !sel);
        }
        result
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
