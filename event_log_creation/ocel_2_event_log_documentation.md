# MQTT to OCEL 2.0: conversion and data model

## 1. Purpose and scope

[`ocel_2_event_log.py`](./ocel_2_event_log.py) converts an MQTT JSON Lines
recording into an OCEL 2.0 JSON log. It retains the filtered log's process
activities and FTS trip reconstruction, but goes beyond that event population:
it adds evidence-backed control observations from CCU orders and production
plans, module action states, FTS state updates, and meaningful resource
availability and connection transitions. Repeated queue, inventory and battery
observations are retained only as object state information or excluded as
events. The original
filtered XES remains unchanged as a separate process-oriented representation.

The resulting log is object-centric: an event can relate to a workpiece, order,
resource, transport trip, and/or location at once. These shared relationships
are not flattened into independent workpiece traces.

## 2. Reproducing the conversion

From the repository root, run:

```powershell
py event_log_creation\ocel_2_event_log.py "default_process\Ablauf2.1 08072026.jsonl"
```

By default, the output is written beside the input as
`Ablauf2.1 08072026_ocel2.json`; the default recording identifier is the input
filename without its extension. To choose another destination and set an
explicit stable recording identifier:

```powershell
py event_log_creation\ocel_2_event_log.py "default_process\Ablauf2.1 08072026.jsonl" `
  --output "default_process\Ablauf2.1 08072026_ocel.json" `
  --recording-id "production-run-2026-07-08-a"
```

The script requires Python 3 and pandas, because the shared filtered-event
builder uses pandas timestamps and data frames. It reads the source line by
line, reports malformed JSON with the input line number, and retains original
one-based line numbers. FTS and other stateful controller updates are processed
in payload-event-time order when available, with source line as a deterministic
tie-breaker; capture time is the fallback. The generated JSON is validated
before writing.

## 3. OCEL 2.0 JSON structure

The export uses the four top-level collections in the OCEL 2.0 JSON exchange
format:

| Collection      | Contents                                                                                                         |
| --------------- | ---------------------------------------------------------------------------------------------------------------- |
| `eventTypes`  | Activity names and the typed attributes observed for each activity.                                              |
| `events`      | Stable event ID, activity type, UTC timestamp, attributes, and qualified object relationships.                   |
| `objectTypes` | Object type names and their typed attributes.                                                                    |
| `objects`     | Stable object ID, object type, timestamped attribute observations, and qualified object-to-object relationships. |

Event attributes have a `name` and a JSON scalar `value`. Attribute type
declarations use OCEL-supported types `string`, `time`, `integer`, `float`,
and `boolean`. Temporal event attributes such as `capture_timestamp` and
`operation_started_at` use type `time`. Structured values, including routes,
source-line lists, and raw MQTT details, are preserved as compact JSON text in
a string attribute. Event timestamps and timestamped object attributes are
normalized to ISO 8601 UTC strings ending in `Z`.

The converter follows the published OCEL JSON structure and relationship
approach: event-to-object relationships are stored on each event and
object-to-object relationships on the source object. Both contain an
`objectId` and a semantic `qualifier`. Object attribute values are recorded
with their observation time. No case-centric trace collection is introduced.

## 4. Object model and relationship qualifiers

Event IDs and recording-local object IDs include the percent-encoded
`recording_id`. This prevents unrelated recordings from merging when logs are
combined, while keeping IDs reproducible for repeated conversion of the same
source with the same identifier. Workpieces, orders, requests, trips, and
recording objects are recording-scoped. Resource IDs include their `FTS` or
`Module` namespace and are shared across recordings; location IDs are also
shared because station and slot labels refer to the same factory locations.
Choose a unique `--recording-id` for every independent capture before merging
logs.

