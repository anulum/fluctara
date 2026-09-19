Closed-Loop Control Performance
================================

Every call in this crate sits on a per-update path, so each is measured on both
of the branches it can take. Figures are Criterion medians with 95% confidence
intervals, measured on an 11th Gen Intel Core i5-11600K @ 3.90 GHz, rustc 1.98.1,
release profile with LTO.

Per-update cost
----------------

.. list-table::
   :header-rows: 1
   :widths: 45 25 30

   * - Operation
     - Median
     - 95% CI
   * - ``PidController::update``, output in range
     - 4.61 ns
     - 4.56–4.67 ns
   * - ``PidController::update``, output clamped
     - 4.42 ns
     - 4.38–4.47 ns
   * - ``BiometricToAudioMapper::map``
     - 1.95 ns
     - 1.92–1.99 ns
   * - ``SessionStateMachine::tick``
     - 2.25 ns
     - 2.23–2.28 ns
   * - Rule evaluation, no rule fires
     - 10.4 ns
     - 10.2–10.6 ns
   * - Rule evaluation, every rule fires
     - 103 ns
     - 98.4–108 ns

A full closed-loop update — PID, mapping, rule evaluation and state advance —
costs about **19 ns** while the rules are quiet and about **112 ns** on an update
where they all fire. At a 50 Hz control rate that is roughly one part in a
million of the available time; the loop is not a performance constraint.

Rule evaluation is the only call whose two branches differ materially: firing
costs about ten times a quiet pass, because outcomes are collected into a vector
while an empty result allocates nothing. Clamping the PID output is, if anything,
marginally cheaper than not clamping.

Scope and limits
-----------------

These measure the controller's own arithmetic. They do not measure sensor
acquisition, transport, or audio rendering, and — as the crate's documentation
states — a controller state or mapped audio parameter is an algorithmic result,
not a physiological safety determination.

The firing benchmark builds a fresh evaluator per iteration outside the timed
closure. The shipped rules carry 30- to 60-second cooldowns, so reusing one
evaluator would fire on the first iteration and then measure the cooldown path
for every remaining one, under a name that says firing.
