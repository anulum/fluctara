use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FluctaraConfig {
    pub num_oscillators: usize,
    pub dt: f64,
    pub sample_rate: u32,
    pub channels: u8,
}

impl Default for FluctaraConfig {
    fn default() -> Self {
        Self {
            num_oscillators: 16,
            dt: 0.01,
            sample_rate: 44100,
            channels: 2,
        }
    }
}
