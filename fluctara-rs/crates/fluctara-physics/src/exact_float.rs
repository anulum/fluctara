// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Exact decimal-to-IEEE-754 f64 parser (0-ULP)

//! Exact arbitrary-precision decimal-to-IEEE-754 `f64` conversion.
//!
//! Uses Clinger's exact `f64` fast path backed by an exact base-`2^32`
//! arbitrary-precision round-to-nearest-even converter so every parsed `f64`
//! is 0-ULP bit-identical to `str::parse::<f64>()` without pulling
//! `core::num::dec2flt`'s 13 KB static tables into the slim AudioWorklet
//! WebAssembly binary.

use core::cmp::Ordering;

/// Exact IEEE-754 `f64` powers of ten `10^0 ..= 10^22`.
const POW10_EXACT: [f64; 23] = [
    1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15, 1e16,
    1e17, 1e18, 1e19, 1e20, 1e21, 1e22,
];

/// Little-endian base-`2^32` unsigned big integer for exact decimal-to-IEEE-754 rounding.
struct BigUint {
    limbs: Vec<u32>,
}

impl BigUint {
    fn from_u64(v: u64) -> Self {
        if v == 0 {
            Self { limbs: Vec::new() }
        } else if v <= u64::from(u32::MAX) {
            Self {
                limbs: vec![v as u32],
            }
        } else {
            Self {
                limbs: vec![v as u32, (v >> 32) as u32],
            }
        }
    }

    fn trim(&mut self) {
        while self.limbs.last() == Some(&0) {
            self.limbs.pop();
        }
    }

    fn mul_small(&mut self, m: u32) {
        let mut carry = 0_u64;
        for limb in &mut self.limbs {
            let prod = u64::from(*limb) * u64::from(m) + carry;
            *limb = prod as u32;
            carry = prod >> 32;
        }
        if carry != 0 {
            self.limbs.push(carry as u32);
        }
    }

    fn add_small(&mut self, mut a: u64) {
        for limb in &mut self.limbs {
            if a == 0 {
                return;
            }
            let sum = u64::from(*limb) + a;
            *limb = sum as u32;
            a = sum >> 32;
        }
        while a != 0 {
            self.limbs.push(a as u32);
            a >>= 32;
        }
    }

    fn mul_pow5(&mut self, mut exp: u32) {
        while exp >= 13 {
            self.mul_small(1_220_703_125); // 5^13 < 2^32
            exp -= 13;
        }
        let mut factor = 1_u32;
        for _ in 0..exp {
            factor *= 5;
        }
        if factor > 1 {
            self.mul_small(factor);
        }
    }

    fn shl(&mut self, bits: u32) {
        if self.limbs.is_empty() || bits == 0 {
            return;
        }
        let word_shift = (bits / 32) as usize;
        let bit_shift = bits % 32;
        if bit_shift != 0 {
            let mut carry = 0_u32;
            for limb in &mut self.limbs {
                let next_carry = *limb >> (32 - bit_shift);
                *limb = (*limb << bit_shift) | carry;
                carry = next_carry;
            }
            if carry != 0 {
                self.limbs.push(carry);
            }
        }
        if word_shift != 0 {
            self.limbs
                .splice(0..0, core::iter::repeat_n(0_u32, word_shift));
        }
    }

    fn bit_len(&self) -> u32 {
        match self.limbs.last() {
            None => 0,
            Some(&top) => ((self.limbs.len() - 1) as u32) * 32 + (32 - top.leading_zeros()),
        }
    }

    fn cmp_mag(&self, other: &Self) -> Ordering {
        if self.limbs.len() != other.limbs.len() {
            return self.limbs.len().cmp(&other.limbs.len());
        }
        for (&a, &b) in self.limbs.iter().rev().zip(other.limbs.iter().rev()) {
            if a != b {
                return a.cmp(&b);
            }
        }
        Ordering::Equal
    }

    /// Return `self >= other`, subtracting `other` in place when true.
    fn sub_if_ge(&mut self, other: &Self) -> bool {
        if self.cmp_mag(other) == Ordering::Less {
            return false;
        }
        let mut borrow = 0_i64;
        for i in 0..self.limbs.len() {
            let rhs = other.limbs.get(i).copied().unwrap_or(0);
            let diff = i64::from(self.limbs[i]) - i64::from(rhs) - borrow;
            if diff < 0 {
                self.limbs[i] = (diff + (1_i64 << 32)) as u32;
                borrow = 1;
            } else {
                self.limbs[i] = diff as u32;
                borrow = 0;
            }
        }
        self.trim();
        true
    }
}

