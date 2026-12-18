# OCEL PPM readiness: test2 allgemein 230326

## Scope
- Events: 140; objects: 31; workpieces: 2; orders: 5.
- Quality flag: **clean**; unmatched requests: 0; events without object links: 0.
- Converter dropped-event reason counters: **not available**. `converter_coverage_and_dropped_events.csv` reports source records without represented source lines as a coverage diagnostic, not as dropped events.

## PPM target and clock decision
- Prediction point: after each workpiece-linked process event.
- Target: event-time seconds until the next workpiece-linked event with lifecycle `START`; samples with no next start remain explicitly missing.
- Feature availability cutoff: capture/known-at time; only observations captured by the prediction point may be used. Event time is retained for process durations; no clock offset correction is applied.
- Clock offset pairs: 0; median module-minus-CCU offset: None.
- Capture-order violations: 0; large message gaps: 0.

## Coverage, steps, and load
- Workpiece prediction samples: 6; with target: 2; missing target: 4.
- Estimated sample loss if censored traces are dropped: 0.0%.
- Paired process durations: 0; paired ENQUEUED-to-IN_PROGRESS queue waits: 1.
- Completed trips: 1; empty: 0; multi-workpiece associations: 0.
- Active-order load levels observed: 1 (limited variation).

## Decision gates
- **timestamp consistency: review offsets/latency.** Review clock offset and source-specific latency before treating event-time durations as synchronized.
- **fixed order: majority variant observed.** No canonical route is hard-coded; deviations list identifies repeated/error/charging events only.
- **sample and load sufficiency: not a modelling go-ahead.** 2 samples with target; 1 active-order load bins.
- **cross-recording graph links: PASS.** Repeated resource/location IDs must be namespaced or excluded when building a combined graph.

## Interpretation limits
- A relation or temporal overlap is not evidence of physical causality.
- Queue wait is a proxy; free-module waiting, complete handover, FTS wait, and fault duration cannot be consistently decomposed from this telemetry.
- Shared Resource/Location IDs appear in multiple recordings by design. Namespace them by recording or exclude them as global hubs in a combined predictive graph.
- Filename-based generated-run candidates are only hints; confirm provenance before final split assignment.
