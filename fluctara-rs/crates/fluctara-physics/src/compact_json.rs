// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Minimal RFC 8259 JSON parser for CompiledKuramotoProgramV1

//! Compact, zero-`serde_json` RFC 8259 JSON parser for [`CompiledKuramotoProgramV1`].
//!
//! Delegates exact decimal-to-`f64` conversion to the crate-internal
//! `exact_float` module and generic tokenisation to `json_cursor`, keeping
//! this module strictly focused on the [`CompiledKuramotoProgramV1`] schema.

use crate::compiled_kuramoto::{
    CompiledDirectedEdge, CompiledKuramotoProgramV1, CompiledObjectiveKind,
    ObservationProjectionLink, OscillatorRole, PrcKind, StimulusChannelSpec, StimulusCouplingLink,
};
use crate::json_cursor::JsonCursor;

#[inline]
fn mark_seen(mask: &mut u32, bit: u32) -> Result<(), ()> {
    let flag = 1_u32 << bit;
    if (*mask & flag) != 0 {
        return Err(());
    }
    *mask |= flag;
    Ok(())
}

#[inline(never)]
fn parse_edge(cur: &mut JsonCursor<'_>) -> Result<CompiledDirectedEdge, ()> {
    let mut seen = 0_u32;
    let mut src = None;
    let mut dst = None;
    let mut coupling_rad_s = None;
    let mut delay_s = None;
    let mut phase_offset_rad = 0.0_f64;
    let mut plastic = false;
    let mut first = true;
    while let Some(k) = cur.next_object_key(&mut first)? {
        match k.as_str() {
            "src" => {
                mark_seen(&mut seen, 0)?;
                src = Some(cur.parse_usize()?);
            }
            "dst" => {
                mark_seen(&mut seen, 1)?;
                dst = Some(cur.parse_usize()?);
            }
            "coupling_rad_s" => {
                mark_seen(&mut seen, 2)?;
                coupling_rad_s = Some(cur.parse_f64()?);
            }
            "delay_s" => {
                mark_seen(&mut seen, 3)?;
                delay_s = Some(cur.parse_f64()?);
            }
            "phase_offset_rad" => {
                mark_seen(&mut seen, 4)?;
                phase_offset_rad = cur.parse_f64()?;
            }
            "plastic" => {
                mark_seen(&mut seen, 5)?;
                plastic = cur.parse_bool()?;
            }
            _ => cur.skip_value(1)?,
        }
    }
    Ok(CompiledDirectedEdge {
        src: src.ok_or(())?,
        dst: dst.ok_or(())?,
        coupling_rad_s: coupling_rad_s.ok_or(())?,
        delay_s: delay_s.ok_or(())?,
        phase_offset_rad,
        plastic,
    })
}

#[inline(never)]
fn parse_stimulus_channel(cur: &mut JsonCursor<'_>) -> Result<StimulusChannelSpec, ()> {
    let mut seen = 0_u32;
    let mut channel_id = None;
    let mut initial_phase_rad = None;
    let mut omega_rad_s = None;
    let mut drive = None;
    let mut first = true;
    while let Some(k) = cur.next_object_key(&mut first)? {
        match k.as_str() {
            "channel_id" => {
                mark_seen(&mut seen, 0)?;
                channel_id = Some(cur.parse_string()?);
            }
            "initial_phase_rad" => {
                mark_seen(&mut seen, 1)?;
                initial_phase_rad = Some(cur.parse_f64()?);
            }
            "omega_rad_s" => {
                mark_seen(&mut seen, 2)?;
                omega_rad_s = Some(cur.parse_f64()?);
            }
            "drive" => {
                mark_seen(&mut seen, 3)?;
                drive = Some(cur.parse_f64()?);
            }
            _ => cur.skip_value(1)?,
        }
    }
    Ok(StimulusChannelSpec {
        channel_id: channel_id.ok_or(())?,
        initial_phase_rad: initial_phase_rad.ok_or(())?,
        omega_rad_s: omega_rad_s.ok_or(())?,
        drive: drive.ok_or(())?,
    })
}

