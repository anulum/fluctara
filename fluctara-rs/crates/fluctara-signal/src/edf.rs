// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! EDF+ (European Data Format) binary writer for neurophysiology recordings.

/// EDF signal channel definition.
#[derive(Clone, Debug)]
pub struct EDFSignal {
    pub label: String,
    pub transducer: String,
    pub dimension: String,
    pub physical_min: f64,
    pub physical_max: f64,
    pub digital_min: i16,
    pub digital_max: i16,
    pub prefilter: String,
    pub samples_per_record: usize,
}

impl EDFSignal {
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

/// Write an EDF+ file to a byte buffer.
/// `data_records`: each record is a Vec of channel data (one Vec<f64> per signal).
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
