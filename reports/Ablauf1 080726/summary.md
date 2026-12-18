# OCEL PPM readiness: Ablauf1 080726

## Scope
- Events: 1,168; objects: 76; workpieces: 5; orders: 17.
- Quality flag: **clean**; unmatched requests: 0; events without object links: 0.
- Converter dropped-event reason counters: **not available**. `converter_coverage_and_dropped_events.csv` reports source records without represented source lines as a coverage diagnostic, not as dropped events.

## PPM target and clock decision
- Prediction point: after each workpiece-linked process event.
- Target: event-time seconds until the next workpiece-linked event with lifecycle `START`; samples with no next start remain explicitly missing.
- Feature availability cutoff: capture/known-at time; only observations captured by the prediction point may be used. Event time is retained for process durations; no clock offset correction is applied.
- Clock offset pairs: 19; median module-minus-CCU offset: -0.062000000000000055.
- Capture-order violations: 1; large message gaps: 19.

## Coverage, steps, and load
- Workpiece prediction samples: 1,273; with target: 1,156; missing target: 117.
- Estimated sample loss if censored traces are dropped: 0.0%.
- Paired process durations: 8; paired ENQUEUED-to-IN_PROGRESS queue waits: 39.
- Completed trips: 21; empty: 1; multi-workpiece associations: 17.
- Active-order load levels observed: 2 (variation observed).

## Decision gates
- **timestamp consistency: review offsets/latency.** review required; no offset correction applied
- **fixed order: exceptions observed; define them before fixed-order modelling.** No canonical route is hard-coded; deviations list identifies repeated/error/charging events only.
- **sample and load sufficiency: not a modelling go-ahead.** 1156 samples with target; 2 active-order load bins.
- **cross-recording graph links: FAIL.** Repeated resource/location IDs must be namespaced or excluded when building a combined graph.

## Interpretation limits
- A relation or temporal overlap is not evidence of physical causality.
- Queue wait is a proxy; free-module waiting, complete handover, FTS wait, and fault duration cannot be consistently decomposed from this telemetry.
- Shared Resource/Location IDs appear in multiple recordings by design. Namespace them by recording or exclude them as global hubs in a combined predictive graph.
- Filename-based generated-run candidates are only hints; confirm provenance before final split assignment.