#[inline(never)]
fn parse_stimulus_link(cur: &mut JsonCursor<'_>) -> Result<StimulusCouplingLink, ()> {
    let mut seen = 0_u32;
    let mut osc_idx = None;
    let mut stim_idx = None;
    let mut gain_rad_s = None;
    let mut phase_offset_rad = 0.0_f64;
    let mut first = true;
    while let Some(k) = cur.next_object_key(&mut first)? {
        match k.as_str() {
            "osc_idx" => {
                mark_seen(&mut seen, 0)?;
                osc_idx = Some(cur.parse_usize()?);
            }
            "stim_idx" => {
                mark_seen(&mut seen, 1)?;
                stim_idx = Some(cur.parse_usize()?);
            }
            "gain_rad_s" => {
                mark_seen(&mut seen, 2)?;
                gain_rad_s = Some(cur.parse_f64()?);
            }
            "phase_offset_rad" => {
                mark_seen(&mut seen, 3)?;
                phase_offset_rad = cur.parse_f64()?;
            }
            _ => cur.skip_value(1)?,
        }
    }
    Ok(StimulusCouplingLink {
        osc_idx: osc_idx.ok_or(())?,
        stim_idx: stim_idx.ok_or(())?,
        gain_rad_s: gain_rad_s.ok_or(())?,
        phase_offset_rad,
    })
}

#[inline(never)]
fn parse_observation_link(cur: &mut JsonCursor<'_>) -> Result<ObservationProjectionLink, ()> {
    let mut seen = 0_u32;
    let mut osc_idx = None;
    let mut obs_idx = None;
    let mut weight_rad_s = None;
    let mut first = true;
    while let Some(k) = cur.next_object_key(&mut first)? {
        match k.as_str() {
            "osc_idx" => {
                mark_seen(&mut seen, 0)?;
                osc_idx = Some(cur.parse_usize()?);
            }
            "obs_idx" => {
                mark_seen(&mut seen, 1)?;
                obs_idx = Some(cur.parse_usize()?);
            }
            "weight_rad_s" => {
                mark_seen(&mut seen, 2)?;
                weight_rad_s = Some(cur.parse_f64()?);
            }
            _ => cur.skip_value(1)?,
        }
    }
    Ok(ObservationProjectionLink {
        osc_idx: osc_idx.ok_or(())?,
        obs_idx: obs_idx.ok_or(())?,
        weight_rad_s: weight_rad_s.ok_or(())?,
    })
}

/// Parse a UTF-8 JSON string into [`CompiledKuramotoProgramV1`] without `serde_json`.
///
/// # Errors
/// Returns `Err("compiled program payload is not valid schema v1 JSON")` on any syntax,
/// type, missing-field, duplicate-field, overflow, or trailing-token violation.
pub fn parse_compiled_kuramoto_program_json(
    program_json: &str,
) -> Result<CompiledKuramotoProgramV1, &'static str> {
    parse_program_inner(program_json)
        .map_err(|()| "compiled program payload is not valid schema v1 JSON")
}

