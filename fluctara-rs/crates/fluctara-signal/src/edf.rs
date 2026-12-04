// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Edf

//! EDF-style byte serialization with caller-owned metadata, shape and interoperability checks.

/// Caller-supplied channel metadata for the EDF-style byte writer.
///
/// Ranges and declared record sizes are mutable and unvalidated. Strings are
/// truncated/padded by byte width, so callers should supply representable ASCII.
#[derive(Clone, Debug)]
pub struct EDFSignal {
    /// Channel label, written into 16 header bytes.
    pub label: String,
    /// Transducer description, written into 80 header bytes.
    pub transducer: String,
    /// Physical unit label (eight bytes), default uV; no unit conversion.
    pub dimension: String,
    /// Lower physical scaling endpoint in the declared units.
    pub physical_min: f64,
    /// Upper physical scaling endpoint in the declared units.
    pub physical_max: f64,
    /// Lower inclusive digital endpoint; must not exceed digital_max.
    pub digital_min: i16,
    /// Upper inclusive digital endpoint used for scaling and clipping.
    pub digital_max: i16,
    /// Reported prefilter description (80 bytes); no filtering is performed.
    pub prefilter: String,
    /// Declared samples per one-second record, written into eight bytes; not enforced.
    pub samples_per_record: usize,
}

impl EDFSignal {
    /// Create metadata with uV units and physical range −3200 to +3200.
    ///
    /// Digital range is the full i16 range; transducer/prefilter start empty.
    /// The declared sample count is stored without validation.
    pub fn new(label: &str, samples_per_record: usize) -> Self {
        Self {
            label: label.to_string(),
            transducer: String::new(),
            dimension: "uV".to_string(),
            physical_min: -3200.0,
            physical_max: 3200.0,
            digital_min: -32768,
            digital_max: 32767,
            prefilter: String::new(),
            samples_per_record,
        }
    }

    fn gain_for_range(
        physical_min: f64,
        physical_max: f64,
        digital_min: i16,
        digital_max: i16,
    ) -> f64 {
        let phys_range = physical_max - physical_min;
        let dig_range = digital_max as f64 - digital_min as f64;
        if !phys_range.is_finite()
            || phys_range == 0.0
            || !dig_range.is_finite()
            || dig_range == 0.0
        {
            return 1.0;
        }
        let g = dig_range / phys_range;
        if g.is_finite() { g } else { 1.0 }
    }

    /// Validate signal endpoints and format `physical_min` / `physical_max` into 8-byte EDF ASCII.
    ///
    /// Returns `(pmin_str, pmax_str, parsed_pmin, parsed_pmax)` where `parsed_pmin != parsed_pmax`.
    fn validate_and_format_bounds(&self) -> Result<(String, String, f64, f64), String> {
        if !self.physical_min.is_finite() || !self.physical_max.is_finite() {
            return Err(format!(
                "signal '{}' physical bounds must be finite (got {}, {})",
                self.label, self.physical_min, self.physical_max
            ));
        }
        if self.digital_min >= self.digital_max {
            return Err(format!(
                "signal '{}' digital_min ({}) must be < digital_max ({})",
                self.label, self.digital_min, self.digital_max
            ));
        }
        let pmin_str = format_edf_number(self.physical_min, 8)?;
        let pmax_str = format_edf_number(self.physical_max, 8)?;
        let hdr_pmin: f64 = pmin_str
            .parse()
            .map_err(|_| format!("failed to parse formatted physical_min '{pmin_str}'"))?;
        let hdr_pmax: f64 = pmax_str
            .parse()
            .map_err(|_| format!("failed to parse formatted physical_max '{pmax_str}'"))?;
        if !hdr_pmin.is_finite() || !hdr_pmax.is_finite() || hdr_pmin == hdr_pmax {
            return Err(format!(
                "signal '{}' formatted physical bounds collide in 8-byte EDF header ('{pmin_str}' == '{pmax_str}')",
                self.label
            ));
        }
        Ok((pmin_str, pmax_str, hdr_pmin, hdr_pmax))
    }
}