/// Exact round-to-nearest-even conversion of a validated RFC 8259 decimal string into `f64`.
#[inline(never)]
pub(crate) fn parse_f64_exact(s: &str) -> Result<f64, ()> {
    let bytes = s.as_bytes();
    let mut i = 0_usize;
    let neg = if bytes.first() == Some(&b'-') {
        i += 1;
        true
    } else {
        false
    };

    // Fast path: accumulate up to 19 significant digits and track exact decimal exponent.
    let mut sig = 0_u64;
    let mut sig_digits = 0_u32;
    let mut extra_digits = 0_i32;
    let mut truncated = false;
    let mut seen_dot = false;
    let mut frac_digits = 0_i32;

    while i < bytes.len() {
        let b = bytes[i];
        if b == b'.' {
            seen_dot = true;
            i += 1;
            continue;
        }
        if b == b'e' || b == b'E' {
            break;
        }
        let d = (b - b'0') as u64;
        if sig_digits == 0 && d == 0 {
            if seen_dot {
                frac_digits += 1;
            }
        } else if sig_digits < 19 {
            sig = sig * 10 + d;
            sig_digits += 1;
            if seen_dot {
                frac_digits += 1;
            }
        } else {
            if !seen_dot {
                extra_digits = extra_digits.saturating_add(1);
            }
            if d != 0 {
                truncated = true;
            }
        }
        i += 1;
    }

    let mut exp10: i32 = extra_digits.saturating_sub(frac_digits);
    if i < bytes.len() && (bytes[i] == b'e' || bytes[i] == b'E') {
        i += 1;
        let exp_neg = match bytes.get(i).copied() {
            Some(b'-') => {
                i += 1;
                true
            }
            Some(b'+') => {
                i += 1;
                false
            }
            _ => false,
        };
        let mut parsed_exp = 0_i32;
        while i < bytes.len() {
            let d = (bytes[i] - b'0') as i32;
            parsed_exp = parsed_exp
                .saturating_mul(10)
                .saturating_add(d)
                .min(1_000_000);
            i += 1;
        }
        if exp_neg {
            exp10 = exp10.saturating_sub(parsed_exp);
        } else {
            exp10 = exp10.saturating_add(parsed_exp);
        }
    }

    let apply_sign = |v: f64| if neg { -v } else { v };
    if sig == 0 {
        return Ok(apply_sign(0.0));
    }

    // Extreme exponent bounds (f64 finite range is ~5e-324 .. 1.7977e308).
    let approx_top_exp = exp10.saturating_add(sig_digits as i32 - 1);
    if approx_top_exp > 309 {
        return Err(()); // overflows to infinity -> invalid JSON float
    }
    if approx_top_exp < -326 {
        return Ok(apply_sign(0.0));
    }

    // Clinger's proven 0-ULP fast path: sig <= 2^53 and |exp10| <= 22.
    if !truncated && sig <= (1_u64 << 53) && (-22..=22).contains(&exp10) {
        let f = sig as f64;
        let val = if exp10 >= 0 {
            f * POW10_EXACT[exp10 as usize]
        } else {
            f / POW10_EXACT[(-exp10) as usize]
        };
        return if val.is_finite() {
            Ok(apply_sign(val))
        } else {
            Err(())
        };
    }

    // Exact arbitrary-precision fallback: represent decimal as rational num / den.
    let mut num = BigUint::from_u64(0);
    let mut d_seen_dot = false;
    let mut d_frac = 0_i32;
    let mut d_started = false;
    let mut d_exp = 0_i32;
    let mut j = usize::from(neg);
    let mut digits_kept = 0_usize;
    let mut sticky_tail = false;
    while j < bytes.len() {
        let b = bytes[j];
        if b == b'.' {
            d_seen_dot = true;
            j += 1;
            continue;
        }
        if b == b'e' || b == b'E' {
            j += 1;
            let eneg = match bytes.get(j).copied() {
                Some(b'-') => {
                    j += 1;
                    true
                }
                Some(b'+') => {
                    j += 1;
                    false
                }
                _ => false,
            };
            let mut pe = 0_i32;
            while j < bytes.len() {
                pe = pe
                    .saturating_mul(10)
                    .saturating_add((bytes[j] - b'0') as i32)
                    .min(1_000_000);
                j += 1;
            }
            d_exp = if eneg { -pe } else { pe };
            break;
        }
        let d = (b - b'0') as u64;
        if !d_started && d == 0 {
            if d_seen_dot {
                d_frac += 1;
            }
        } else if digits_kept < 770 {
            d_started = true;
            num.mul_small(10);
            num.add_small(d);
            digits_kept += 1;
            if d_seen_dot {
                d_frac += 1;
            }
        } else {
            if !d_seen_dot {
                d_exp = d_exp.saturating_add(1);
            }
            if d != 0 {
                sticky_tail = true;
            }
        }
        j += 1;
    }
    if sticky_tail {
        num.mul_small(10);
        num.add_small(1);
        d_frac += 1;
    }
    let total_exp10 = d_exp - d_frac;

    let mut den = BigUint::from_u64(1);
    if total_exp10 >= 0 {
        let e = total_exp10 as u32;
        num.mul_pow5(e);
        num.shl(e);
    } else {
        let e = (-total_exp10) as u32;
        den.mul_pow5(e);
        den.shl(e);
    }

    // Find binary exponent `bexp` such that `2^bexp <= num / den < 2^(bexp + 1)`.
    let mut bexp = (num.bit_len() as i32) - (den.bit_len() as i32);
    // Align `num` and `den` to extract the 53-bit significand (or fewer for subnormals).
    // First adjust `bexp` exactly:
    let shift_align = |a: &mut BigUint, b: &mut BigUint, shift: i32| {
        if shift > 0 {
            b.shl(shift as u32);
        } else if shift < 0 {
            a.shl((-shift) as u32);
        }
    };
    shift_align(&mut num, &mut den, bexp);
    if num.cmp_mag(&den) == Ordering::Less {
        num.shl(1);
        bexp -= 1;
    } else {
        let mut den2 = BigUint {
            limbs: den.limbs.clone(),
        };
        den2.shl(1);
        if num.cmp_mag(&den2) != Ordering::Less {
            den = den2;
            bexp += 1;
        }
    }

    // Now `1 <= num / den < 2`, and true value is `(num / den) * 2^bexp`.
    // Target IEEE-754 biased exponent and significand bit count.
    let (mut biased_exp, sig_bits): (i32, u32) = if bexp >= -1022 {
        (bexp + 1023, 53)
    } else {
        let sub_bits = 53 + (bexp + 1022);
        if sub_bits < 0 {
            return Ok(apply_sign(0.0));
        }
        (0, sub_bits as u32)
    };

    // Extract `sig_bits` quotient bits plus 1 guard bit via binary long division.
    let mut mantissa = 0_u64;
    for _ in 0..sig_bits {
        mantissa <<= 1;
        if num.sub_if_ge(&den) {
            mantissa |= 1;
        }
        num.shl(1);
    }
    let guard = num.sub_if_ge(&den);
    let sticky = !num.limbs.is_empty();
    if guard && (sticky || (mantissa & 1) == 1) {
        mantissa += 1;
        if biased_exp == 0 {
            if mantissa == (1_u64 << 52) {
                biased_exp = 1;
            }
        } else if mantissa == (1_u64 << 53) {
            mantissa >>= 1;
            biased_exp += 1;
        }
    }

    if biased_exp >= 2047 {
        return Err(()); // rounded to infinity
    }
    let bits =
        (u64::from(neg) << 63) | ((biased_exp as u64) << 52) | (mantissa & ((1_u64 << 52) - 1));
    Ok(f64::from_bits(bits))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_f64_exact_is_zero_ulp_identical_to_stdlib() {
        let mut samples: Vec<String> = vec![
            "0".into(),
            "-0".into(),
            "0.0".into(),
            "-0.0".into(),
            "1".into(),
            "-1".into(),
            "0.5".into(),
            "0.1".into(),
            "0.2".into(),
            "0.3".into(),
            "0.38999999999999996".into(),
            "0.39999999999999997".into(),
            "1.1099999999999999".into(),
            "52.778756580308524".into(),
            "3.141592653589793".into(),
            "6.283185307179586".into(),
            "9.42477796076938".into(),
            "1.7976931348623157e308".into(),
            "-1.7976931348623157e308".into(),
            "2.2250738585072014e-308".into(),
            "2.225073858507201e-308".into(),
            "5e-324".into(),
            "4.9e-324".into(),
            "2.4e-324".into(),
            "2.5e-324".into(),
            "1e-325".into(),
            "1e-400".into(),
            "1e22".into(),
            "1e23".into(),
            "9007199254740992".into(),
            "9007199254740993".into(),
            "9007199254740994".into(),
            "9007199254740995".into(),
            "123456789012345678901234567890.1234567890123456789".into(),
            "0.0000000000000000000000000012345678901234567".into(),
            "1.00000000000000011102230246251565404236316680908203125".into(),
            "1.00000000000000011102230246251565404236316680908203126".into(),
            "1.00000000000000033306690738754696212708950042724609375".into(),
        ];
        // Generate 5,000 deterministic scientific floats across all scales and digits
        let mut x: u64 = 0x1234_5678_9abc_def0;
        for _ in 0..5_000 {
            x = x
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            let f = f64::from_bits(x);
            if f.is_finite() {
                samples.push(format!("{f:?}"));
                samples.push(format!("{f:e}"));
            }
        }
        for s in &samples {
            let expected: f64 = s.parse().expect("stdlib parse");
            let actual = parse_f64_exact(s).expect("exact parse");
            assert_eq!(
                actual.to_bits(),
                expected.to_bits(),
                "0-ULP mismatch for {s:?}: got {actual:?} ({:#x}), expected {expected:?} ({:#x})",
                actual.to_bits(),
                expected.to_bits()
            );
        }
        // Overflow to infinity must fail cleanly (matching serde_json)
        assert!(parse_f64_exact("1.7976931348623159e308").is_err());
        assert!(parse_f64_exact("1e309").is_err());
        assert!(parse_f64_exact("-1e400").is_err());
    }
}