#[inline(never)]
fn parse_program_inner(program_json: &str) -> Result<CompiledKuramotoProgramV1, ()> {
    let mut cur = JsonCursor::new(program_json);
    let mut seen = 0_u32;

    let mut schema = None;
    let mut model_name = None;
    let mut model_version = None;
    let mut program_sha256 = None;
    let mut calibrated = None;
    let mut passport_sha256 = None;
    let mut iaf_source_record_id = None;
    let mut breath_resonance_source_record_id = None;
    let mut illustrative = None;
    let mut frequency_recipe = None;
    let mut seed = None;
    let mut dt_s = None;
    let mut objective = None;
    let mut node_names = None;
    let mut node_roles = Vec::new();
    let mut omega_rad_s = None;
    let mut sigma = None;
    let mut prc_kinds = None;
    let mut initial_phases_rad = None;
    let mut edges = None;
    let mut stimulus_channels = Vec::new();
    let mut stimulus_links = Vec::new();
    let mut observation_channel_count = 0_usize;
    let mut observation_links = Vec::new();
    let mut target_indices = None;
    let mut cluster_indices = Vec::new();
    let mut metastability_window = None;
    let mut plasticity_enabled = false;
    let mut plasticity_eta = 0.0_f64;
    let mut plasticity_decay = 0.0_f64;
    let mut plasticity_beta_rad = 0.0_f64;

    let mut first = true;
    while let Some(k) = cur.next_object_key(&mut first)? {
        match k.as_str() {
            "schema" => {
                mark_seen(&mut seen, 0)?;
                schema = Some(cur.parse_string()?);
            }
            "model_name" => {
                mark_seen(&mut seen, 1)?;
                model_name = Some(cur.parse_string()?);
            }
            "model_version" => {
                mark_seen(&mut seen, 2)?;
                model_version = Some(cur.parse_string()?);
            }
            "program_sha256" => {
                mark_seen(&mut seen, 3)?;
                program_sha256 = Some(cur.parse_string()?);
            }
            "calibrated" => {
                mark_seen(&mut seen, 4)?;
                calibrated = Some(cur.parse_bool()?);
            }
            "passport_sha256" => {
                mark_seen(&mut seen, 5)?;
                passport_sha256 = cur.parse_opt_string()?;
            }
            "iaf_source_record_id" => {
                mark_seen(&mut seen, 6)?;
                iaf_source_record_id = cur.parse_opt_string()?;
            }
            "breath_resonance_source_record_id" => {
                mark_seen(&mut seen, 7)?;
                breath_resonance_source_record_id = cur.parse_opt_string()?;
            }
            "illustrative" => {
                mark_seen(&mut seen, 8)?;
                illustrative = Some(cur.parse_bool()?);
            }
            "frequency_recipe" => {
                mark_seen(&mut seen, 9)?;
                frequency_recipe = Some(cur.parse_string()?);
            }
            "seed" => {
                mark_seen(&mut seen, 10)?;
                seed = Some(cur.parse_u64()?);
            }
            "dt_s" => {
                mark_seen(&mut seen, 11)?;
                dt_s = Some(cur.parse_f64()?);
            }
            "objective" => {
                mark_seen(&mut seen, 12)?;
                objective = Some(match cur.parse_string()?.as_str() {
                    "phase_synchronisation" => CompiledObjectiveKind::PhaseSynchronisation,
                    "cluster_desynchronisation" => CompiledObjectiveKind::ClusterDesynchronisation,
                    _ => return Err(()),
                });
            }
            "node_names" => {
                mark_seen(&mut seen, 13)?;
                node_names = Some(cur.parse_string_vec()?);
            }
            "node_roles" => {
                mark_seen(&mut seen, 14)?;
                let mut f_arr = true;
                let mut out = Vec::new();
                while cur.next_array_item(&mut f_arr)? {
                    if cur.peek() == Some(b'n') {
                        cur.consume_literal(b"null")?;
                        out.push(None);
                    } else {
                        let s = cur.parse_string()?;
                        out.push(Some(OscillatorRole::from_label(&s).ok_or(())?));
                    }
                }
                node_roles = out;
            }
            "omega_rad_s" => {
                mark_seen(&mut seen, 15)?;
                omega_rad_s = Some(cur.parse_f64_vec()?);
            }
            "sigma" => {
                mark_seen(&mut seen, 16)?;
                sigma = Some(cur.parse_f64_vec()?);
            }
            "prc_kinds" => {
                mark_seen(&mut seen, 17)?;
                let mut f_arr = true;
                let mut out = Vec::new();
                while cur.next_array_item(&mut f_arr)? {
                    out.push(match cur.parse_string()?.as_str() {
                        "type_i" => PrcKind::TypeI,
                        "type_ii" => PrcKind::TypeIi,
                        _ => return Err(()),
                    });
                }
                prc_kinds = Some(out);
            }
            "initial_phases_rad" => {
                mark_seen(&mut seen, 18)?;
                initial_phases_rad = Some(cur.parse_f64_vec()?);
            }
            "edges" => {
                mark_seen(&mut seen, 19)?;
                let mut f_arr = true;
                let mut out = Vec::new();
                while cur.next_array_item(&mut f_arr)? {
                    out.push(parse_edge(&mut cur)?);
                }
                edges = Some(out);
            }
            "stimulus_channels" => {
                mark_seen(&mut seen, 20)?;
                let mut f_arr = true;
                let mut out = Vec::new();
                while cur.next_array_item(&mut f_arr)? {
                    out.push(parse_stimulus_channel(&mut cur)?);
                }
                stimulus_channels = out;
            }
            "stimulus_links" => {
                mark_seen(&mut seen, 21)?;
                let mut f_arr = true;
                let mut out = Vec::new();
                while cur.next_array_item(&mut f_arr)? {
                    out.push(parse_stimulus_link(&mut cur)?);
                }
                stimulus_links = out;
            }
            "observation_channel_count" => {
                mark_seen(&mut seen, 22)?;
                observation_channel_count = cur.parse_usize()?;
            }
            "observation_links" => {
                mark_seen(&mut seen, 23)?;
                let mut f_arr = true;
                let mut out = Vec::new();
                while cur.next_array_item(&mut f_arr)? {
                    out.push(parse_observation_link(&mut cur)?);
                }
                observation_links = out;
            }
            "target_indices" => {
                mark_seen(&mut seen, 24)?;
                target_indices = Some(cur.parse_usize_vec()?);
            }
            "cluster_indices" => {
                mark_seen(&mut seen, 25)?;
                cluster_indices = cur.parse_usize_vec()?;
            }
            "metastability_window" => {
                mark_seen(&mut seen, 26)?;
                metastability_window = Some(cur.parse_usize()?);
            }
            "plasticity_enabled" => {
                mark_seen(&mut seen, 27)?;
                plasticity_enabled = cur.parse_bool()?;
            }
            "plasticity_eta" => {
                mark_seen(&mut seen, 28)?;
                plasticity_eta = cur.parse_f64()?;
            }
            "plasticity_decay" => {
                mark_seen(&mut seen, 29)?;
                plasticity_decay = cur.parse_f64()?;
            }
            "plasticity_beta_rad" => {
                mark_seen(&mut seen, 30)?;
                plasticity_beta_rad = cur.parse_f64()?;
            }
            _ => cur.skip_value(1)?,
        }
    }

    cur.skip_ws();
    if !cur.is_eof() {
        return Err(());
    }

    Ok(CompiledKuramotoProgramV1 {
        schema: schema.ok_or(())?,
        model_name: model_name.ok_or(())?,
        model_version: model_version.ok_or(())?,
        program_sha256: program_sha256.ok_or(())?,
        calibrated: calibrated.ok_or(())?,
        passport_sha256,
        iaf_source_record_id,
        breath_resonance_source_record_id,
        illustrative: illustrative.ok_or(())?,
        frequency_recipe: frequency_recipe.ok_or(())?,
        seed: seed.ok_or(())?,
        dt_s: dt_s.ok_or(())?,
        objective: objective.ok_or(())?,
        node_names: node_names.ok_or(())?,
        node_roles,
        omega_rad_s: omega_rad_s.ok_or(())?,
        sigma: sigma.ok_or(())?,
        prc_kinds: prc_kinds.ok_or(())?,
        initial_phases_rad: initial_phases_rad.ok_or(())?,
        edges: edges.ok_or(())?,
        stimulus_channels,
        stimulus_links,
        observation_channel_count,
        observation_links,
        target_indices: target_indices.ok_or(())?,
        cluster_indices,
        metastability_window: metastability_window.ok_or(())?,
        plasticity_enabled,
        plasticity_eta,
        plasticity_decay,
        plasticity_beta_rad,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::compiled_kuramoto::{
        COMPILED_KURAMOTO_MODEL_NAME, COMPILED_KURAMOTO_MODEL_VERSION, COMPILED_KURAMOTO_SCHEMA_V1,
    };
    use crate::exact_float::parse_f64_exact;

    #[test]
    fn compact_parser_matches_serde_json_on_valid_and_invalid_programs() {
        let prog = CompiledKuramotoProgramV1 {
            schema: COMPILED_KURAMOTO_SCHEMA_V1.into(),
            model_name: COMPILED_KURAMOTO_MODEL_NAME.into(),
            model_version: COMPILED_KURAMOTO_MODEL_VERSION.into(),
            program_sha256: "a".repeat(64),
            calibrated: true,
            passport_sha256: Some("b".repeat(64)),
            iaf_source_record_id: Some("rec-iaf-1\n\"quoted\"\\/\u{00e9}\u{1f3b5}".into()),
            breath_resonance_source_record_id: Some("rec-hrv-1".into()),
            illustrative: false,
            frequency_recipe: "canonical".into(),
            seed: 12_345_678_901_234,
            dt_s: 0.001,
            objective: CompiledObjectiveKind::ClusterDesynchronisation,
            node_names: vec!["so".into(), "theta".into(), "gamma".into(), "resp".into()],
            node_roles: vec![
                Some(OscillatorRole::SlowOscillation),
                Some(OscillatorRole::Theta),
                Some(OscillatorRole::Gamma),
                Some(OscillatorRole::Respiratory),
            ],
            omega_rad_s: vec![
                5.340707511102648,
                37.69911184307752,
                251.32741228718345,
                0.6283185307179586,
            ],
            sigma: vec![0.05, 0.1, 0.0, 0.02],
            prc_kinds: vec![
                PrcKind::TypeI,
                PrcKind::TypeIi,
                PrcKind::TypeI,
                PrcKind::TypeIi,
            ],
            initial_phases_rad: vec![
                0.0,
                core::f64::consts::FRAC_PI_2,
                core::f64::consts::PI,
                3.0 * core::f64::consts::FRAC_PI_2,
            ],
            edges: vec![CompiledDirectedEdge {
                src: 0,
                dst: 1,
                coupling_rad_s: 2.5,
                delay_s: 0.012,
                phase_offset_rad: -0.25,
                plastic: true,
            }],
            stimulus_channels: vec![StimulusChannelSpec {
                channel_id: "carrier_0".into(),
                initial_phase_rad: 0.1,
                omega_rad_s: 251.32741228718345,
                drive: 0.85,
            }],
            stimulus_links: vec![StimulusCouplingLink {
                osc_idx: 2,
                stim_idx: 0,
                gain_rad_s: 1.25,
                phase_offset_rad: 0.5,
            }],
            observation_channel_count: 3,
            observation_links: vec![ObservationProjectionLink {
                osc_idx: 1,
                obs_idx: 1,
                weight_rad_s: 3.0,
            }],
            target_indices: vec![0, 1],
            cluster_indices: vec![2, 3],
            metastability_window: 32,
            plasticity_enabled: true,
            plasticity_eta: 0.25,
            plasticity_decay: 0.1,
            plasticity_beta_rad: -0.3,
        };
        let json = serde_json::to_string(&prog).expect("ser");
        let parsed = parse_compiled_kuramoto_program_json(&json).expect("compact");
        assert_eq!(parsed, prog);

        // Unknown nested fields ignored identically to serde_json
        let with_extra =
            json.replacen('{', "{\"extra_meta\":{\"a\":[1,true,false,null,\"x\"]},", 1);
        let parsed_extra = parse_compiled_kuramoto_program_json(&with_extra).expect("extra");
        assert_eq!(parsed_extra, prog);

        // Invalid payloads rejected identically to serde_json
        for bad in [
            "",
            "{}",
            &format!("{json} trailing"),
            &json.replace("\"seed\":", "\"seed\":1,\"seed\":"),
            &json.replace("true", "True"),
            "{\"schema\":\"\\uD800\"}",
            "{\"schema\":\"bad\x01ctrl\"}",
            &json.replace("0.001", "1e999"),
            &json.replace("0.001", "01"),
            &json.replace("0.001", "1."),
        ] {
            assert!(
                parse_compiled_kuramoto_program_json(bad).is_err(),
                "expected compact parser to reject {bad:?}"
            );
            assert!(
                serde_json::from_str::<CompiledKuramotoProgramV1>(bad).is_err(),
                "expected serde_json to reject {bad:?}"
            );
        }
    }

    #[test]
    fn differential_corpus_against_serde_json_covers_malformed_deep_nesting_and_number_edges() {
        let base_prog = CompiledKuramotoProgramV1 {
            schema: COMPILED_KURAMOTO_SCHEMA_V1.into(),
            model_name: COMPILED_KURAMOTO_MODEL_NAME.into(),
            model_version: COMPILED_KURAMOTO_MODEL_VERSION.into(),
            program_sha256: "0123456789abcdef".repeat(4),
            calibrated: false,
            passport_sha256: None,
            iaf_source_record_id: None,
            breath_resonance_source_record_id: None,
            illustrative: true,
            frequency_recipe: "canonical\t\r\n\u{0008}\u{000C}\\\"\\/".into(),
            seed: u64::MAX,
            dt_s: 0.001,
            objective: CompiledObjectiveKind::PhaseSynchronisation,
            node_names: vec!["n0".into(), "n1".into()],
            node_roles: vec![Some(OscillatorRole::SlowOscillation), None],
            omega_rad_s: vec![core::f64::consts::TAU, 2.0 * core::f64::consts::TAU],
            sigma: vec![0.0, 0.05],
            prc_kinds: vec![PrcKind::TypeI, PrcKind::TypeIi],
            initial_phases_rad: vec![-0.0, 1.0],
            edges: vec![CompiledDirectedEdge {
                src: 0,
                dst: 1,
                coupling_rad_s: 1.5,
                delay_s: 0.0,
                phase_offset_rad: 0.0,
                plastic: false,
            }],
            stimulus_channels: vec![],
            stimulus_links: vec![],
            observation_channel_count: 0,
            observation_links: vec![],
            target_indices: vec![0, 1],
            cluster_indices: vec![],
            metastability_window: 16,
            plasticity_enabled: false,
            plasticity_eta: 0.0,
            plasticity_decay: 0.0,
            plasticity_beta_rad: 0.0,
        };
        let base_json = serde_json::to_string(&base_prog).expect("ser");
        let compact_base = parse_compiled_kuramoto_program_json(&base_json).expect("compact base");
        let serde_base: CompiledKuramotoProgramV1 =
            serde_json::from_str(&base_json).expect("serde base");
        assert_eq!(compact_base, base_prog);
        assert_eq!(compact_base, serde_base);

        // 1. Optional/default fields omitted: compact and serde_json agree identically.
        let minimal_json = format!(
            "{{\n\
             \"schema\": \"{COMPILED_KURAMOTO_SCHEMA_V1}\",\n\
             \"model_name\": \"{COMPILED_KURAMOTO_MODEL_NAME}\",\n\
             \"model_version\": \"{COMPILED_KURAMOTO_MODEL_VERSION}\",\n\
             \"program_sha256\": \"{}\",\n\
             \"calibrated\": false,\n\
             \"illustrative\": true,\n\
             \"frequency_recipe\": \"minimal\",\n\
             \"seed\": 0,\n\
             \"dt_s\": 0.002,\n\
             \"objective\": \"phase_synchronisation\",\n\
             \"node_names\": [\"a\", \"b\"],\n\
             \"omega_rad_s\": [1.0, 2.0],\n\
             \"sigma\": [0.0, 0.0],\n\
             \"prc_kinds\": [\"type_i\", \"type_ii\"],\n\
             \"initial_phases_rad\": [0.0, 0.5],\n\
             \"edges\": [{{\"src\": 0, \"dst\": 1, \"coupling_rad_s\": 1.0, \"delay_s\": 0.0}}],\n\
             \"target_indices\": [0],\n\
             \"metastability_window\": 8\n\
             }}",
            "f".repeat(64)
        );
        let c_min = parse_compiled_kuramoto_program_json(&minimal_json).expect("compact minimal");
        let s_min: CompiledKuramotoProgramV1 =
            serde_json::from_str(&minimal_json).expect("serde minimal");
        assert_eq!(c_min, s_min);

        // 2. Deep-nesting corpus in ignored unknown fields:
        //    depths <= 64 accepted by both; depths > 64 refused cleanly without stack overflow.
        for depth in [1_usize, 8, 32, 60] {
            let nested = format!("{}{}{}", "[".repeat(depth), "0", "]".repeat(depth));
            let payload = base_json.replacen('{', &format!("{{\"extra\":{nested},"), 1);
            let c_res = parse_compiled_kuramoto_program_json(&payload);
            let s_res = serde_json::from_str::<CompiledKuramotoProgramV1>(&payload);
            assert_eq!(
                c_res.expect("compact depth ok"),
                s_res.expect("serde depth ok")
            );
        }
        for depth in [65_usize, 129, 512] {
            let nested_arr = format!("{}{}{}", "[".repeat(depth), "0", "]".repeat(depth));
            let nested_obj = format!("{}{}{}", "{\"k\":".repeat(depth), "null", "}".repeat(depth));
            for nested in [nested_arr, nested_obj] {
                let payload = base_json.replacen('{', &format!("{{\"extra\":{nested},"), 1);
                assert!(
                    parse_compiled_kuramoto_program_json(&payload).is_err(),
                    "compact parser must refuse nesting depth {depth}"
                );
            }
        }

        // 3. Number-edge corpus: extremes, subnormals, signed zero, exact midpoint ties,
        //    and >770-digit mantissa with sticky tail.
        let long_mantissa_even = format!("1.{}5", "0".repeat(780));
        let long_mantissa_sticky = format!("1.{}50001", "0".repeat(780));
        let long_integer = format!("1{}", "0".repeat(800));
        let number_edges: Vec<&str> = vec![
            "0",
            "-0",
            "0.0",
            "-0.0",
            "1e-325",
            "-1e-325",
            "1e-1000000",
            "-1e-1000000",
            "5e-324",
            "-5e-324",
            "4.9e-324",
            "2.5e-324",
            "2.4e-324",
            "2.2250738585072009e-308",
            "2.2250738585072011e-308",
            "2.2250738585072014e-308",
            "1.7976931348623157e308",
            "-1.7976931348623157e308",
            "1e-22",
            "1e+22",
            "1e-23",
            "1e+23",
            "9007199254740992",
            "9007199254740993",
            "0.5",
            "0.25",
            &long_mantissa_even,
            &long_mantissa_sticky,
        ];
        for num in number_edges {
            let expected: f64 = num.parse().expect("stdlib exact f64");
            let actual = parse_f64_exact(num).expect("compact exact f64");
            assert_eq!(
                actual.to_bits(),
                expected.to_bits(),
                "0-ULP mismatch on edge literal {num:?}"
            );
            let payload = base_json.replace("\"dt_s\":0.001", &format!("\"dt_s\":{num}"));
            let c_val = parse_compiled_kuramoto_program_json(&payload)
                .expect("compact accepts finite number edge")
                .dt_s;
            let s_val = serde_json::from_str::<CompiledKuramotoProgramV1>(&payload)
                .expect("serde accepts finite number edge")
                .dt_s;
            assert_eq!(c_val.to_bits(), expected.to_bits());
            assert_eq!(c_val.is_sign_negative(), s_val.is_sign_negative());
            if expected == 0.0 {
                assert_eq!(s_val, 0.0);
            } else {
                let ulp_diff = c_val.to_bits().abs_diff(s_val.to_bits());
                assert!(
                    ulp_diff <= 1,
                    "differential drift > 1 ULP for {num:?}: compact={c_val:?} serde={s_val:?}"
                );
            }
        }
        assert!(parse_f64_exact(&long_integer).is_err());

        // 4. Exhaustive malformed differential corpus: BOTH compact_json and serde_json MUST reject.
        let malformed_cases: Vec<String> = vec![
            String::new(),
            " ".into(),
            "{".into(),
            "}".into(),
            "[]".into(),
            "null".into(),
            "true".into(),
            "42".into(),
            base_json[..base_json.len() / 2].into(),
            format!("{},}}", &base_json[..base_json.len() - 1]),
            base_json.replace(
                "\"seed\":18446744073709551615",
                "\"seed\":18446744073709551616",
            ),
            base_json.replace("\"seed\":18446744073709551615", "\"seed\":-1"),
            base_json.replace("\"seed\":18446744073709551615", "\"seed\":1.0"),
            base_json.replace("\"seed\":18446744073709551615", "\"seed\":\"1\""),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":+0.001"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":.001"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":00.001"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":-01"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":1e"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":1e+"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":1e-"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":NaN"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":Infinity"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":-Infinity"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":1.7976931348623159e308"),
            base_json.replace("\"dt_s\":0.001", "\"dt_s\":1e999999"),
            base_json.replace(
                "\"objective\":\"phase_synchronisation\"",
                "\"objective\":\"unknown\"",
            ),
            base_json.replace("\"type_i\"", "\"type_iii\""),
            base_json.replace("\"slow_oscillation\"", "\"unknown_role\""),
            base_json.replace("\"calibrated\":false", "\"calibrated\":\"false\""),
            base_json.replace("\"calibrated\":false", "\"calibrated\":null"),
            base_json.replace("\"node_names\":[\"n0\",\"n1\"]", "\"node_names\":[\"n0\",]"),
            base_json.replace(
                "\"node_names\":[\"n0\",\"n1\"]",
                "\"node_names\":[\"n0\" \"n1\"]",
            ),
            base_json.replace("\"n0\"", "\"\\x41\""),
            base_json.replace("\"n0\"", "\"\\u123G\""),
            base_json.replace("\"n0\"", "\"\\uD800\""),
            base_json.replace("\"n0\"", "\"\\uDC00\""),
            base_json.replace("\"n0\"", "\"\\uD800\\u0041\""),
            base_json.replace("\"n0\"", "\"\\uDC00\\uD800\""),
            base_json.replace("\"n0\"", "\"raw\nnewline\""),
            base_json.replace("\"n0\"", "\"raw\x00nul\""),
            base_json.replace("\"src\":0", "\"src\":0,\"src\":0"),
            base_json.replace("\"edges\":[", "\"edges\":[{\"src\":0},"),
            base_json.replace("\"schema\":\"fluctara.compiled-kuramoto-program.v1\",", ""),
            base_json.replace("\"dt_s\":0.001,", ""),
            format!("{base_json} 0"),
            format!("{base_json},"),
        ];
        for bad in &malformed_cases {
            assert!(
                parse_compiled_kuramoto_program_json(bad).is_err(),
                "compact parser failed to reject malformed JSON: {bad:?}"
            );
            assert!(
                serde_json::from_str::<CompiledKuramotoProgramV1>(bad).is_err(),
                "serde_json failed to reject malformed JSON: {bad:?}"
            );
        }
    }
}
