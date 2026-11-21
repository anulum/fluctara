Space Weather & HRV Correlation
================================

This page covers the measured space-weather routes (estimated planetary Kp and
solar wind from NOAA SWPC), the alert conditions derived from them, and the
correlation of HRV readings you supply with Kp.

.. admonition:: What these values are not

   No effect of space weather on entrainment, heart-rate variability or
   wellbeing is established. The server makes no recommendation, chooses no
   protocol and computes no correlation with an account's data from space
   weather. The Schumann resonance and cosmic-ray flux are not measured by any
   feed the server reads.

Source
------

**Modules:** ``src/fluctara/spaceweather/observation.py``, ``provider.py``,
``noaa_feed.py``

``SpaceWeatherProvider`` reads two NOAA SWPC real-time products when the
deployment sets ``FLUCTARA_SPACEWEATHER_LIVE`` (1, true, yes or on):

.. list-table::
   :header-rows: 1
   :widths: 35 35 30

   * - Product
     - Used field
     - Notes
   * - ``json/planetary_k_index_1m.json``
     - ``estimated_kp`` of the newest row
     - Rows ascend by ``time_tag``
   * - ``json/rtsw/rtsw_wind_1m.json``
     - ``proton_speed``, ``proton_density``, ``proton_temperature``,
       ``source``
     - Only rows with ``active: true`` are read; the product interleaves
       several spacecraft

A reading is rejected when a value is non-finite or non-physical, and the pair
is rejected when either newest usable row is older than two hours. A
measurement is cached for 300 s; a failure for 60 s.

Without the flag, or when NOAA returns nothing usable, the observation carries
no values and names the reason. Until 2026-09-15 the server answered with
randomly generated Kp and solar wind labelled ``simulated``, derived a
"Schumann resonance" and "cosmic-ray flux" from Kp by formula, and read the
newest solar-wind row from whichever spacecraft produced it, including inactive
ones.

``GET /api/v1/spaceweather/current``
------------------------------------

.. code-block:: json

   {
     "data_source": "noaa_swpc",
     "kp": {"value": 1.33, "timestamp": 1789478280.0, "storm_level": null,
            "product": "planetary_k_index_1m estimated_kp"},
     "solar_wind": {"speed_km_s": 456.0, "density_cm3": 1.32,
                    "temperature_k": 150000.0, "timestamp": 1789478220.0,
                    "spacecraft": "SOLAR1"},
     "geomagnetic_activity": "quiet",
     "unavailable_reason": null,
     "not_measured": {"schumann_resonance": "...", "cosmic_ray_flux": "..."},
     "basis": "..."
   }

When nothing is measured, ``data_source`` is ``unavailable``, ``kp``,
``solar_wind`` and ``geomagnetic_activity`` are ``null``, and
``unavailable_reason`` says whether the feed is disabled or failed.

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Field
     - Meaning
   * - ``kp.storm_level``
     - NOAA geomagnetic storm scale: G1 at Kp 5, G2 at 6, G3 at 7, G4 at 8,
       G5 at 9; ``null`` below 5
   * - ``geomagnetic_activity``
     - ``quiet`` below Kp 3, ``unsettled`` from 3, ``active`` from 4,
       ``storm`` from 5
   * - ``solar_wind.spacecraft``
     - The spacecraft NOAA marks as operational for the row

Other routes
------------

.. list-table::
   :header-rows: 1
   :widths: 10 45 45

   * - Method
     - Path
     - Behaviour
   * - GET
     - ``/api/v1/spaceweather/history``
     - Always empty with a note: the server keeps no history
   * - POST
     - ``/api/v1/spaceweather/alerts/evaluate``
     - Alerts for the measured storm level and solar wind above 600 km/s;
       empty without a measurement
   * - GET
     - ``/api/v1/spaceweather/correlations``, ``/correlations/{user_id}``
     - 501
   * - GET
     - ``/api/v1/spaceweather/recommendations``,
       ``/recommendations/{user_id}``
     - 501
   * - GET
     - ``/api/v1/spaceweather/alerts/hrv-correlation``
     - 501
   * - GET
     - ``/api/v1/spaceweather/alerts/evaluate?kp=&solar_wind=``
     - Conditions for supplied values (Kp 0–9, wind 0–5000 km/s)
   * - POST
     - ``/api/v1/spaceweather/alerts/hrv-correlation``
     - Pearson's r and two-sided p-value of supplied ``[kp, rmssd]`` pairs;
       keeps nothing, but RMSSD is biometric, so it needs the explicit
       ``PUR-BIOMETRIC`` choice (403 ``privacy_choice_required`` without it,
       since 2026-11-21)
   * - GET
     - ``/api/v2/space-weather/current``, ``/kp``
     - The same measurement in the standalone field names
   * - GET
     - ``/api/v2/space-weather/schumann``, ``/recommendations``
     - 501
   * - GET
     - ``/api/v1/cgp/realtime/space-weather``
     - The ``/current`` observation
   * - POST
     - ``/api/v1/hrv/scan``
     - Correlations of supplied HRV readings with their Kp
   * - POST
     - ``/api/v1/hrv/adjust``
     - 501

An alert has a ``severity``, an ``event_type`` (``geomagnetic_storm``,
``high_speed_solar_wind`` or ``no_storm``), a ``message`` and the Kp. Severity
grows with the storm level — G1 watch, G2 and G3 warning, G4 and G5 alert — as
this module's own convention; NOAA's watch, warning and alert are product
types, not levels. Alerts carry no advice about sessions.

HRV–Kp correlation
------------------

**Module:** ``src/fluctara/spaceweather/hrv_correlation.py``

``HRVGeomagCorrelator`` pairs each HRV reading with the nearest Kp value within
one hour and, with at least three pairs, reports Pearson's r and its two-sided
p-value (Student's t on n − 2 degrees of freedom) for RMSSD against Kp, and for
SDNN and LF/HF against Kp when every paired reading carries them. A constant
series has no defined coefficient and is reported as ``null``. No strength
label, recommendation or protocol is derived.

``/api/v1/hrv/scan`` pairs every supplied reading with the Kp value it carries.
Earlier versions also correlated HRV with a Schumann frequency fixed at 7.83 Hz
and a "cosmic-ray flux" computed from Kp, filled missing SDNN and LF/HF with
invented values, labelled correlations strong or weak without significance,
and turned them into protocol advice. Both ``/api/v1/hrv/scan`` and
``/api/v1/hrv/adjust`` take HRV readings, so they need the explicit
``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``
(since 2026-11-19); ``/adjust`` answers 501 after the check.

Associations between geomagnetic activity and HRV have been reported (for
example McCraty et al. 2017) but are not established, and a correlation in a
few of a person's own readings is not evidence of any effect.

Session orchestrator
--------------------

When a space-weather provider is configured, the session orchestrator reads
the measured Kp, activity class and source once, when the session starts, and
records them in entraining telemetry and in the session summary. Reading once
keeps a live feed's network fetch out of the per-sample loop. It no longer
switches the protocol to ``grounding_earth``
during a geomagnetic storm.

Static dashboard panel
----------------------

The space-weather panel of the static dashboard at ``/static/index.html`` shows
the same measurement or the reason there is none, and the alerts from
``POST /api/v1/spaceweather/alerts/evaluate``. It previously read fields the
route never returned, so it always showed the storm level as "quiet"; it also
requested alerts with GET, which the route does not accept, and offered
recommendations and per-user correlations, which now answer 501. Values are set
as text, never parsed as HTML.