| OCEL object type  | Source identity                                     | Attributes                                                                                                                                              |
| ----------------- | --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Workpiece`     | `workpiece_id`                                    | Type plus timestamped inventory location/state and observed transport destination, when observed.                                                       |
| `Order`         | CCU `orderId`                                     | Type, control state, production-step counts, and start/stop times as snapshots change.                                                                  |
| `OrderRequest`  | Recording ID plus source line and item index        | Requested order/workpiece type and request time; linked to an order only when the request/order match is unique.                                        |
| `Resource`      | Resource kind and serial number                     | `resource_type`, station subtype, connection/availability/assignment, module state, FTS motion/handling, battery and error observations when present. |
| `TransportTrip` | Recording-local filtered `FTS_Trip_ID`            | Trip ID, origin, destination, route, workpiece set, and operating FTS.                                                                                  |
| `Location`      | Station label or warehouse serial plus storage slot | Label and timestamped occupancy/workpiece state for warehouse slots.                                                                                    |
| `Recording`     | `recording_id`                                    | Source filename, record count, and capture observation-window start/end. This is coverage metadata, not resource availability.                          |
| `ControlQueue`  | `recording_id`                                    | Timestamped active-order and production-step counts from each `ccu/order/active` snapshot.                                                            |
| `Inventory` | `recording_id` | Recording-scoped inventory aggregate linked to every stock snapshot, including snapshots reporting zero slots. |

### Event-to-object links

| Qualifier                   | Target            | Meaning                                                               |
| --------------------------- | ----------------- | --------------------------------------------------------------------- |
| `workpiece`               | `Workpiece`     | This event is explicitly associated with the identified workpiece.    |
| `order`                   | `Order`         | The source event carries this order identifier.                       |
| `performer`               | `Resource`      | This module or FTS is the resource recorded for the event.            |
| `transport_trip`          | `TransportTrip` | This event is part of the filtered log's reconstructed physical trip. |
| `origin`, `destination` | `Location`      | The event records a known transport endpoint.                         |
| `request`                 | `OrderRequest`  | The event was derived from this CCU order request.                    |
| `queue`                   | `ControlQueue`  | The event is a system-level active-order snapshot.                    |
| `inventory` | `Inventory` | The event is a system-level warehouse stock snapshot. |
| `storage_slot`            | `Location`      | The inventory event refers to this warehouse slot.                    |
| `warehouse`               | `Resource`      | The storage event is a snapshot for this warehouse resource.          |
| `recorded_in`             | `Recording`     | The event belongs to this input capture.                              |

### Object-to-object links

| Source to target                   | Qualifier                   | Interpretation                                                                                                                                |
| ---------------------------------- | --------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `Order` to `Workpiece`         | `concerns_workpiece`      | The CCU record associates this order with this workpiece. One order can link to multiple workpieces when the source explicitly contains them. |
| `OrderRequest` to `Order`      | `resulted_in`             | A request/order relation was matched by a unique workpiece or exact request timestamp plus order/workpiece type.                              |
| `OrderRequest` to `Workpiece`  | `requests_workpiece`      | The request explicitly contains the workpiece ID.                                                                                             |
| `TransportTrip` to `Workpiece` | `transports`              | The filtered trip reconstruction identifies the workpiece as cargo.                                                                           |
| `TransportTrip` to `Resource`  | `operated_by`             | The recorded resource performed the reconstructed trip.                                                                                       |
| `TransportTrip` to `Location`  | `origin`, `destination` | The filtered reconstruction identifies an endpoint for the trip.                                                                              |

An object-to-object link means that the source data supports the association;
it is not an assertion that the objects share an independently verified
database foreign key. Order/workpiece associations are stored in one canonical
direction (`Order` to `Workpiece`) to avoid redundant graph edges. Empty
transport trips have resource and location links but no workpiece link. The
converter rejects events lacking a semantic object link; it does not rely on
the `Recording` relationship alone to satisfy this requirement.

## 5. Event creation and granularity

The final log combines two deliberately distinct evidence layers.

### 5.1 Process events carried forward from the filtered log

* Known module order messages become descriptive `Order created: ...` events.
  Selected module `FINISHED` states become the existing process start/completion
  activities. An order is an instruction, not evidence that execution
  succeeded.
* FTS movements are reconstructed from driving transitions, `lastNodeId`,
  observed loads, and `waitingForLoadHandling`. Empty journeys remain trips
  without workpiece relationships.
* The filtered event attributes (activity, lifecycle, order, workpiece,
  resource, route, source topic/line, and details) are retained where present.
  The former XES `case_id` is preserved as the ordinary `source_case_id`
  attribute; it is not an OCEL case or trace.

The filtered builder creates per-workpiece rows for loaded trip start/arrival.
The OCEL converter coalesces rows with the same trip, activity, timestamp,
resource, lifecycle, and endpoints into one physical transition event, then
links that event to all identified cargo workpieces. Different arrival times
remain separate when telemetry supports them. Each workpiece still has its
own relationship to the shared `TransportTrip` object.

### 5.2 Control and state events

| Event type                                     | Source and emission rule                                                                                                                                    | Predictive/process-monitoring signal                                                                                                                                           |
| ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `Order requested`                            | `ccu/order/request`; one event per request object.                                                                                                        | Intake workload and request-to-acceptance delay.                                                                                                                               |
| `Order control state changed`                | `ccu/order/response`, `active`, and `completed`; emitted when the observed state for an order changes.                                                | Order queue age, throughput, cancellation/failure outcomes, and control latency.                                                                                               |
| `Production step state changed`              | `productionSteps[]` in order snapshots; emitted on first observation or a state change.                                                                   | Enqueued work, step waiting time, resource contention, and step progression. Carries command/type, prior/current state, dependency, and reported start/stop times.             |
| `Resource state changed`                    | `ccu/pairing/state`, Module/FTS `/connection`, and module control payload changes. Carries `state_category` plus previous/current values.                     | Readiness, connectivity, assignment, pauses and errors that can explain resource contention or delay.                                                                          |
| `Resource action changed`                    | Changes in module or FTS action state. Carries `action_category`, controller action, previous/current state and the action ID.                             | Machine and transport action start, waiting, failure, cancellation and completion evidence.                                                                                       |
| `FTS state changed`                          | Changes in FTS driving, handling, pause, charging, load, location or error state. Carries `state_category = fts_control` and changed fields.                | Travel, load handling, charging and error transitions that explain transport delays.                                                                                              |
| `Storage slot state changed`                 | Change to a slot's workpiece, type or inventory state. Initial observations are object history rather than events.                                        | Slot occupancy turnover and the time-varying association between workpieces and storage locations.                                                                             |

These control events are observations of the controller's published state,
not independent proof of a physical action. Periodic queue/inventory snapshots
are excluded as standalone events by the default policy; their values remain
available only where a corresponding timestamped object or slot representation
is implemented. Transition events are deduplicated so repeated identical
states do not create an artificial process step. The output retains raw
controller states in attributes and
normalizes the observed `WAITIING` spelling to `WAITING` for state comparison.
Original MQTT payloads remain in `details` or relevant state attributes.

### Information not represented as events

| Information | Default representation | Reason |
|---|---|---|
| Repeated identical resource states | Not exported | No new state transition |
| Initial resource/slot state | Timestamped object attribute; no event | Establishes state history without an artificial transition |
| Battery percentage | Timestamped resource attribute when reported | Technical telemetry, not a process transition |
| Control queue snapshots | Excluded | Polling information rather than a process activity |
| Inventory snapshots | Excluded | Warehouse state is retained through storage-slot changes |
| Camera, environmental sensor, configuration and factsheet data | Excluded | Not used for the current event model |

The default policy is centralized in `EVENT_POLICY`. It can be overridden
for experiments with `--include-queue-snapshots`,
`--include-inventory-snapshots`, or `--emit-initial-state-events`.

The state-transition history initializes from the first observed value. It
does not imply that this first value is the true beginning of the physical
state; intervals at either capture boundary are left/right censored.

### 5.3 Object attribute evolution and source provenance

Object attributes are timestamped and emitted only when their observed value
changes. Examples include `Workpiece.inventory_location`,
`Resource.available_state`, `Resource.driving`, and
`Order.control_state`. `last_transport_destination` is derived from the
filtered arrival event; it is not a continuous location signal. `Location`
objects for storage slots and their occupancy attributes are based on stock
snapshots; a changing `Workpiece.inventory_location` attribute records the
observed evolution without asserting a time-qualified object relationship.
When a slot becomes empty or receives a different workpiece, its current
occupant and the displaced workpiece's `inventory_location` are explicitly
cleared; the preceding timestamped attribute values remain available as history.

Every event retains `recording_id`, `source_sequence`, `source_line`,
`source_topic`, and `capture_timestamp` when available. The
`event_timestamp_source` attribute names the field used for the event time
(for example `action.timestamp`, `payload.timestamp`, `payload.ts`, or
`capture.timestamp`). For CCU control events, event-specific timestamps are
preferred when semantically appropriate: request time for requests,
`receivedAt`/`startedAt` for order responses, step `startedAt` or `stoppedAt`
for production-step transitions, and stop/capture time for completion. Queue
and inventory snapshots use capture/observation time.

## 6. Time, coverage, and limitations

For filtered events, time selection remains action timestamp, payload
`timestamp`, payload `ts`, and then the outer record capture timestamp. FTS
state reconstruction is ordered by the payload timestamp (falling back to
capture time) and source line. This avoids reconstructing a stateful trip in
recorder arrival order when the payload provides a different event time.
Events without a usable event time are omitted. All exported times are
normalized to UTC.

The log covers selected MQTT evidence, not every physical factory event.
Telemetry families not used for explicit supported events (for example
environmental sensors, camera images, factsheets, configuration, and unlinked
topics) are excluded. A missing event can mean that the action was not
observed, its topic was excluded, the recording was incomplete, or a required
identity/timestamp was unavailable; it does not prove that the action did not
occur.

This recording reports `paused = false` and empty FTS error lists in its
captured FTS state samples, and its FTS battery state reports charging as
false. It does not provide an explicit, complete idle/blocked/offline history
or a validated available-time denominator. Therefore:

* Trip duration and loaded/empty movement can be studied where start and
  arrival are both observed.
* Availability and assignment can be analyzed from CCU pairing observations.
* A utilization ratio based on trip time divided by the capture window is only
  a trip-time share, not validated FTS utilization.
* Do not infer blocked time, downtime, idle state, charging intervals, or
  resource availability before the first/after the last observation without
  separate supporting evidence.
* Missing arrival events, unseen cargo changes, unsupported resources, and
  state snapshots with missing timestamps remain incomplete observations.

The `Recording` object's `observation_start` and `observation_end` describe
the capture window only. They are not a resource-availability interval.

## 7. Process mining and predictive process monitoring

The object graph supports complementary projections without exporting
separate case-centric logs:

* **Workpiece-centric:** follow `workpiece` event links for production and
  transport history; inspect `inventory_location` and transport arrivals as
  timestamped location evidence.
* **Order-centric:** follow `order` links and `Order.concerns_workpiece`
  relationships to compare requests, order control states, enqueued/running
  plan steps, resource execution, and completion.
* **Resource-centric:** filter `Resource` objects by `resource_type` or
  `station_type`; compare availability/assignment changes with machine action
  and FTS movement/state events.
* **Trip-centric:** use one event per co-observed physical trip transition,
  linked to a `TransportTrip`, its FTS, origin/destination, and all observed
  cargo workpieces. Filter on trip object type or qualifier to avoid counting
  per-workpiece events as multiple vehicle movements.
* **Control-system perspective:** analyze queue/availability/inventory
  snapshots as context for process events. These observation types are not
  interchangeable with workpiece execution events and may be filtered out for
  discovery algorithms sensitive to polling events.

### Predictive process monitoring research protocol

The control attributes expose candidate predictors for delay or bottleneck
models: current and historical enqueued-step counts, active-order counts,
resource assignment/availability, prior action state, order age, queue
occupancy, FTS driving/handling/battery state, and storage occupancy. Possible
targets include (a) whether an order exceeds a predeclared completion-time
threshold, (b) remaining time to a terminal order state, or (c) whether a
specific production step experiences a long enqueued-to-running interval.

For defensible experiments:

1. Define the prediction point and target before feature construction. At
   prediction time `t`, use only records with event time `<= t`; do not use
   later `stoppedAt`, final order state, future stock/availability snapshots,
   or terminal production-step counts as predictors.
2. Derive durations from matched start/end evidence, state assumptions
   explicitly, and mark observations censored at capture boundaries. Do not
   treat a missing completion as a negative outcome.
3. Keep all events belonging to the same order/workpiece (and preferably the
   same recording or production day) in one data partition. Use a chronological
   or leave-one-recording-out evaluation rather than random event-level
   splitting; otherwise repeated state observations leak information between
   training and test sets.
4. Report cohort size, missing-identity rates, event coverage, censoring,
   timestamp source, label prevalence, baseline performance, and uncertainty.
   Compare against simple temporal/resource baselines before complex models.
5. Treat observed `BUSY`, `READY`, `assigned`, queue counts, and occupancy as
   proxies defined by this controller implementation; verify their operational
   meanings with the system owner before making causal or intervention claims.
6. Pre-register delay thresholds, prediction horizons, inclusion/exclusion
   rules, and the evaluation metric. Report calibration and performance by
   workpiece type, order type, resource, and recording when sample size allows.

The supplied recording is one capture with 18 CCU order requests and 9
observed workpieces. It is suitable for validating extraction logic and
illustrating feature construction, not for estimating generalizable predictive
performance or causal bottlenecks. Multiple independent recordings and
prospective validation are needed. Avoid claiming that a resource state
caused a delay solely because it preceded it; scheduling policy, shared loads,
and unobserved physical conditions may confound the association.

The JSON can be imported with PM4Py OCEL 2 support, for example:

```python
import pm4py

