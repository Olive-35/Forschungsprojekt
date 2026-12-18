# OCEL PPM readiness: Ablauf2 011026

## Scope
- Events: 1,074; objects: 88; workpieces: 9; orders: 36.
- Quality flag: **clean**; unmatched requests: 0; events without object links: 0.
- Converter dropped-event reason counters: **not available**. `converter_coverage_and_dropped_events.csv` reports source records without represented source lines as a coverage diagnostic, not as dropped events.

## PPM target and clock decision
- Prediction point: after each workpiece-linked process event.
- Target: event-time seconds until the next workpiece-linked event with lifecycle `START`; samples with no next start remain explicitly missing.
- Feature availability cutoff: capture/known-at time; only observations captured by the prediction point may be used. Event time is retained for process durations; no clock offset correction is applied.
- Clock offset pairs: 16; median module-minus-CCU offset: -0.06000000000000005.
- Capture-order violations: 0; large message gaps: 16.

## Coverage, steps, and load
- Workpiece prediction samples: 793; with target: 609; missing target: 184.
- Estimated sample loss if censored traces are dropped: 3.8%.
- Paired process durations: 6; paired ENQUEUED-to-IN_PROGRESS queue waits: 31.
- Completed trips: 12; empty: 4; multi-workpiece associations: 2.
- Active-order load levels observed: 2 (variation observed).

## Decision gates
- **timestamp consistency: review offsets/latency.** review required; no offset correction applied
- **fixed order: exceptions observed; define them before fixed-order modelling.** No canonical route is hard-coded; deviations list identifies repeated/error/charging events only.
- **sample and load sufficiency: not a modelling go-ahead.** 609 samples with target; 2 active-order load bins.
- **cross-recording graph links: FAIL.** Repeated resource/location IDs must be namespaced or excluded when building a combined graph.

## Interpretation limits
- A relation or temporal overlap is not evidence of physical causality.
- Queue wait is a proxy; free-module waiting, complete handover, FTS wait, and fault duration cannot be consistently decomposed from this telemetry.
- Shared Resource/Location IDs appear in multiple recordings by design. Namespace them by recording or exclude them as global hubs in a combined predictive graph.
- Filename-based generated-run candidates are only hints; confirm provenance before final split assignment.
