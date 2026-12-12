Startup performance
===================

The :doc:`lazy router registry <../architecture/lazy-registry>` defers
route imports until the first call to ``create_app()``. A timing test in
an existing pytest process can reuse modules loaded by earlier tests.
Use a fresh interpreter for each cold sample.

Measuring startup
-----------------

Run these commands from the repository root with the Python test
dependencies installed.

.. code:: bash

   python -m benchmarks.python.profile_startup
   python -m coverage run -m benchmarks.python.profile_startup
   python -m pytest tests/unit/test_startup.py -v --durations=10

The profiler uses temporary stores. It prints JSON with wall time
(``wall_s``) and process CPU time (``cpu_s``) in seconds for server
import, the first factory call and a second call in the same process.
Each call builds a separate application. The two top-level route counts
include router groups. The path test descends into those groups to count
distinct paths.

Run both profiles on an idle host, then repeat while the usual build
runs. Use separate coverage data files for simultaneous runs. A large
gap between elapsed and CPU time can reflect scheduling or I/O waits.
The profile excludes interpreter launch, ASGI lifespan warm-up and the
first request. The health test exercises startup and a real request
separately.

Test limits
-----------

``tests/unit/test_startup.py`` checks the following limits.

+----------------------------------+----------------------------------+
| Check                            | Limit                            |
+==================================+==================================+
| Fluctara modules after importing | At most 31, including zero route |
| the server                       | modules                          |
+----------------------------------+----------------------------------+
| New entries in ``sys.modules``   | Fewer than 500                   |
+----------------------------------+----------------------------------+
| Distinct registered paths        | At least 700                     |
+----------------------------------+----------------------------------+
| REST and WebSocket registrations | At least 170 and 14 respectively |
+----------------------------------+----------------------------------+
| Factory wall time                | Under 30 seconds before scaling  |
+----------------------------------+----------------------------------+

The import checks run in subprocesses. The factory timing assertion uses
the larger applicable multiplier, 4 for coverage or 2 for hosted CI. A
separate pytest timeout can expire earlier, including during fixture
setup.