ocel = pm4py.read_ocel2("Ablauf2.1 08072026_ocel2.json")
```

In downstream OC-DFG or object-centric Petri-net discovery, document the
selected object types and activity set. In particular, consider running
separate discovery views for `Workpiece`/`Order`, `Resource`, and
`TransportTrip`. Control snapshots can be kept for PPM features while excluded
from a process model if their sampling cadence dominates business activities.

## 8. Validation and interpretation

The focused tests in [`test_ocel_2_event_log.py`](./test_ocel_2_event_log.py)
cover shared-trip coalescing, multiple workpieces per order, run-scoped IDs,
control-state event generation, inventory/queue modeling, temporal attribute
types, and rejection of events without a semantic object link. The converter
also validates its output before writing: event/object IDs and types,
relationship targets and qualifiers, mandatory event-to-object links,
timestamps, and declared attribute value types.

The generated recording was independently imported with PM4Py's OCEL 2 JSON
reader. The output follows the four standard collections; relationship
qualifiers are project-specific semantic labels and should be retained in
analysis. A syntactically valid OCEL import does not establish that each
domain interpretation or controller state is physically correct.

## 9. References

1. I. Koren, J. N. Adams, A. Berti, and W. M. P. van der Aalst. “OCEL 2.0
   Resources – www.ocel-standard.org.” *ICPM 2023: ICPM Doctoral Consortium
   and Demo Track*, 2023. arXiv:2403.01982.
2. OCEL Standard. [Specification overview](https://www.ocel-standard.org/specification/overview/)
   and [JSON exchange format](https://www.ocel-standard.org/specification/formats/json/).
3. The source-specific event scope and interpretation are documented in
   [`MQTT_TOPIC_GUIDE.md`](../Notizen/MQTT_TOPIC_GUIDE.md) and
   [`documentation.md`](./documentation.md).
4. A. Berti, S. van Zelst, and D. Schuster. “PM4Py: A Process Mining
   Library for Python.” *Software Impacts* 17 (2023), 100556.
