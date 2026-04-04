// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Federated Learning for Global Protocol Evolution

use rand::prelude::*;
use rand_distr::StandardNormal;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProtocolWeights {
    pub protocol_id: String,
    pub parameters: HashMap<String, f64>,
    pub evs_score: f64,
}

pub struct FederatedAggregator {
    epsilon: f64, // Privacy budget
}

impl FederatedAggregator {
    pub fn new(epsilon: f64) -> Self {
        Self { epsilon }
    }

    /// Aggregate local protocol updates into a global consensus.
    /// Uses Federated Averaging with basic Differential Privacy.
    pub fn aggregate(&self, updates: Vec<ProtocolWeights>) -> Option<ProtocolWeights> {
        if updates.is_empty() {
            return None;
        }

        let protocol_id = updates[0].protocol_id.clone();
        let mut sum_params: HashMap<String, f64> = HashMap::new();
        let mut total_evs = 0.0;
        let count = updates.len() as f64;

        for update in &updates {
            total_evs += update.evs_score;
            for (key, &val) in &update.parameters {
                *sum_params.entry(key.clone()).or_insert(0.0) += val * update.evs_score;
            }
        }

        // Weighted average based on EVS performance
        let mut global_params = HashMap::new();
        let mut rng = rand::rng();

        for (key, val) in sum_params {
            let mut avg = val / total_evs;

            // Add Differential Privacy noise (Laplacian approximation via Normal)
            let noise: f64 = rng.sample(StandardNormal);
            avg += noise / (self.epsilon * count);

            global_params.insert(key, avg);
        }

        Some(ProtocolWeights {
            protocol_id,
            parameters: global_params,
            evs_score: total_evs / count,
        })
    }
}
