use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CoherenceScore {
    pub r_global: f64,
    pub phi_mean: f64,
    pub entropy: f64,
}

impl CoherenceScore {
    pub fn new(r_global: f64, phi_mean: f64, entropy: f64) -> Self {
        Self { r_global, phi_mean, entropy }
    }
}
