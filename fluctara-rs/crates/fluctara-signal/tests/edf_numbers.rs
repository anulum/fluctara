// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — EDF numeric field boundaries

//! Check the public EDF validator before and after trimming header padding.

use fluctara_signal::edf::is_edflib_number;

#[test]
fn edf_exponent_marker_at_end_of_field_requires_a_digit() {
    for marker in ['e', 'E'] {
        let incomplete = format!("1{marker}");
        let padded = format!("{incomplete:<8}");
        assert!(!is_edflib_number(&padded));
        assert!(!is_edflib_number(padded.trim_end()));
        assert!(is_edflib_number(&format!("{incomplete}0")));
        assert!(is_edflib_number(&format!("{incomplete}-2")));
    }
}
