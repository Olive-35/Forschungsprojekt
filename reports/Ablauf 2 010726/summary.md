# OCEL PPM readiness: Ablauf 2 010726

## Scope
- Events: 332; objects: 43; workpieces: 3; orders: 9.
- Quality flag: **clean**; unmatched requests: 0; events without object links: 0.
- Converter dropped-event reason counters: **not available**. `converter_coverage_and_dropped_events.csv` reports source records without represented source lines as a coverage diagnostic, not as dropped events.

## PPM target and clock decision
- Prediction point: after each workpiece-linked process event.
- Target: event-time seconds until the next workpiece-linked event with lifecycle `START`; samples with no next start remain explicitly missing.
- Feature availability cutoff: capture/known-at time; only observations captured by the prediction point may be used. Event time is retained for process durations; no clock offset correction is applied.
- Clock offset pairs: 1; median module-minus-CCU offset: -0.05600000000000005.
- Capture-order violations: 3; large message gaps: 1.

## Coverage, steps, and load
- Workpiece prediction samples: 212; with target: 128; missing target: 84.
- Estimated sample loss if censored traces are dropped: 63.7%.
- Paired process durations: 0; paired ENQUEUED-to-IN_PROGRESS queue waits: 3.
- Completed trips: 4; empty: 1; multi-workpiece associations: 1.
- Active-order load levels observed: 2 (variation observed).

## Decision gates
- **timestamp consistency: review offsets/latency.** insufficient matched pairs to assess
- **fixed order: fixed-order candidate for all observed types.** No canonical route is hard-coded; deviations list identifies repeated/error/charging events only.
- **sample and load sufficiency: not a modelling go-ahead.** 128 samples with target; 2 active-order load bins.
- **cross-recording graph links: FAIL.** Repeated resource/location IDs must be namespaced or excluded when building a combined graph.

## Interpretation limits
- A relation or temporal overlap is not evidence of physical causality.
- Queue wait is a proxy; free-module waiting, complete handover, FTS wait, and fault duration cannot be consistently decomposed from this telemetry.
- Shared Resource/Location IDs appear in multiple recordings by design. Namespace them by recording or exclude them as global hubs in a combined predictive graph.
- Filename-based generated-run candidates are only hints; confirm provenance before final split assignment.