/// Format a string to fit exactly `width` printable 7-bit ASCII bytes
/// (non-ASCII/control characters become spaces, truncated by character, space-padded).
fn edf_str(s: &str, width: usize) -> Vec<u8> {
    let mut buf = Vec::with_capacity(width);
    for ch in s.chars() {
        if buf.len() >= width {
            break;
        }
        let byte = if ch.is_ascii() && (0x20..=0x7E).contains(&(ch as u32)) {
            ch as u8
        } else {
            b' '
        };
        buf.push(byte);
    }
    buf.resize(width, b' ');
    buf
}

/// Strip trailing fractional zeros and a trailing decimal point from a fixed-point string.
fn trim_decimal(mut s: String) -> String {
    if s.contains('.') {
        while s.ends_with('0') {
            s.pop();
        }
        if s.ends_with('.') {
            s.pop();
        }
    }
    if s == "-0" { "0".to_string() } else { s }
}

/// Strip trailing fractional zeros and a trailing decimal point from a scientific-notation string.
fn trim_scientific(s: String) -> String {
    let Some((mantissa, exp)) = s.split_once('e') else {
        return trim_decimal(s);
    };
    let clean_m = trim_decimal(mantissa.to_string());
    format!("{clean_m}e{exp}")
}

/// Format a finite floating-point scalar into at most `width` EDF ASCII bytes without
/// truncating leading digits or collapsing small physical units (such as Volt-scale EEG)
/// to zero.
///
/// Prefers exact or equally-accurate fixed-point notation (for example `-3200`, `1`,
/// `-0.00005`) for broad EDF reader compatibility, and falls back to compact scientific
/// notation (for example `-1e7`, `-5e-6`, `-5e-7`) whenever fixed-point would overflow
/// `width` or lose significant precision.
///
/// Returns an error if `val` is non-finite, `width == 0`, or no valid non-zero ASCII
/// representation fits within `width` bytes.
pub fn format_edf_number(val: f64, width: usize) -> Result<String, String> {
    if width == 0 {
        return Err("EDF numeric field width must be >= 1".to_string());
    }
    if !val.is_finite() {
        return Err(format!("EDF numeric field must be finite, got {val}"));
    }
    let val = if val == 0.0 { 0.0 } else { val };
    if val == 0.0 {
        return Ok("0".to_string());
    }

    let mut best_fixed: Option<(f64, String)> = None;
    let consider = |best: &mut Option<(f64, String)>, cand: String| {
        if cand.len() > width || cand.is_empty() {
            return;
        }
        let Ok(parsed) = cand.parse::<f64>() else {
            return;
        };
        if !parsed.is_finite() || parsed == 0.0 {
            return;
        }
        let rel_err = ((parsed - val) / val).abs();
        let replace = match best {
            None => true,
            Some((prev_err, prev_s)) => {
                rel_err + 1e-15 < *prev_err
                    || ((rel_err - *prev_err).abs() <= 1e-15 && cand.len() < prev_s.len())
            }
        };
        if replace {
            *best = Some((rel_err, cand));
        }
    };

    // Fixed-point integer and decimal candidates (0..=width fractional digits).
    for prec in 0..=width {
        let cand = trim_decimal(format!("{val:.prec$}"));
        consider(&mut best_fixed, cand);
    }

    // Compact scientific notation candidates (0..=width fractional digits in mantissa).
    let mut best_sci: Option<(f64, String)> = None;
    for prec in 0..=width {
        let cand = trim_scientific(format!("{val:.prec$e}"));
        consider(&mut best_sci, cand);
    }

    match (best_fixed, best_sci) {
        (Some((f_err, f_str)), Some((s_err, s_str))) => {
            if f_err <= s_err + 1e-12 {
                Ok(f_str)
            } else {
                Ok(s_str)
            }
        }
        (Some((_, f_str)), None) => Ok(f_str),
        (None, Some((_, s_str))) => Ok(s_str),
        (None, None) => Err(format!(
            "value {val:e} cannot be represented in {width} EDF ASCII bytes"
        )),
    }
}

