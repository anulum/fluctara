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

    fn gain(&self) -> f64 {
        let phys_range = self.physical_max - self.physical_min;
        let dig_range = self.digital_max as f64 - self.digital_min as f64;
        if phys_range.abs() < 1e-15 {
            return 1.0;
        }
        dig_range / phys_range
    }

    fn offset(&self) -> f64 {
        let gain = self.gain();
        self.digital_max as f64 - gain * self.physical_max
    }
}

/// Format a string to fit exactly `width` bytes (padded with spaces, truncated if needed).
fn edf_str(s: &str, width: usize) -> Vec<u8> {
    let mut buf = s.as_bytes().to_vec();
    buf.truncate(width);
    buf.resize(width, b' ');
    buf
}

fn edf_num(val: f64, width: usize) -> Vec<u8> {
    let s = format!("{val:.6}");
    edf_str(&s, width)
}

fn edf_int(val: i64, width: usize) -> Vec<u8> {
    edf_str(&val.to_string(), width)
}

/// Serialise an EDF-style header and signed little-endian i16 sample bytes.
///
/// Layout is `data_records[record][channel][sample]`. Header duration is fixed
/// to one second and reserved text to EDF+C, but no annotations channel is added:
/// this alone does not certify EDF+ interoperability. Caller supplies ASCII
/// patient/recording IDs, `dd.mm.yy` date and `hh.mm.ss` time; formats are unchecked.
///
/// Header size is `256 + 256*signals.len()`. Each record's channels are zipped
/// with signals: extras are ignored and missing channels are omitted. Actual
/// sample lengths are written without checking samples_per_record, so callers
/// must enforce dimensions themselves. Numeric header fields are decimal with
/// six fractional digits, then byte-truncated/padded to field width.
///
/// Samples map linearly to digital endpoints, round, clip and cast to i16.
/// Near-zero physical range uses gain one. Nonfinite data and invalid ranges
/// are caller errors, not returned diagnostics. No file I/O occurs.
///
/// # Panics
///
/// Reversed digital bounds panic in the sample clamp. Extreme sizes may overflow
/// allocation/header arithmetic; no admission limits are imposed here.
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
    let ns = signals.len();
    let nr = data_records.len();
    let header_bytes = 256 + ns * 256;

    let mut buf: Vec<u8> = Vec::with_capacity(header_bytes + nr * 1024);

    // Main header (256 bytes)
    buf.extend_from_slice(&edf_str("0", 8)); // version
    buf.extend_from_slice(&edf_str(patient_id, 80));
    buf.extend_from_slice(&edf_str(recording_id, 80));
    buf.extend_from_slice(&edf_str(start_date, 8)); // dd.mm.yy
    buf.extend_from_slice(&edf_str(start_time, 8)); // hh.mm.ss
    buf.extend_from_slice(&edf_int(header_bytes as i64, 8));
    buf.extend_from_slice(&edf_str("EDF+C", 44)); // reserved (EDF+ continuous)
    buf.extend_from_slice(&edf_int(nr as i64, 8));
    buf.extend_from_slice(&edf_num(1.0, 8)); // duration of data record (1 second)
    buf.extend_from_slice(&edf_int(ns as i64, 4));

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
    for sig in signals {
        buf.extend_from_slice(&edf_num(sig.physical_min, 8));
    }
    for sig in signals {
        buf.extend_from_slice(&edf_num(sig.physical_max, 8));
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
        buf.extend_from_slice(&edf_str("", 32)); // reserved per signal
    }

    // Data records: each record has ns channels, each channel has samples_per_record i16 values
    for record in data_records {
        for (ch, sig) in record.iter().zip(signals.iter()) {
            let gain = sig.gain();
            let offset = sig.offset();
            for &sample in ch {
                let digital = (sample * gain + offset)
                    .round()
                    .clamp(sig.digital_min as f64, sig.digital_max as f64)
                    as i16;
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
        let gain = sig.gain();
        let offset = sig.offset();
        assert!(gain > 0.0);
        // physical_max should map to digital_max
        let digital = (sig.physical_max * gain + offset).round() as i16;
        assert_eq!(digital, sig.digital_max);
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
