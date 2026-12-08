# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Open Local Thermal & Core Body Temperature Sensorics
"""Open BLE GATT heat-flux core body temperature and standard SIG in-ear parsers."""

from __future__ import annotations

from fluctara.devices.thermal.core_temp import (
    CORE_DATA_NOT_AVAILABLE,
    GREENTEG_CORE_CHAR_UUID,
    GREENTEG_CORE_SERVICE_UUID,
    HYPERTHERMIA_ALERT_C,
    HYPOTHERMIA_ALERT_C,
    MAX_CORE_TEMP_C,
    MAX_SKIN_TEMP_C,
    MIN_CORE_TEMP_C,
    MIN_SKIN_TEMP_C,
    THERMAL_DEVICE_PROFILES,
    CoreTempReading,
    ThermalDeviceProfile,
    parse_greenteg_core_gatt,
)
from fluctara.devices.thermal.cosinuss import (
    COSINUSS_DEVICE_PROFILE,
    COSINUSS_HEART_RATE_CHAR_UUID,
    COSINUSS_HRS_SERVICE_UUID,
    COSINUSS_HTS_SERVICE_UUID,
    COSINUSS_TEMPERATURE_CHAR_UUID,
    CosinussHeartRateReading,
    CosinussTemperatureReading,
    decode_ieee11073_float32,
    decode_ieee11073_sfloat16,
    parse_cosinuss_heart_rate_2a37,
    parse_cosinuss_perfusion_sfloat,
    parse_cosinuss_spo2_sfloat,
    parse_cosinuss_temperature_2a1c,
)

__all__ = [
    "CORE_DATA_NOT_AVAILABLE",
    "COSINUSS_DEVICE_PROFILE",
    "COSINUSS_HEART_RATE_CHAR_UUID",
    "COSINUSS_HRS_SERVICE_UUID",
    "COSINUSS_HTS_SERVICE_UUID",
    "COSINUSS_TEMPERATURE_CHAR_UUID",
    "GREENTEG_CORE_CHAR_UUID",
    "GREENTEG_CORE_SERVICE_UUID",
    "HYPERTHERMIA_ALERT_C",
    "HYPOTHERMIA_ALERT_C",
    "MAX_CORE_TEMP_C",
    "MAX_SKIN_TEMP_C",
    "MIN_CORE_TEMP_C",
    "MIN_SKIN_TEMP_C",
    "THERMAL_DEVICE_PROFILES",
    "CoreTempReading",
    "CosinussHeartRateReading",
    "CosinussTemperatureReading",
    "ThermalDeviceProfile",
    "decode_ieee11073_float32",
    "decode_ieee11073_sfloat16",
    "parse_cosinuss_heart_rate_2a37",
    "parse_cosinuss_perfusion_sfloat",
    "parse_cosinuss_spo2_sfloat",
    "parse_cosinuss_temperature_2a1c",
    "parse_greenteg_core_gatt",
]