fn format_edf_int(val: i64, width: usize) -> Result<Vec<u8>, String> {
    let s = val.to_string();
    if s.len() > width {
        return Err(format!(
            "EDF integer value {val} exceeds {width}-byte ASCII field"
        ));
    }
    Ok(edf_str(&s, width))
}

fn edf_num(val: f64, width: usize) -> Vec<u8> {
    match format_edf_number(val, width) {
        Ok(s) => edf_str(&s, width),
        Err(_) => edf_str("0", width),
    }
}

fn edf_int(val: i64, width: usize) -> Vec<u8> {
    edf_str(&val.to_string(), width)
}

#[inline]
fn encode_sample(sample: f64, hdr_pmin: f64, gain: f64, dmin: i16, dmax: i16) -> i16 {
    let (lo, hi) = if dmin <= dmax {
        (dmin as f64, dmax as f64)
    } else {
        (dmax as f64, dmin as f64)
    };
    if !sample.is_finite() {
        return lo as i16;
    }
    let scaled = dmin as f64 + (sample - hdr_pmin) * gain;
    if !scaled.is_finite() {
        return if scaled.is_sign_positive() {
            hi as i16
        } else {
            lo as i16
        };
    }
    scaled.round().clamp(lo, hi) as i16
}

/// Validated EDF header and signed little-endian `i16` sample serialiser.
///
/// Rejects empty signal lists, header width overflows (`signals.len() > 9999`,
/// `data_records.len() > 99_999_999`, or `header_bytes > 99_999_999`), non-finite
/// or colliding `physical_min` / `physical_max` bounds in the 8-byte ASCII header,
/// `digital_min >= digital_max`, record channel count mismatches, channel
/// `samples_per_record` mismatches, or non-finite samples.
///
/// Uses [`format_edf_number`] for dynamic 8-byte ASCII precision and calibrates
/// sample quantisation against the exact header-formatted physical endpoints so
/// EDF readers round-trip values within half an `i16` LSB.
pub fn try_write_edf(
    signals: &[EDFSignal],
    data_records: &[Vec<Vec<f64>>],
    patient_id: &str,
    recording_id: &str,
    start_date: &str,
    start_time: &str,
) -> Result<Vec<u8>, String> {
    if signals.is_empty() {
        return Err("EDF requires at least one signal".to_string());
    }
    let ns = signals.len();
    let nr = data_records.len();
    let header_bytes = 256usize
        .checked_add(
            ns.checked_mul(256)
                .ok_or_else(|| format!("signal count {ns} overflows header size"))?,
        )
        .ok_or_else(|| format!("signal count {ns} overflows header size"))?;

    let header_bytes_field = format_edf_int(
        i64::try_from(header_bytes).map_err(|_| "header_bytes exceeds i64".to_string())?,
        8,
    )?;
    let nr_field = format_edf_int(
        i64::try_from(nr).map_err(|_| "record count exceeds i64".to_string())?,
        8,
    )?;
    let duration_field = edf_str(&format_edf_number(1.0, 8)?, 8);
    let ns_field = format_edf_int(
        i64::try_from(ns).map_err(|_| "signal count exceeds i64".to_string())?,
        4,
    )?;

    let mut formatted_bounds = Vec::with_capacity(ns);
    let mut spr_fields = Vec::with_capacity(ns);
    let mut dmin_fields = Vec::with_capacity(ns);
    let mut dmax_fields = Vec::with_capacity(ns);
    let mut samples_per_record_total: usize = 0;

    for sig in signals {
        formatted_bounds.push(sig.validate_and_format_bounds()?);
        dmin_fields.push(format_edf_int(sig.digital_min as i64, 8)?);
        dmax_fields.push(format_edf_int(sig.digital_max as i64, 8)?);
        spr_fields.push(format_edf_int(
            i64::try_from(sig.samples_per_record)
                .map_err(|_| "samples_per_record exceeds i64".to_string())?,
            8,
        )?);
        samples_per_record_total = samples_per_record_total
            .checked_add(sig.samples_per_record)
            .ok_or_else(|| "total samples_per_record overflows usize".to_string())?;
    }

    for (r_idx, record) in data_records.iter().enumerate() {
        if record.len() != ns {
            return Err(format!(
                "record {r_idx} has {} channels, expected {ns}",
                record.len()
            ));
        }
        for (c_idx, (ch, sig)) in record.iter().zip(signals.iter()).enumerate() {
            if ch.len() != sig.samples_per_record {
                return Err(format!(
                    "record {r_idx} channel {c_idx} ('{}') has {} samples, expected {}",
                    sig.label,
                    ch.len(),
                    sig.samples_per_record
                ));
            }
            if ch.iter().any(|v| !v.is_finite()) {
                return Err(format!(
                    "record {r_idx} channel {c_idx} ('{}') contains non-finite samples",
                    sig.label
                ));
            }
        }
    }

    let data_bytes = nr
        .checked_mul(samples_per_record_total)
        .and_then(|s| s.checked_mul(2))
        .ok_or_else(|| "EDF payload size overflows usize".to_string())?;
    let total_bytes = header_bytes
        .checked_add(data_bytes)
        .ok_or_else(|| "EDF total size overflows usize".to_string())?;
    let mut buf: Vec<u8> = Vec::with_capacity(total_bytes);

    // Main header (256 bytes)
    buf.extend_from_slice(&edf_str("0", 8));
    buf.extend_from_slice(&edf_str(patient_id, 80));
    buf.extend_from_slice(&edf_str(recording_id, 80));
    buf.extend_from_slice(&edf_str(start_date, 8));
    buf.extend_from_slice(&edf_str(start_time, 8));
    buf.extend_from_slice(&header_bytes_field);
    buf.extend_from_slice(&edf_str("EDF+C", 44));
    buf.extend_from_slice(&nr_field);
    buf.extend_from_slice(&duration_field);
    buf.extend_from_slice(&ns_field);

    // Signal headers (ns * 256 bytes, interleaved fields)
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.label, 16));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.transducer, 80));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.dimension, 8));
    }
    for (pmin_str, _, _, _) in &formatted_bounds {
        buf.extend_from_slice(&edf_str(pmin_str, 8));
    }
    for (_, pmax_str, _, _) in &formatted_bounds {
        buf.extend_from_slice(&edf_str(pmax_str, 8));
    }
    for field in &dmin_fields {
        buf.extend_from_slice(field);
    }
    for field in &dmax_fields {
        buf.extend_from_slice(field);
    }
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.prefilter, 80));
    }
    for field in &spr_fields {
        buf.extend_from_slice(field);
    }
    for _ in signals {
        buf.extend_from_slice(&edf_str("", 32));
    }

    // Data records calibrated against exact header-formatted (hdr_pmin, hdr_pmax).
    for record in data_records {
        for ((ch, sig), &(_, _, hdr_pmin, hdr_pmax)) in record
            .iter()
            .zip(signals.iter())
            .zip(formatted_bounds.iter())
        {
            let gain =
                EDFSignal::gain_for_range(hdr_pmin, hdr_pmax, sig.digital_min, sig.digital_max);
            for &sample in ch {
                let digital =
                    encode_sample(sample, hdr_pmin, gain, sig.digital_min, sig.digital_max);
                buf.extend_from_slice(&digital.to_le_bytes());
            }
        }
    }

    Ok(buf)
}

