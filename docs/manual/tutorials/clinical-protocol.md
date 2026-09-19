# Tutorial: Clinical Protocol Session

This tutorial demonstrates running a clinically referenced protocol with outcome tracking and FHIR-compatible data export.

## What You'll Learn

- Starting the 40 Hz gamma protocol (MIT Alzheimer's research)
- Recording clinical outcomes (PHQ-9, GAD-7, ISI)
- Reviewing compliance
- Exporting FHIR R4–compatible clinical records

## Step 1 — Choose a Protocol

List available protocols:

``` bash
curl http://localhost:8000/api/v1/protocols/info/gamma
```

Response includes protocol parameters and literature references:

``` json
{
  "protocol": "gamma",
  "name": "40Hz Gamma Stimulation",
  "target_hz": 40.0,
  "carrier_hz": 250.0,
  "modulation_depth": 0.8,
  "duration_minutes": 60,
  "ramp_seconds": 30,
  "reference": "Iaccarino et al., Nature 2016"
}
```

## Step 2 — Start the Protocol

``` bash
curl -X POST http://localhost:8000/api/v1/protocols/gamma/start \
  -H "Content-Type: application/json" \
  -d '{"duration_min": 60}'
```

The protocol generates audio with:

- 30-second raised-cosine fade-in
- 40 Hz binaural + isochronic stimulation for 59 minutes
- 30-second raised-cosine fade-out

## Step 3 — Record Clinical Outcomes

After the session, record a clinical assessment:

``` bash
curl -X POST http://localhost:8000/api/v1/clinical/record \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "u1",
    "instrument": "PHQ-9",
    "score": 12,
    "items": [2, 1, 2, 1, 2, 1, 1, 1, 1],
    "notes": "Post-session assessment"
  }'
```

Supported instruments:

| Instrument | Full name                      | Score range | Measures            |
|------------|--------------------------------|-------------|---------------------|
| PHQ-9      | Patient Health Questionnaire-9 | 0–27        | Depression severity |
| GAD-7      | Generalised Anxiety Disorder-7 | 0–21        | Anxiety severity    |
| ISI        | Insomnia Severity Index        | 0–28        | Sleep disturbance   |

## Step 4 — Track Compliance

Over a multi-session programme, monitor adherence:

``` bash
curl http://localhost:8000/api/v1/clinical/compliance?user_id=u1
```

Response tracks session count, average duration, missed sessions, and overall compliance percentage.

## Step 5 — FHIR R4 Export

Export clinical records in FHIR R4 format for integration with EHR systems:

``` bash
curl http://localhost:8000/api/v1/clinical/fhir/{session_id}
```

Returns a FHIR Bundle containing:

- `Observation` resources for each clinical outcome
- `Procedure` resource for the entrainment session
- `Device` resource for the audio delivery system

This enables interoperability with hospital information systems and research databases that accept FHIR.

## Step 6 — Regulatory Pathways

For clinical deployments, the certification API provides regulatory guidance:

``` bash
# FDA 510(k) checklist
curl http://localhost:8000/api/v1/clinicalcert/regulatory/510k/checklist

# CE marking requirements
curl http://localhost:8000/api/v1/clinicalcert/regulatory/ce/requirements

# Check insurance reimbursement codes
curl http://localhost:8000/api/v1/clinicalcert/insurance/codes/neurostimulation
```

## Other Clinical Protocols

The same workflow applies to all protocols:

``` bash
# Vagus nerve stimulation (30 min)
curl -X POST http://localhost:8000/api/v1/protocols/vagus/start

# HRV coherence training (20 min, requires HR sensor)
curl -X POST http://localhost:8000/api/v1/protocols/hrv/start

# Tinnitus management
curl -X POST http://localhost:8000/api/v1/protocols/tinnitus/start \
  -d '{"method": "notched_music", "tinnitus_hz": 6000}'
```

See [Clinical Protocols](../theory/clinical-protocols.md) for the full clinical reference.

## Next Steps

- [Tutorial: SCPN Exploration](scpn-exploration.md) — explore the SCPN physics layer
- [Clinical Outcomes, Certification & Validation](../api/clinical.md) — full clinical API reference
- [Clinical Protocols](../api/protocols.md) — protocol API reference
