# Ephemeris test fixtures

- `de421_2025-12-15_2026-04-15.bsp` — excerpt of JPL DE421
  (`https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp`, 16 788 480 bytes, SHA-256
  `a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc`, fetched 2026-09-14), made with
  `python -m jplephem excerpt 2025/12/15 2026/4/15 de421.bsp de421_2025-12-15_2026-04-15.bsp`
  (jplephem bundled with Skyfield 1.55). SHA-256 of the excerpt:
  `51c9c32ec652411c69f697f532006130a83bd1718f6db6efdeae265dc18a52a7`. It lets the JPL-file code path run on
  real Chebyshev data without the 16.8 MB file.
- `horizons_chiron_apparent_longitude.json` — JPL Horizons apparent geocentric ecliptic-of-date longitudes of
  2060 Chiron; the query, service, date and orbit solution are recorded inside the file.