/// Serialise an EDF-style header and signed little-endian i16 sample bytes.
///
/// Layout is `data_records[record][channel][sample]`. Uses dynamic 8-byte ASCII
/// precision formatting ([`format_edf_number`]) so large ranges (such as `±1e7`)
/// and Volt-scale EEG ranges (such as `±5e-6 V`) preserve calibration scale without
/// truncation or zero-collapse, and orders digital bounds safely so reversed endpoints
/// never panic. Prefer [`try_write_edf`] when fail-closed error diagnostics are needed.
///
/// ```
/// use fluctara_signal::edf::{EDFSignal, write_edf};
/// let channel = EDFSignal::new("EEG Fp1", 4);
/// let records = vec![vec![vec![-3200.0, 0.0, 3200.0, 4000.0]]];
/// let bytes = write_edf(&[channel], &records, "P", "R", "01.01.26", "12.00.00");
/// assert_eq!(bytes.len(), 512 + 8);
/// assert_eq!(i16::from_le_bytes([bytes[512], bytes[513]]), i16::MIN);
/// assert_eq!(i16::from_le_bytes([bytes[518], bytes[519]]), i16::MAX);
/// ```
pub fn write_edf(
    signals: &[EDFSignal],
    data_records: &[Vec<Vec<f64>>],
    patient_id: &str,
    recording_id: &str,
    start_date: &str,
    start_time: &str,
) -> Vec<u8> {
    if let Ok(bytes) = try_write_edf(
        signals,
        data_records,
        patient_id,
        recording_id,
        start_date,
        start_time,
    ) {
        return bytes;
    }

    let ns = signals.len();
    let nr = data_records.len();
    let header_bytes = 256 + ns * 256;

    let mut buf: Vec<u8> = Vec::with_capacity(header_bytes + nr * 1024);

    // Main header (256 bytes)
    buf.extend_from_slice(&edf_str("0", 8));
    buf.extend_from_slice(&edf_str(patient_id, 80));
    buf.extend_from_slice(&edf_str(recording_id, 80));
    buf.extend_from_slice(&edf_str(start_date, 8));
    buf.extend_from_slice(&edf_str(start_time, 8));
    buf.extend_from_slice(&edf_int(header_bytes as i64, 8));
    buf.extend_from_slice(&edf_str("EDF+C", 44));
    buf.extend_from_slice(&edf_int(nr as i64, 8));
    buf.extend_from_slice(&edf_num(1.0, 8));
    buf.extend_from_slice(&edf_int(ns as i64, 4));

    let hdr_ranges: Vec<(Vec<u8>, Vec<u8>, f64, f64)> = signals
        .iter()
        .map(|sig| {
            let pmin_bytes = edf_num(sig.physical_min, 8);
            let pmax_bytes = edf_num(sig.physical_max, 8);
            let hdr_pmin = std::str::from_utf8(&pmin_bytes)
                .ok()
                .and_then(|s| s.trim().parse::<f64>().ok())
                .filter(|v| v.is_finite())
                .unwrap_or(sig.physical_min);
            let hdr_pmax = std::str::from_utf8(&pmax_bytes)
                .ok()
                .and_then(|s| s.trim().parse::<f64>().ok())
                .filter(|v| v.is_finite())
                .unwrap_or(sig.physical_max);
            (pmin_bytes, pmax_bytes, hdr_pmin, hdr_pmax)
        })
        .collect();

    // Signal headers (ns * 256 bytes, interleaved fields)
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.label, 16));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.transducer, 80));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.dimension, 8));
    }
    for (pmin_bytes, _, _, _) in &hdr_ranges {
        buf.extend_from_slice(pmin_bytes);
    }
    for (_, pmax_bytes, _, _) in &hdr_ranges {
        buf.extend_from_slice(pmax_bytes);
    }
    for sig in signals {
        buf.extend_from_slice(&edf_int(sig.digital_min as i64, 8));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_int(sig.digital_max as i64, 8));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_str(&sig.prefilter, 80));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_int(sig.samples_per_record as i64, 8));
    }
    for _ in signals {
        buf.extend_from_slice(&edf_str("", 32));
    }

    for record in data_records {
        for ((ch, sig), &(_, _, hdr_pmin, hdr_pmax)) in
            record.iter().zip(signals.iter()).zip(hdr_ranges.iter())
        {
            let gain =
                EDFSignal::gain_for_range(hdr_pmin, hdr_pmax, sig.digital_min, sig.digital_max);
            for &sample in ch {
                let digital =
                    encode_sample(sample, hdr_pmin, gain, sig.digital_min, sig.digital_max);
                buf.extend_from_slice(&digital.to_le_bytes());
            }
        }
    }

    buf
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_edf_str_padding() {
        let s = edf_str("EEG", 16);
        assert_eq!(s.len(), 16);
        assert_eq!(&s[0..3], b"EEG");
        assert!(s[3..].iter().all(|&b| b == b' '));
    }

    #[test]
    fn test_edf_str_truncation() {
        let s = edf_str("A very long label that exceeds", 16);
        assert_eq!(s.len(), 16);
    }

    #[test]
    fn test_signal_gain_offset() {
        let sig = EDFSignal::new("test", 256);
        let gain = EDFSignal::gain_for_range(
            sig.physical_min,
            sig.physical_max,
            sig.digital_min,
            sig.digital_max,
        );
        assert!(gain > 0.0);
        assert_eq!(
            encode_sample(
                sig.physical_min,
                sig.physical_min,
                gain,
                sig.digital_min,
                sig.digital_max
            ),
            sig.digital_min
        );
        assert_eq!(
            encode_sample(
                sig.physical_max,
                sig.physical_min,
                gain,
                sig.digital_min,
                sig.digital_max
            ),
            sig.digital_max
        );
    }

    /// Minimal spec-compliant EDF decoder used to verify header & sample round-trip calibration.
    fn decode_edf_single_record_channel(edf: &[u8], ch_idx: usize) -> (f64, f64, Vec<f64>) {
        let ns: usize = std::str::from_utf8(&edf[252..256])
            .unwrap()
            .trim()
            .parse()
            .unwrap();
        let hdr_bytes: usize = std::str::from_utf8(&edf[184..192])
            .unwrap()
            .trim()
            .parse()
            .unwrap();
        assert_eq!(hdr_bytes, 256 + ns * 256);
        let field = |offset: usize, width: usize, idx: usize| -> &str {
            let start = 256 + offset * ns + idx * width;
            std::str::from_utf8(&edf[start..start + width])
                .unwrap()
                .trim()
        };
        let pmin: f64 = field(104, 8, ch_idx).parse().unwrap();
        let pmax: f64 = field(112, 8, ch_idx).parse().unwrap();
        let dmin: i16 = field(120, 8, ch_idx).parse().unwrap();
        let dmax: i16 = field(128, 8, ch_idx).parse().unwrap();
        let mut sample_offset = 0usize;
        for i in 0..ch_idx {
            let spr_i: usize = field(216, 8, i).parse().unwrap();
            sample_offset += spr_i;
        }
        let spr: usize = field(216, 8, ch_idx).parse().unwrap();
        let scale = (pmax - pmin) / (dmax as f64 - dmin as f64);
        let mut out = Vec::with_capacity(spr);
        for s in 0..spr {
            let b0 = hdr_bytes + (sample_offset + s) * 2;
            let dig = i16::from_le_bytes([edf[b0], edf[b0 + 1]]);
            out.push(pmin + (dig as f64 - dmin as f64) * scale);
        }
        (pmin, pmax, out)
    }

    #[test]
    fn test_format_edf_number_dynamic_precision() {
        assert_eq!(format_edf_number(0.0, 8).unwrap(), "0");
        assert_eq!(format_edf_number(-0.0, 8).unwrap(), "0");
        assert_eq!(format_edf_number(1.0, 8).unwrap(), "1");
        assert_eq!(format_edf_number(-3200.0, 8).unwrap(), "-3200");
        assert_eq!(format_edf_number(-10_000_000.0, 8).unwrap(), "-1e7");
        assert_eq!(format_edf_number(10_000_000.0, 8).unwrap(), "10000000");
        assert_eq!(format_edf_number(100_000_000.0, 8).unwrap(), "1e8");
        assert_eq!(format_edf_number(-5e-6, 8).unwrap(), "-5e-6");
        assert_eq!(format_edf_number(5e-6, 8).unwrap(), "0.000005");
        assert_eq!(format_edf_number(-5e-7, 8).unwrap(), "-5e-7");
        assert_eq!(format_edf_number(5e-7, 8).unwrap(), "5e-7");
        assert_eq!(format_edf_number(-0.00005, 8).unwrap(), "-0.00005");

        let s_9dig = format_edf_number(-12_345_678.0, 8).unwrap();
        assert!(s_9dig.len() <= 8, "'{s_9dig}' exceeds 8 bytes");
        let parsed: f64 = s_9dig.parse().unwrap();
        assert!(((parsed - (-12_345_678.0)) / 12_345_678.0).abs() < 1e-3);

        assert!(format_edf_number(f64::NAN, 8).is_err());
        assert!(format_edf_number(f64::INFINITY, 8).is_err());
        assert!(format_edf_number(1.0, 0).is_err());
        assert!(format_edf_number(-1e100, 3).is_err());
    }

    #[test]
    fn test_try_write_edf_roundtrip_large_and_volt_eeg_scales() {
        let mut sig_large = EDFSignal::new("LARGE", 4);
        sig_large.physical_min = -10_000_000.0;
        sig_large.physical_max = 10_000_000.0;

        let mut sig_volt_5uv = EDFSignal::new("EEG_5UV", 4);
        sig_volt_5uv.dimension = "V".to_string();
        sig_volt_5uv.physical_min = -5e-6;
        sig_volt_5uv.physical_max = 5e-6;

        let mut sig_volt_500nv = EDFSignal::new("EEG_500NV", 4);
        sig_volt_500nv.dimension = "V".to_string();
        sig_volt_500nv.physical_min = -5e-7;
        sig_volt_500nv.physical_max = 5e-7;

        let large_in = vec![-10_000_000.0, -5_000_000.0, 5_000_000.0, 10_000_000.0];
        let v5_in = vec![-5e-6, -2.5e-6, 2.5e-6, 5e-6];
        let v500_in = vec![-5e-7, -2.5e-7, 2.5e-7, 5e-7];

        let edf = try_write_edf(
            &[sig_large, sig_volt_5uv, sig_volt_500nv],
            &[vec![large_in.clone(), v5_in.clone(), v500_in.clone()]],
            "P",
            "R",
            "01.01.26",
            "12.00.00",
        )
        .expect("valid heterogeneous EDF");

        for (ch_idx, &(expected_lim, expected_samples)) in [
            (10_000_000.0_f64, &large_in),
            (5e-6_f64, &v5_in),
            (5e-7_f64, &v500_in),
        ]
        .iter()
        .enumerate()
        {
            let (pmin, pmax, decoded) = decode_edf_single_record_channel(&edf, ch_idx);
            assert!(
                ((pmin - (-expected_lim)) / expected_lim).abs() < 1e-12,
                "ch {ch_idx}: pmin={pmin:e} != -{expected_lim:e}"
            );
            assert!(
                ((pmax - expected_lim) / expected_lim).abs() < 1e-12,
                "ch {ch_idx}: pmax={pmax:e} != {expected_lim:e}"
            );
            let lsb = (pmax - pmin) / 65535.0;
            for (got, want) in decoded.iter().zip(expected_samples.iter()) {
                assert!(
                    (got - want).abs() <= 0.51 * lsb,
                    "ch {ch_idx}: decoded {got:e} vs expected {want:e} (lsb={lsb:e})"
                );
            }
        }
    }

    #[test]
    fn test_try_write_edf_rejects_invalid_inputs_and_write_edf_never_panics() {
        let base = EDFSignal::new("EEG", 2);
        assert!(try_write_edf(&[], &[], "P", "R", "01.01.26", "12.00.00").is_err());

        let mut eq_phys = base.clone();
        eq_phys.physical_min = 10.0;
        eq_phys.physical_max = 10.0;
        assert!(
            try_write_edf(
                &[eq_phys],
                &[vec![vec![10.0, 10.0]]],
                "P",
                "R",
                "01.01.26",
                "12.00.00"
            )
            .is_err()
        );

        let mut colliding_phys = base.clone();
        colliding_phys.physical_min = 10_000_000.0;
        colliding_phys.physical_max = 10_000_000.000_1;
        assert!(
            try_write_edf(
                &[colliding_phys],
                &[vec![vec![10_000_000.0, 10_000_000.0]]],
                "P",
                "R",
                "01.01.26",
                "12.00.00"
            )
            .is_err()
        );

        let mut rev_dig = base.clone();
        rev_dig.digital_min = 100;
        rev_dig.digital_max = -100;
        assert!(
            try_write_edf(
                &[rev_dig.clone()],
                &[vec![vec![0.0, 1.0]]],
                "P",
                "R",
                "01.01.26",
                "12.00.00"
            )
            .is_err()
        );
        // Infallible write_edf must not panic on reversed digital bounds.
        let fallback_bytes = write_edf(
            &[rev_dig],
            &[vec![vec![0.0, 1.0]]],
            "P",
            "R",
            "01.01.26",
            "12.00.00",
        );
        assert_eq!(fallback_bytes.len(), 512 + 4);

        // Non-finite sample, wrong channel count, wrong sample count rejected.
        assert!(
            try_write_edf(
                std::slice::from_ref(&base),
                &[vec![vec![0.0, f64::NAN]]],
                "P",
                "R",
                "01.01.26",
                "12.00.00"
            )
            .is_err()
        );
        assert!(
            try_write_edf(
                std::slice::from_ref(&base),
                &[vec![vec![0.0, 1.0], vec![0.0, 1.0]]],
                "P",
                "R",
                "01.01.26",
                "12.00.00"
            )
            .is_err()
        );
        assert!(
            try_write_edf(
                &[base],
                &[vec![vec![0.0]]],
                "P",
                "R",
                "01.01.26",
                "12.00.00"
            )
            .is_err()
        );
    }

    #[test]
    fn test_write_edf_header_size() {
        let signals = vec![EDFSignal::new("EEG Fp1", 256)];
        let data = vec![vec![vec![0.0; 256]]]; // 1 record, 1 channel, 256 samples
        let buf = write_edf(
            &signals,
            &data,
            "Patient",
            "Recording",
            "01.01.26",
            "12.00.00",
        );
        // Header: 256 + 1*256 = 512 bytes
        // Data: 1 record * 1 channel * 256 samples * 2 bytes = 512 bytes
        assert_eq!(buf.len(), 512 + 512);
    }

    #[test]
    fn test_write_edf_multi_channel() {
        let signals = vec![
            EDFSignal::new("EEG Fp1", 256),
            EDFSignal::new("EEG Fp2", 256),
        ];
        let data = vec![vec![vec![0.0; 256], vec![0.0; 256]]];
        let buf = write_edf(&signals, &data, "P", "R", "01.01.26", "12.00.00");
        // Header: 256 + 2*256 = 768 bytes
        // Data: 1 record * 2 channels * 256 * 2 = 1024 bytes
        assert_eq!(buf.len(), 768 + 1024);
    }
}
