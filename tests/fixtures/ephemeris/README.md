# Ephemeris test fixtures

- `de421_2025-12-15_2026-04-15.bsp` — excerpt of JPL DE421
  (`https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp`, 16 788 480 bytes, SHA-256
  `a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc`, fetched 2026-09-14), made with
  `python -m jplephem excerpt 2025/12/15 2026/4/15 de421.bsp de421_2025-12-15_2026-04-15.bsp`
  (jplephem bundled with Skyfield 1.55). SHA-256 of the excerpt:
  `51c9c32ec652411c69f697f532006130a83bd1718f6db6efdeae265dc18a52a7`. It lets the JPL-file code path run on
  real Chebyshev data without the 16.8 MB file.
- `de440s_2025-12-15_2026-04-15.bsp` — excerpt of JPL DE440s
  (`https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440s.bsp`, 32 726 016 bytes, SHA-256
  `c1c7feeab882263fc493a9d5a5b2ddd71b54826cdf65d8d17a76126b260a49f2`, fetched 2026-12-31 and equal to the copy and
  the MD5 checksum that NAIF publishes), made with
  `python -m jplephem excerpt 2025/12/15 2026/4/15 de440s.bsp de440s_2025-12-15_2026-04-15.bsp`. SHA-256 of the
  excerpt: `de116455eed3eebbca073f1f125184fdbd37470df2269a0b57286c949a80058d`. Unlike DE421 it holds no position of the
  centre of Mars, only the barycentre of Mars and its moons.
- `horizons_chiron_apparent_longitude.json` — JPL Horizons apparent geocentric ecliptic-of-date longitudes of
  2060 Chiron; the query, service, date and orbit solution are recorded inside the file.
