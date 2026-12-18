"""Convert MQTT JSONL recordings to validated OCEL 2.0 JSON event logs.

The converter reuses the filtered event builder for process-level activities,
then adds evidence-backed controller state observations for object-centric
process analysis and predictive process monitoring.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

import pandas as pd

try:
    from event_log_creation.filtered_event_log import build_filtered_event_log
except ModuleNotFoundError as error:
    if error.name != "event_log_creation":
        raise
    from filtered_event_log import build_filtered_event_log


OBJECT_TYPE_NAMES = (
    "Workpiece",
    "Order",
    "OrderRequest",
    "Resource",
    "TransportTrip",
    "Location",
    "Recording",
    "ControlQueue",
    "Inventory",
)

TEMPORAL_ATTRIBUTE_NAMES = {
    "capture_timestamp",
    "event_time",
    "requested_at",
    "received_at",
    "started_at",
    "stopped_at",
    "last_seen",
    "paired_since",
    "operation_started_at",
    "operation_stopped_at",
    "observation_start",
    "observation_end",
}


EVENT_POLICY = {
    "process_events": True,
    "order_requests": True,
    "order_state_changes": True,
    "production_step_changes": True,
    "resource_state_changes": True,
    "resource_action_changes": True,
    "fts_state_changes": True,
    "queue_snapshots": False,
    "inventory_snapshots": False,
    "storage_slot_changes": True,
    "battery_value_changes": False,
    "repeated_state_observations": False,
    "emit_initial_state_events": False,
    "emit_state_change_events": True,
}


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse an input timestamp as UTC without allowing invalid values to sort first."""
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def read_mqtt_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read JSONL messages and retain their original one-based line numbers."""
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"{path}: invalid JSON on line {line_number}: {error.msg}"
                ) from error
            if not isinstance(record, dict):
                raise ValueError(
                    f"{path}: line {line_number} must contain a JSON object."
                )
            record["_source_line"] = line_number
            records.append(record)
    return records


def _find_scalar(data: Any, key: str) -> str | None:
    """Find a non-empty scalar within one record, not across sibling records."""
    if isinstance(data, dict):
        value = data.get(key)
        if value is not None and not isinstance(value, (dict, list)) and value != "":
            return str(value)
        for child in data.values():
            found = _find_scalar(child, key)
            if found is not None:
                return found
    elif isinstance(data, list):
        for child in data:
            found = _find_scalar(child, key)
            if found is not None:
                return found
    return None


def _find_scalars(data: Any, key: str) -> list[str]:
    """Find distinct scalar values recursively without crossing input records."""
    values: list[str] = []
    if isinstance(data, dict):
        value = data.get(key)
        if value is not None and not isinstance(value, (dict, list)) and value != "":
            values.append(str(value))
        for child in data.values():
            values.extend(_find_scalars(child, key))
    elif isinstance(data, list):
        for child in data:
            values.extend(_find_scalars(child, key))
    return list(dict.fromkeys(values))


def _payload_items(payload: Any) -> Iterable[dict[str, Any]]:
    """Yield object payloads, including objects inside CCU payload arrays."""
    if isinstance(payload, dict):
        yield payload
    elif isinstance(payload, list):
        yield from (item for item in payload if isinstance(item, dict))


def _order_workpiece_mapping(
    records: Iterable[dict[str, Any]],
) -> dict[str, list[str]]:
    """Recover all order/workpiece associations within each CCU order object."""
    records = list(records)
    mapping: dict[str, list[str]] = defaultdict(list)
    for record in records:
        if record.get("topic") not in {
            "ccu/order/response",
            "ccu/order/active",
            "ccu/order/completed",
        }:
            continue
        for payload in _payload_items(record.get("payload")):
            order_id = _find_scalar(payload, "orderId")
            workpiece_ids = _find_scalars(payload, "workpieceId")
            if order_id is not None:
                for workpiece_id in workpiece_ids:
                    if workpiece_id not in mapping[order_id]:
                        mapping[order_id].append(workpiece_id)
    requests, order_requests = _request_correlations(records)
    for order_id, request_id in order_requests.items():
        workpiece_id = requests[request_id].get("workpiece_id")
        if workpiece_id and workpiece_id not in mapping[order_id]:
            mapping[order_id].append(workpiece_id)
    return dict(mapping)


def _record_sort_key(record: dict[str, Any]) -> tuple[bool, datetime, int]:
    """Order each stateful stream by its relevant event time and source line."""
    payloads = list(_payload_items(record.get("payload")))
    timestamp = None
    topic = str(record.get("topic", ""))
    if topic.startswith("module/v1/ff/"):
        for payload in payloads:
            action_values: list[Any] = []
            if isinstance(payload.get("action"), dict):
                action_values.append(payload["action"].get("timestamp"))
            actions = payload.get("actionStates", payload.get("actionState"))
            if isinstance(actions, dict):
                actions = [actions]
            if isinstance(actions, list):
                action_values.extend(
                    action.get("timestamp")
                    for action in actions
                    if isinstance(action, dict)
                )
            timestamp = next(
                (
                    parsed
                    for parsed in (_parse_timestamp(value) for value in action_values)
                    if parsed is not None
                ),
                None,
            )
            if timestamp is not None:
                break
    if timestamp is None and topic.startswith("fts/v1/ff/"):
        for payload in payloads:
            timestamp = _parse_timestamp(payload.get("timestamp")) or _parse_timestamp(
                payload.get("ts")
            )
            if timestamp is not None:
                break
    if timestamp is None and topic.startswith("module/v1/ff/"):
        for payload in payloads:
            timestamp = _parse_timestamp(payload.get("timestamp")) or _parse_timestamp(
                payload.get("ts")
            )
            if timestamp is not None:
                break
    if timestamp is None and topic == "ccu/order/request":
        for payload in payloads:
            timestamp = _parse_timestamp(payload.get("timestamp")) or _parse_timestamp(
                payload.get("ts")
            )
            if timestamp is not None:
                break
    if timestamp is None and topic == "ccu/state/stock":
        for payload in payloads:
            timestamp = _parse_timestamp(payload.get("ts")) or _parse_timestamp(
                payload.get("timestamp")
            )
            if timestamp is not None:
                break
    if timestamp is None and topic.endswith("/connection"):
        for payload in payloads:
            timestamp = _parse_timestamp(payload.get("timestamp"))
            if timestamp is not None:
                break
    timestamp = timestamp or _parse_timestamp(record.get("timestamp"))
    return (
        timestamp is None,
        timestamp or datetime.max.replace(tzinfo=timezone.utc),
        int(record["_source_line"]),
    )


def _is_missing(value: Any) -> bool:
    """Test scalar missing values while leaving structured values intact."""
    if value is None:
        return True
    if isinstance(value, (list, tuple, dict, set)):
        return False
    missing = pd.isna(value)
    return bool(missing)


def _utc_iso(value: Any) -> str:
    """Serialize a pandas or Python timestamp as an ISO-8601 UTC value."""
    timestamp = pd.to_datetime(value, utc=True, errors="raise")
    return timestamp.isoformat().replace("+00:00", "Z")


def _json_safe(value: Any) -> Any:
    """Return a JSON scalar; structured source values remain losslessly JSON text."""
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if isinstance(value, pd.Timestamp):
        return _utc_iso(value)
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return _utc_iso(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _ocel_type(value: Any, name: str | None = None) -> str:
    """Infer an OCEL-supported type after JSON normalization."""
    value = _json_safe(value)
    if name in TEMPORAL_ATTRIBUTE_NAMES and _parse_timestamp(value) is not None:
        return "time"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "float"
    return "string"


def _object_id(
    object_type: str,
    identifier: Any,
    recording_id: str = "recording",
    resource_subtype: str | None = None,
) -> str:
    """Namespace recording-local IDs and keep factory resource IDs reusable."""
    encoded_identifier = quote(str(identifier), safe="-_.~")
    if object_type in {"Resource", "Location"}:
        subtype = (
            f"{quote(resource_subtype, safe='-_.~')}:"
            if resource_subtype
            else ""
        )
        return f"{object_type.lower()}:{subtype}{encoded_identifier}"
    encoded_recording = quote(recording_id, safe="-_.~")
    return f"{object_type.lower()}:{encoded_recording}:{encoded_identifier}"


def _add_typed_attribute(
    attributes: list[dict[str, Any]], name: str, value: Any
) -> str:
    """Add an event attribute and return its declared OCEL type."""
    normalized = _json_safe(value)
    if name in TEMPORAL_ATTRIBUTE_NAMES:
        parsed = _parse_timestamp(normalized)
        if parsed is not None:
            normalized = _utc_iso(parsed)
    value_type = _ocel_type(normalized, name)
    attributes.append({"name": name, "value": normalized})
    return value_type


def _merge_type(current: str | None, incoming: str) -> str:
    """Keep declarations stable when one attribute has heterogeneous values."""
    if current is None or current == incoming:
        return incoming
    return "string"


def _time_from_candidates(
    record: dict[str, Any],
    candidates: Iterable[tuple[str, Any]],
) -> tuple[pd.Timestamp | None, str | None]:
    """Return the first parseable event time and the field that supplied it."""
    for source, value in candidates:
        parsed = pd.to_datetime(value, utc=True, errors="coerce")
        if not pd.isna(parsed):
            return parsed, source
    parsed_capture = pd.to_datetime(
        record.get("timestamp"), utc=True, errors="coerce"
    )
    if not pd.isna(parsed_capture):
        return parsed_capture, "capture.timestamp"
    return None, None


def _normalized_state(value: Any) -> str | None:
    """Normalize capitalization and the observed NodeRed WAITIING typo."""
    if value in (None, ""):
        return None
    state = str(value).strip().upper()
    return "WAITING" if state == "WAITIING" else state


def _module_type(serial: str | None, fallback: str | None = None) -> str:
    """Map known machine serials to their station type without guessing unknowns."""
    serial_types = {
        "SVR3QL1089": "DRILL",
        "SVR4H73901": "HBW",
        "SVR4H77011": "AIQS",
        "SVR4H88474": "MILL",
        "SVR4H92774": "DPS",
        "CHRG0": "CHRG",
    }
    return serial_types.get(serial or "", fallback or "Unknown")


def _resource_from_topic(
    topic: str, payload: dict[str, Any]
) -> tuple[str | None, str | None, str | None]:
    """Identify resource serial, kind, and station subtype from source evidence."""
    serial = _find_scalar(payload, "serialNumber")
    if topic.startswith("fts/v1/ff/"):
        return serial or topic.split("/")[-2], "FTS", "FTS"
    if topic.startswith("module/v1/ff/"):
        serial = serial or topic.split("/")[-2]
        return serial, "Module", _module_type(serial)
    return None, None, None


def _as_unique_list(values: Iterable[Any]) -> list[Any]:
    """Flatten one level of deduplicated values while preserving source order."""
    result: list[Any] = []
    for value in values:
        candidates = value if isinstance(value, (list, tuple, set)) else [value]
        for candidate in candidates:
            if _is_missing(candidate) or candidate in result:
                continue
            result.append(candidate)
    return result


def _make_control_event(
    activity: str,
    record: dict[str, Any],
    payload: Any,
    timestamp_candidates: Iterable[tuple[str, Any]],
    *,
    resource_id: str | None = None,
    resource_kind: str | None = None,
    resource_subtype: str | None = None,
    order_id: str | None = None,
    workpiece_ids: Iterable[str] = (),
    request_id: str | None = None,
    location_id: str | None = None,
    trip_id: str | None = None,
    event_attributes: dict[str, Any] | None = None,
    object_updates: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Create one provenance-rich control observation for the OCEL builder."""
    timestamp, timestamp_source = _time_from_candidates(record, timestamp_candidates)
    if timestamp is None:
        return None
    payload_objects = list(_payload_items(payload))
    payload_object = payload_objects[0] if payload_objects else {}
    source_topic = str(record.get("topic", ""))
    capture_time = _parse_timestamp(record.get("timestamp"))
    source_line = int(record.get("_source_line", 0))
    result: dict[str, Any] = {
        "activity": activity,
        "timestamp": timestamp,
        "case_id": record.get("_recording_id"),
        "resource": resource_id,
        "source_topic": source_topic,
        "lifecycle": None,
        "order_id": order_id,
        "workpiece_id": None,
        "workpiece_type": None,
        "source_line": source_line,
        "details": json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), default=str
        ),
        "FTS_Trip_ID": trip_id,
        "origin": None,
        "destination": None,
        "route": None,
        "event_timestamp_source": timestamp_source,
        "capture_timestamp": (
            _utc_iso(capture_time) if capture_time is not None else None
        ),
        "source_sequence": source_line,
        "recording_id": record.get("_recording_id"),
        "_resource_kind": resource_kind,
        "_resource_subtype": resource_subtype,
        "_related_workpiece_ids": _as_unique_list(workpiece_ids),
        "_related_order_ids": [],
        "_request_id": request_id,
        "_location_id": location_id,
        "_trip_id": trip_id,
        "_object_updates": object_updates or {},
    }
    result.update(event_attributes or {})
    if payload_object.get("orderType") is not None:
        result.setdefault("order_type", payload_object["orderType"])
    return result


def _request_correlations(
    records: Iterable[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Match requests to orders only on a unique timestamp/type or workpiece."""
    requests: dict[str, dict[str, Any]] = {}
    for record in records:
        if record.get("topic") != "ccu/order/request":
            continue
        for item_index, payload in enumerate(_payload_items(record.get("payload"))):
            request_id = f"{record['_source_line']}:{item_index + 1}"
            timestamp = payload.get("timestamp") or payload.get("ts")
            requests[request_id] = {
                "id": request_id,
                "timestamp": str(timestamp) if timestamp else None,
                "order_type": payload.get("orderType"),
                "workpiece_type": payload.get("type"),
                "workpiece_id": _find_scalar(payload, "workpieceId"),
                "record": record,
                "payload": payload,
            }

    orders_to_requests: dict[str, str] = {}
    for record in records:
        if record.get("topic") not in {
            "ccu/order/response",
            "ccu/order/active",
            "ccu/order/completed",
        }:
            continue
        for payload in _payload_items(record.get("payload")):
            order_id = _find_scalar(payload, "orderId")
            if order_id is None:
                continue
            direct_piece_ids = set(_find_scalars(payload, "workpieceId"))
            candidates = [
                request
                for request in requests.values()
                if request["workpiece_id"]
                and request["workpiece_id"] in direct_piece_ids
                and request["order_type"] == payload.get("orderType")
                and request["workpiece_type"] == payload.get("type")
            ]
            if not candidates:
                order_timestamp = payload.get("timestamp")
                candidates = [
                    request
                    for request in requests.values()
                    if request["timestamp"]
                    and request["timestamp"] == order_timestamp
                    and request["order_type"] == payload.get("orderType")
                    and request["workpiece_type"] == payload.get("type")
                ]
            if len(candidates) == 1:
                orders_to_requests[order_id] = candidates[0]["id"]
    return requests, orders_to_requests


def _control_events(
    records: list[dict[str, Any]],
    recording_id: str,
    order_workpieces: dict[str, list[str]],
    trip_by_source_line: dict[int, str],
    filtered_module_finishes: set[tuple[int, str, str]],
    policy: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """Derive control-plane events from order, resource, FTS, and stock topics.

    The function applies a centralized event policy. Initial observations are
    object state history, while subsequent relevant changes become events.
    """
    policy = policy or EVENT_POLICY
    requests, order_requests = _request_correlations(records)
    events: list[dict[str, Any]] = []
    order_states: dict[str, str] = {}
    production_step_states: dict[tuple[str, str], str] = {}
    action_states: dict[tuple[str, str], str] = {}
    module_states: dict[str, dict[str, Any]] = {}
    resource_states: dict[str, tuple[Any, ...]] = {}
    fts_states: dict[str, dict[str, Any]] = {}
    inventory_slots: dict[str, tuple[Any, ...]] = {}
    resource_location: dict[str, str] = {}

    for record in records:
        topic = str(record.get("topic", ""))
        payload = record.get("payload")

        if topic == "ccu/order/request":
            for item_index, item in enumerate(_payload_items(payload)):
                request_id = f"{record['_source_line']}:{item_index + 1}"
                request = requests.get(request_id, {})
                piece_id = request.get("workpiece_id")
                request_timestamp = item.get("timestamp") or item.get("ts")
                event = _make_control_event(
                    "Order requested",
                    record,
                    item,
                    [
                        ("payload.timestamp", request_timestamp),
                        ("payload.ts", item.get("ts")),
                    ],
                    workpiece_ids=[piece_id] if piece_id else [],
                    request_id=request_id,
                    event_attributes={
                        "order_type": item.get("orderType"),
                        "workpiece_type": item.get("type"),
                        "request_id": request_id,
                        "requested_at": (
                            _utc_iso(_parse_timestamp(request_timestamp))
                            if _parse_timestamp(request_timestamp)
                            else None
                        ),
                    },
                    object_updates={
                        "OrderRequest": {
                            request_id: {
                                "request_id": request_id,
                                "order_type": item.get("orderType"),
                                "workpiece_type": item.get("type"),
                                "requested_at": (
                                    _utc_iso(_parse_timestamp(request_timestamp))
                                    if _parse_timestamp(request_timestamp)
                                    else None
                                ),
                            }
                        }
                    },
                )
                if event is not None:
                    events.append(event)

        elif topic in {
            "ccu/order/response",
            "ccu/order/active",
            "ccu/order/completed",
        }:
            items = list(_payload_items(payload))
            if topic == "ccu/order/active":
                all_steps = [
                    step
                    for item in items
                    for step in (item.get("productionSteps") or [])
                    if isinstance(step, dict)
                ]
                step_counts = {
                    "active_order_count": len(items),
                    "active_step_count": len(all_steps),
                    "enqueued_step_count": sum(
                        _normalized_state(step.get("state")) == "ENQUEUED"
                        for step in all_steps
                    ),
                    "in_progress_step_count": sum(
                        _normalized_state(step.get("state")) == "IN_PROGRESS"
                        for step in all_steps
                    ),
                    "finished_step_count": sum(
                        _normalized_state(step.get("state")) == "FINISHED"
                        for step in all_steps
                    ),
                    "failed_step_count": sum(
                        _normalized_state(step.get("state"))
                        in {"FAILED", "CANCELLED", "ERROR"}
                        for step in all_steps
                    ),
                }
                active_order_ids = [
                    order_id
                    for item in items
                    if (order_id := _find_scalar(item, "orderId")) is not None
                ]
                queue_event = _make_control_event(
                    "Control queue snapshot",
                    record,
                    payload,
                    [
                        ("capture.timestamp", record.get("timestamp")),
                        ("payload.timestamp", next(
                            (
                                item.get("timestamp")
                                for item in items
                                if item.get("timestamp")
                            ),
                            None,
                        )),
                    ],
                    event_attributes={
                        **step_counts,
                        "active_order_ids": active_order_ids,
                    },
                )
                if queue_event is not None:
                    queue_event["_related_order_ids"] = active_order_ids
                    queue_event["_control_queue_id"] = recording_id
                    queue_event["_object_updates"] = {
                        "ControlQueue": {recording_id: step_counts}
                    }
                    if policy["queue_snapshots"]:
                        events.append(queue_event)

            for item in items:
                order_id = _find_scalar(item, "orderId")
                if order_id is None:
                    continue
                state = _normalized_state(item.get("state"))
                workpiece_ids = list(
                    dict.fromkeys(
                        [
                            *_find_scalars(item, "workpieceId"),
                            *order_workpieces.get(order_id, []),
                        ]
                    )
                )
                request_id = order_requests.get(order_id)
                if topic == "ccu/order/completed":
                    timestamp_candidates = [
                        ("payload.stoppedAt", item.get("stoppedAt")),
                        ("capture.timestamp", record.get("timestamp")),
                        ("payload.timestamp", item.get("timestamp")),
                    ]
                elif topic == "ccu/order/active":
                    timestamp_candidates = [
                        ("capture.timestamp", record.get("timestamp")),
                        ("payload.receivedAt", item.get("receivedAt")),
                    ]
                else:
                    timestamp_candidates = [
                        ("payload.receivedAt", item.get("receivedAt")),
                        ("payload.startedAt", item.get("startedAt")),
                        ("capture.timestamp", record.get("timestamp")),
                    ]
                previous_state = order_states.get(order_id)
                if state is not None and previous_state != state:
                    order_states[order_id] = state
                    event = _make_control_event(
                        "Order control state changed",
                        record,
                        item,
                        timestamp_candidates,
                        order_id=order_id,
                        workpiece_ids=workpiece_ids,
                        request_id=request_id,
                        event_attributes={
                            "control_state": state,
                            "previous_control_state": previous_state,
                            "order_type": item.get("orderType"),
                            "workpiece_type": item.get("type"),
                            "received_at": item.get("receivedAt"),
                            "operation_started_at": item.get("startedAt"),
                            "operation_stopped_at": item.get("stoppedAt"),
                        },
                        object_updates={
                            "Order": {
                                order_id: {
                                    "order_type": item.get("orderType"),
                                    "workpiece_type": item.get("type"),
                                    "control_state": state,
                                    "started_at": item.get("startedAt"),
                                    "stopped_at": item.get("stoppedAt"),
                                }
                            }
                        },
                    )
                    if event is not None:
                        events.append(event)

                steps = item.get("productionSteps")
                if not isinstance(steps, list):
                    continue
                step_counts = {
                    "order_step_count": len(steps),
                    "enqueued_step_count": sum(
                        _normalized_state(step.get("state")) == "ENQUEUED"
                        for step in steps
                        if isinstance(step, dict)
                    ),
                    "in_progress_step_count": sum(
                        _normalized_state(step.get("state")) == "IN_PROGRESS"
                        for step in steps
                        if isinstance(step, dict)
                    ),
                    "finished_step_count": sum(
                        _normalized_state(step.get("state")) == "FINISHED"
                        for step in steps
                        if isinstance(step, dict)
                    ),
                    "failed_step_count": sum(
                        _normalized_state(step.get("state"))
                        in {"FAILED", "CANCELLED", "ERROR"}
                        for step in steps
                        if isinstance(step, dict)
                    ),
                }
                for step_index, step in enumerate(steps):
                    if not isinstance(step, dict):
                        continue
                    step_state = _normalized_state(step.get("state"))
                    step_id = _find_scalar(step, "id") or (
                        f"{step_index}:{step.get('type')}:{step.get('command')}"
                    )
                    key = (order_id, step_id)
                    previous_step_state = production_step_states.get(key)
                    if step_state is None or previous_step_state == step_state:
                        continue
                    production_step_states[key] = step_state
                    step_time_candidates = []
                    if step_state in {"FINISHED", "FAILED", "CANCELLED", "ERROR"}:
                        step_time_candidates.append(
                            ("step.stoppedAt", step.get("stoppedAt"))
                        )
                    if step_state == "IN_PROGRESS":
                        step_time_candidates.append(
                            ("step.startedAt", step.get("startedAt"))
                        )
                    if topic == "ccu/order/active":
                        step_time_candidates.append(
                            ("capture.timestamp", record.get("timestamp"))
                        )
                    else:
                        step_time_candidates.extend(timestamp_candidates)
                    resource_id = _find_scalar(step, "serialNumber")
                    resource_subtype = _module_type(
                        resource_id, step.get("moduleType")
                    )
                    event = _make_control_event(
                        "Production step state changed",
                        record,
                        step,
                        step_time_candidates,
                        resource_id=resource_id,
                        resource_kind="Module" if resource_id else None,
                        resource_subtype=resource_subtype if resource_id else None,
                        order_id=order_id,
                        workpiece_ids=workpiece_ids,
                        request_id=request_id,
                        event_attributes={
                            "controller_step_id": step_id,
                            "step_type": step.get("type"),
                            "step_state": step_state,
                            "previous_step_state": previous_step_state,
                            "command": step.get("command"),
                            "module_type": step.get("moduleType"),
                            "step_source": step.get("source"),
                            "step_target": step.get("target"),
                            "dependent_action_id": step.get("dependentActionId"),
                            "operation_started_at": step.get("startedAt"),
                            "operation_stopped_at": step.get("stoppedAt"),
                            **step_counts,
                        },
                        object_updates={
                            "Order": {
                                order_id: {
                                    **step_counts,
                                    "latest_step_state": step_state,
                                }
                            }
                        },
                    )
                    if event is not None:
                        events.append(event)

        elif topic == "ccu/pairing/state":
            for group_name, resource_kind in (("modules", "Module"), ("transports", "FTS")):
                resources = payload.get(group_name) if isinstance(payload, dict) else None
                if not isinstance(resources, list):
                    continue
                for item in resources:
                    if not isinstance(item, dict):
                        continue
                    resource_id = _find_scalar(item, "serialNumber")
                    if resource_id is None:
                        continue
                    subtype = (
                        str(item.get("subType") or _module_type(resource_id))
                        if resource_kind == "Module"
                        else "FTS"
                    )
                    location = item.get("lastNodeId")
                    if location:
                        resource_location[resource_id] = str(location)
                    state_values = (
                        item.get("connected"),
                        item.get("available"),
                        item.get("assigned"),
                        item.get("charging"),
                    )
                    if resource_states.get(resource_id) == state_values:
                        continue
                    previous = resource_states.get(resource_id)
                    resource_states[resource_id] = state_values
                    attr = {
                        "connected": item.get("connected"),
                        "available_state": item.get("available"),
                        "assigned": item.get("assigned"),
                        "charging": item.get("charging"),
                        "battery_percentage": item.get("batteryPercentage"),
                        "battery_voltage": item.get("batteryVoltage"),
                        "last_node_id": location,
                        "last_seen": item.get("lastSeen"),
                        "paired_since": item.get("pairedSince"),
                    }
                    event = _make_control_event(
                        "Resource state changed",
                        record,
                        item,
                        [
                            ("capture.timestamp", record.get("timestamp")),
                            ("payload.timestamp", item.get("timestamp")),
                        ],
                        resource_id=resource_id,
                        resource_kind=resource_kind,
                        resource_subtype=subtype,
                        event_attributes={
                            "state_category": "availability",
                            "connected": item.get("connected"),
                            "available_state": item.get("available"),
                            "assigned": item.get("assigned"),
                            "charging": item.get("charging"),
                            "battery_percentage": item.get("batteryPercentage"),
                            "battery_voltage": item.get("batteryVoltage"),
                            "previous_available_state": (
                                previous[1] if previous is not None else None
                            ),
                            "previous_connected": (
                                previous[0] if previous is not None else None
                            ),
                            "last_seen": item.get("lastSeen"),
                            "paired_since": item.get("pairedSince"),
                        },
                        object_updates={"Resource": {resource_id: attr}},
                    )
                    if event is not None and (
                        previous is not None
                        or policy["emit_initial_state_events"]
                    ):
                        events.append(event)

        elif topic.endswith("/connection"):
            resource_id, kind, subtype = _resource_from_topic(topic, payload or {})
            if resource_id is None or not isinstance(payload, dict):
                continue
            state = _normalized_state(payload.get("connectionState"))
            key = f"connection:{kind}:{resource_id}"
            previous = resource_states.get(key)
            if state is not None and (previous is None or previous[0] != state):
                resource_states[key] = (state,)
                event = _make_control_event(
                    "Resource state changed",
                    record,
                    payload,
                    [
                        ("payload.timestamp", payload.get("timestamp")),
                        ("capture.timestamp", record.get("timestamp")),
                    ],
                    resource_id=resource_id,
                    resource_kind=kind,
                    resource_subtype=subtype,
                    event_attributes={
                        "state_category": "connection",
                        "connection_state": state,
                        "previous_connection_state": (
                            previous[0] if previous is not None else None
                        ),
                    },
                    object_updates={
                        "Resource": {resource_id: {"connection_state": state}}
                    },
                )
                if event is not None and (
                    previous is not None
                    or policy["emit_initial_state_events"]
                ):
                    events.append(event)

        elif topic.endswith("/state") and topic.startswith("fts/v1/ff/"):
            resource_id, kind, subtype = _resource_from_topic(topic, payload or {})
            if resource_id is None or not isinstance(payload, dict):
                continue
            battery = payload.get("batteryState")
            battery = battery if isinstance(battery, dict) else {}
            loads = payload.get("load")
            loads = loads if isinstance(loads, list) else []
            load_ids = [
                identifier
                for load in loads
                if isinstance(load, dict)
                and (identifier := _find_scalar(load, "loadId")) is not None
            ]
            errors = payload.get("errors")
            errors = errors if isinstance(errors, list) else []
            state = {
                "driving": payload.get("driving"),
                "waiting_for_load_handling": payload.get("waitingForLoadHandling"),
                "paused": payload.get("paused"),
                "charging": battery.get("charging"),
                "load_ids": tuple(load_ids),
                "last_node_id": payload.get("lastNodeId"),
                "error_signature": json.dumps(
                    errors, ensure_ascii=False, sort_keys=True, default=str
                ),
            }
            previous = fts_states.get(resource_id)
            changed_fields = [
                key
                for key, value in state.items()
                if previous is None or previous.get(key) != value
            ]
            if changed_fields:
                fts_states[resource_id] = state
                primary_action = payload.get("actionState")
                primary_action = (
                    primary_action if isinstance(primary_action, dict) else {}
                )
                order_id = _find_scalar(payload, "orderId")
                row_trip_id = trip_by_source_line.get(
                    int(record.get("_source_line", 0))
                )
                update = {
                    "driving": state["driving"],
                    "waiting_for_load_handling": state[
                        "waiting_for_load_handling"
                    ],
                    "paused": state["paused"],
                    "charging": state["charging"],
                    "load_count": len(load_ids),
                    "load_ids": load_ids,
                    "last_node_id": state["last_node_id"],
                    "error_count": len(errors),
                    "error_details": errors,
                    "battery_percentage": battery.get("percentage"),
                    "battery_voltage": battery.get("currentVoltage"),
                }
                event = _make_control_event(
                    "FTS state changed",
                    record,
                    payload,
                    [
                        ("payload.timestamp", payload.get("timestamp")),
                        ("payload.ts", payload.get("ts")),
                    ],
                    resource_id=resource_id,
                    resource_kind=kind,
                    resource_subtype=subtype,
                    order_id=order_id,
                    workpiece_ids=load_ids,
                    trip_id=row_trip_id,
                    event_attributes={
                        **update,
                        "state_category": "fts_control",
                        "changed_fields": changed_fields,
                        "controller_action": primary_action.get("command"),
                        "controller_action_state": _normalized_state(
                            primary_action.get("state")
                        ),
                        "order_update_id": payload.get("orderUpdateId"),
                    },
                    object_updates={"Resource": {resource_id: update}},
                )
                if event is not None and (
                    previous is not None
                    or policy["emit_initial_state_events"]
                ):
                    events.append(event)

            actions = payload.get("actionStates", payload.get("actionState", []))
            actions = [actions] if isinstance(actions, dict) else actions
            if isinstance(actions, list):
                for action in actions:
                    if not isinstance(action, dict):
                        continue
                    action_state = _normalized_state(action.get("state"))
                    command = str(action.get("command") or "UNKNOWN")
                    action_id = _find_scalar(action, "id") or (
                        f"{_find_scalar(payload, 'orderId')}:{command}"
                    )
                    key = (resource_id, action_id)
                    previous_state = action_states.get(key)
                    if action_state is None or previous_state == action_state:
                        continue
                    action_states[key] = action_state
                    event = _make_control_event(
                        "Resource action changed",
                        record,
                        action,
                        [
                            ("action.timestamp", action.get("timestamp")),
                            ("payload.timestamp", payload.get("timestamp")),
                        ],
                        resource_id=resource_id,
                        resource_kind=kind,
                        resource_subtype=subtype,
                        order_id=_find_scalar(payload, "orderId"),
                        workpiece_ids=load_ids,
                        trip_id=trip_by_source_line.get(
                            int(record.get("_source_line", 0))
                        ),
                        event_attributes={
                            "action_category": "fts",
                            "controller_action": command,
                            "controller_action_id": action_id,
                            "controller_action_state": action_state,
                            "previous_action_state": previous_state,
                            "order_update_id": payload.get("orderUpdateId"),
                        },
                    )
                    if event is not None:
                        events.append(event)

        elif topic.startswith("module/v1/ff/") and topic.endswith("/state"):
            if not isinstance(payload, dict):
                continue
            resource_id, kind, subtype = _resource_from_topic(topic, payload)
            if resource_id is None:
                continue
            module_errors = payload.get("errors")
            module_errors = module_errors if isinstance(module_errors, list) else []
            module_state = {
                "paused": payload.get("paused"),
                "operating_mode": payload.get("operatingMode"),
                "error_signature": json.dumps(
                    module_errors,
                    ensure_ascii=False,
                    sort_keys=True,
                    default=str,
                ),
            }
            previous_module_state = module_states.get(resource_id)
            changed_module_fields = [
                key
                for key, value in module_state.items()
                if previous_module_state is None
                or previous_module_state.get(key) != value
            ]
            if changed_module_fields:
                module_states[resource_id] = module_state
                module_update = {
                    "paused": module_state["paused"],
                    "operating_mode": module_state["operating_mode"],
                    "error_count": len(module_errors),
                    "error_details": module_errors,
                }
                module_event = _make_control_event(
                    "Resource state changed",
                    record,
                    payload,
                    [
                        ("payload.timestamp", payload.get("timestamp")),
                        ("payload.ts", payload.get("ts")),
                    ],
                    resource_id=resource_id,
                    resource_kind=kind,
                    resource_subtype=subtype,
                    order_id=_find_scalar(payload, "orderId"),
                    event_attributes={
                        **module_update,
                        "state_category": "module_control",
                        "changed_fields": changed_module_fields,
                        "order_update_id": payload.get("orderUpdateId"),
                    },
                    object_updates={"Resource": {resource_id: module_update}},
                )
                if module_event is not None and (
                    previous_module_state is not None
                    or policy["emit_initial_state_events"]
                ):
                    events.append(module_event)

            actions = payload.get("actionStates", payload.get("actionState", []))
            actions = [actions] if isinstance(actions, dict) else actions
            if not isinstance(actions, list):
                continue
            for action in actions:
                if not isinstance(action, dict):
                    continue
                action_state = _normalized_state(action.get("state"))
                command = str(action.get("command") or "UNKNOWN")
                action_id = _find_scalar(action, "id") or (
                    f"{_find_scalar(payload, 'orderId')}:{command}"
                )
                key = (resource_id, action_id)
                previous_state = action_states.get(key)
                if action_state is None or previous_state == action_state:
                    continue
                action_states[key] = action_state
                piece_id = (
                    _find_scalar(action, "workpieceId")
                    or _find_scalar(payload, "workpieceId")
                )
                source_line = int(record.get("_source_line", 0))
                if action_state == "FINISHED" and (
                    source_line,
                    resource_id,
                    command,
                ) in filtered_module_finishes:
                    continue
                event = _make_control_event(
                    "Resource action changed",
                    record,
                    action,
                    [
                        ("action.timestamp", action.get("timestamp")),
                        ("payload.timestamp", payload.get("timestamp")),
                        ("payload.ts", payload.get("ts")),
                    ],
                    resource_id=resource_id,
                    resource_kind=kind,
                    resource_subtype=subtype,
                    order_id=_find_scalar(payload, "orderId"),
                    workpiece_ids=[piece_id] if piece_id else [],
                    event_attributes={
                        "action_category": "module",
                        "controller_action": command,
                        "controller_action_id": action_id,
                        "controller_action_state": action_state,
                        "previous_action_state": previous_state,
                        "action_result": action.get("result"),
                        "order_update_id": payload.get("orderUpdateId"),
                    },
                )
                if event is not None:
                    events.append(event)

        elif topic == "ccu/state/stock" and isinstance(payload, dict):
            stock_items = payload.get("stockItems")
            if not isinstance(stock_items, list):
                continue
            timestamp, timestamp_source = _time_from_candidates(
                record,
                [
                    ("payload.ts", payload.get("ts")),
                    ("payload.timestamp", payload.get("timestamp")),
                ],
            )
            if timestamp is None:
                continue
            slot_rows: list[tuple[str, dict[str, Any], str | None, str | None]] = []
            for item in stock_items:
                if not isinstance(item, dict):
                    continue
                slot = item.get("location")
                warehouse = item.get("hbw")
                if slot in (None, "") or warehouse in (None, ""):
                    continue
                workpiece = item.get("workpiece")
                workpiece = workpiece if isinstance(workpiece, dict) else {}
                piece_id = workpiece.get("id")
                piece_id = str(piece_id) if piece_id not in (None, "") else None
                slot_id = f"{warehouse}:{slot}"
                slot_rows.append((slot_id, item, piece_id, str(warehouse)))

            occupied = sum(piece_id is not None for _, _, piece_id, _ in slot_rows)
            unique_piece_ids = list(
                dict.fromkeys(
                    piece_id
                    for _, _, piece_id, _ in slot_rows
                    if piece_id is not None
                )
            )
            warehouse_ids = list(dict.fromkeys(row[3] for row in slot_rows))
            location_ids = [row[0] for row in slot_rows]
            warehouse_resources = [
                {
                    "resource_id": warehouse,
                    "kind": "Module",
                    "subtype": _module_type(warehouse, "HBW"),
                }
                for warehouse in warehouse_ids
            ]
            event = _make_control_event(
                "Inventory snapshot observed",
                record,
                payload,
                [
                    ("payload.ts", payload.get("ts")),
                    ("capture.timestamp", record.get("timestamp")),
                ],
                event_attributes={
                    "total_storage_slots": len(slot_rows),
                    "occupied_storage_slots": occupied,
                    "storage_occupancy_ratio": (
                        occupied / len(slot_rows) if slot_rows else None
                    ),
                    "observed_workpiece_ids": unique_piece_ids,
                },
                object_updates={},
            )
            if event is not None:
                event["_related_workpiece_ids"] = unique_piece_ids
                event["_related_location_ids"] = location_ids
                event["_related_resources"] = warehouse_resources
                event["_inventory_id"] = recording_id
                if policy["inventory_snapshots"]:
                    events.append(event)

            for slot_id, item, piece_id, warehouse in slot_rows:
                workpiece = item.get("workpiece")
                workpiece = workpiece if isinstance(workpiece, dict) else {}
                signature = (
                    piece_id,
                    workpiece.get("type"),
                    workpiece.get("state"),
                )
                previous = inventory_slots.get(slot_id)
                if previous == signature:
                    continue
                inventory_slots[slot_id] = signature
                slot_state = "OCCUPIED" if piece_id else "EMPTY"
                event = _make_control_event(
                    "Storage slot state changed",
                    record,
                    item,
                    [
                        ("payload.ts", payload.get("ts")),
                        ("capture.timestamp", record.get("timestamp")),
                    ],
                    resource_id=warehouse,
                    resource_kind="Module",
                    resource_subtype=_module_type(warehouse, "HBW"),
                    workpiece_ids=[piece_id] if piece_id else [],
                    location_id=slot_id,
                    event_attributes={
                        "slot_id": str(item.get("location")),
                        "warehouse_serial": warehouse,
                        "slot_state": slot_state,
                        "workpiece_id": piece_id,
                        "workpiece_type": workpiece.get("type"),
                        "inventory_state": workpiece.get("state"),
                        "previous_workpiece_id": previous[0] if previous else None,
                    },
                    object_updates={
                        "Location": {
                            slot_id: {
                                "slot_id": str(item.get("location")),
                                "warehouse_serial": warehouse,
                                "occupied": bool(piece_id),
                                "workpiece_id": piece_id or "",
                                "inventory_state": workpiece.get("state"),
                            }
                        },
                        "Workpiece": (
                            {
                                **(
                                    {
                                        str(previous[0]): {
                                            "inventory_location": ""
                                        }
                                    }
                                    if previous
                                    and previous[0]
                                    and previous[0] != piece_id
                                    else {}
                                ),
                                **{
                                    piece_id: {
                                        "inventory_location": slot_id,
                                        "inventory_state": workpiece.get("state"),
                                        "workpiece_type": workpiece.get("type"),
                                    }
                                },
                            }
                            if piece_id
                            else (
                                {
                                    str(previous[0]): {
                                        "inventory_location": ""
                                    }
                                }
                                if previous and previous[0]
                                else {}
                            )
                        ),
                        "Resource": {
                            warehouse: {"station_type": _module_type(warehouse, "HBW")}
                        },
                    },
                )
                if event is not None and (
                    previous is not None
                    or policy["emit_initial_state_events"]
                ):
                    events.append(event)

    return events


def _build_ocel_legacy(event_log: pd.DataFrame) -> dict[str, Any]:
    """Transform the filtered DataFrame to the OCEL 2.0 JSON exchange structure.

    The OCEL JSON format uses four collections: eventTypes, events,
    objectTypes, and objects. Event-to-object and object-to-object relations
    use explicit qualifiers. Object attributes are timestamped, allowing
    observations of attribute changes to be represented without inventing
    intermediate process events.
    """
    events: list[dict[str, Any]] = []
    objects: dict[str, dict[str, Any]] = {}
    event_type_attributes: dict[str, dict[str, str]] = {}
    object_type_attributes: dict[str, dict[str, str]] = {
        name: {} for name in OBJECT_TYPE_NAMES
    }

    def get_object(
        object_type: str, identifier: Any, timestamp: str
    ) -> dict[str, Any]:
        """Create an object once and retain its stable OCEL identifier."""
        oid = _object_id(object_type, identifier)
        if oid not in objects:
            objects[oid] = {
                "id": oid,
                "type": object_type,
                "attributes": [],
                "relationships": [],
                "_attribute_values": {},
                "_relationship_keys": set(),
            }
        return objects[oid]

    def add_object_attribute(
        obj: dict[str, Any], name: str, value: Any, timestamp: str
    ) -> None:
        """Record a value only when first observed or when it changes."""
        if _is_missing(value):
            return
        normalized = _json_safe(value)
        value_type = _ocel_type(normalized)
        type_attributes = object_type_attributes[obj["type"]]
        type_attributes[name] = _merge_type(type_attributes.get(name), value_type)
        previous = obj["_attribute_values"].get(name)
        if previous == normalized:
            return
        obj["attributes"].append(
            {"name": name, "time": timestamp, "value": normalized}
        )
        obj["_attribute_values"][name] = normalized

    def add_object_relationship(
        source: dict[str, Any], target: dict[str, Any], qualifier: str
    ) -> None:
        """Add a directed, qualified object-to-object relationship once."""
        key = (target["id"], qualifier)
        if key in source["_relationship_keys"]:
            return
        source["_relationship_keys"].add(key)
        source["relationships"].append(
            {"objectId": target["id"], "qualifier": qualifier}
        )

    for event_number, event in enumerate(
        event_log.to_dict(orient="records"), start=1
    ):
        # The filtered-log builder already rejects events without a usable time.
        timestamp = _utc_iso(event["timestamp"])
        event_id = f"event:{event_number:08d}"
        activity = str(event["activity"])
        event_attributes: list[dict[str, Any]] = []
        event_attribute_types = event_type_attributes.setdefault(activity, {})
        event_relationships: list[dict[str, str]] = []
        event_relationship_keys: set[tuple[str, str]] = set()

        def link(obj: dict[str, Any], qualifier: str) -> None:
            """Attach an event to an object using its semantic relationship role."""
            key = (obj["id"], qualifier)
            if key not in event_relationship_keys:
                event_relationship_keys.add(key)
                event_relationships.append(
                    {"objectId": obj["id"], "qualifier": qualifier}
                )

        # Preserve every filtered-log column except its XES-only trace key. The
        # case name remains an ordinary attribute for traceability in OCEL.
        attribute_values = {
            "source_case_id": event.get("case_id"),
            **{
                key: value
                for key, value in event.items()
                if key not in {"case_id", "activity", "timestamp"}
            },
        }
        for name, value in attribute_values.items():
            if _is_missing(value):
                continue
            value_type = _add_typed_attribute(event_attributes, name, value)
            event_attribute_types[name] = _merge_type(
                event_attribute_types.get(name), value_type
            )

        workpiece: dict[str, Any] | None = None
        workpiece_id = event.get("workpiece_id")
        if not _is_missing(workpiece_id):
            workpiece = get_object("Workpiece", workpiece_id, timestamp)
            add_object_attribute(workpiece, "workpiece_id", str(workpiece_id), timestamp)
            add_object_attribute(
                workpiece, "workpiece_type", event.get("workpiece_type"), timestamp
            )
            link(workpiece, "workpiece")

        order: dict[str, Any] | None = None
        order_id = event.get("order_id")
        if not _is_missing(order_id):
            order = get_object("Order", order_id, timestamp)
            add_object_attribute(order, "order_id", str(order_id), timestamp)
            link(order, "order")
            if workpiece is not None:
                add_object_relationship(order, workpiece, "concerns_workpiece")
                add_object_relationship(workpiece, order, "associated_order")

        resource: dict[str, Any] | None = None
        resource_id = event.get("resource")
        if not _is_missing(resource_id):
            resource_type = (
                "FTS"
                if str(event.get("source_topic", "")).startswith("fts/v1/ff/")
                else "Module"
            )
            resource = get_object("Resource", resource_id, timestamp)
            add_object_attribute(resource, "serial_number", str(resource_id), timestamp)
            add_object_attribute(resource, "resource_type", resource_type, timestamp)
            link(resource, "performer")

        trip: dict[str, Any] | None = None
        trip_id = event.get("FTS_Trip_ID")
        if not _is_missing(trip_id):
            trip = get_object("TransportTrip", trip_id, timestamp)
            add_object_attribute(trip, "trip_id", str(trip_id), timestamp)
            add_object_attribute(trip, "origin", event.get("origin"), timestamp)
            add_object_attribute(trip, "destination", event.get("destination"), timestamp)
            route = event.get("route")
            if not _is_missing(route):
                add_object_attribute(trip, "route", route, timestamp)
            link(trip, "transport_trip")
            if workpiece is not None:
                add_object_relationship(trip, workpiece, "transports")
            if resource is not None:
                add_object_relationship(trip, resource, "operated_by")

        origin_object: dict[str, Any] | None = None
        destination_object: dict[str, Any] | None = None
        origin = event.get("origin")
        destination = event.get("destination")
        if not _is_missing(origin):
            origin_object = get_object("Location", origin, timestamp)
            add_object_attribute(origin_object, "label", str(origin), timestamp)
            link(origin_object, "origin")
        if not _is_missing(destination):
            destination_object = get_object("Location", destination, timestamp)
            add_object_attribute(destination_object, "label", str(destination), timestamp)
            link(destination_object, "destination")
        if trip is not None:
            if origin_object is not None:
                add_object_relationship(trip, origin_object, "origin")
            if destination_object is not None:
                add_object_relationship(trip, destination_object, "destination")

        # A destination is a directly reconstructed transport observation; record
        # it as a timestamped workpiece attribute only on the arrival event.
        if (
            workpiece is not None
            and str(activity).startswith("Transport arrived ")
            and destination is not None
        ):
            add_object_attribute(
                workpiece, "last_transport_destination", str(destination), timestamp
            )

        events.append(
            {
                "id": event_id,
                "type": activity,
                "time": timestamp,
                "attributes": event_attributes,
                "relationships": event_relationships,
            }
        )

    # Strip builder-only indexes so the serialized objects contain only standard
    # OCEL fields. Relationship lists are explicitly sorted for reproducibility.
    serialized_objects: list[dict[str, Any]] = []
    for obj in objects.values():
        serialized_objects.append(
            {
                "id": obj["id"],
                "type": obj["type"],
                "attributes": obj["attributes"],
                "relationships": obj["relationships"],
            }
        )

    # A single OCEL attribute declaration applies to every value of that
    # attribute within its type. If source records supplied heterogeneous
    # scalar types, _merge_type declares the attribute as a string; normalize
    # all corresponding values to strings so the declaration remains truthful.
    for event in events:
        declarations = event_type_attributes[event["type"]]
        for attribute in event["attributes"]:
            if declarations[attribute["name"]] == "string" and not isinstance(
                attribute["value"], str
            ):
                attribute["value"] = json.dumps(
                    attribute["value"], ensure_ascii=False, separators=(",", ":")
                )
    for obj in serialized_objects:
        declarations = object_type_attributes[obj["type"]]
        for attribute in obj["attributes"]:
            if declarations[attribute["name"]] == "string" and not isinstance(
                attribute["value"], str
            ):
                attribute["value"] = json.dumps(
                    attribute["value"], ensure_ascii=False, separators=(",", ":")
                )

    event_types = [
        {
            "name": name,
            "attributes": [
                {"name": attr_name, "type": attr_type}
                for attr_name, attr_type in sorted(attributes.items())
            ],
        }
        for name, attributes in sorted(event_type_attributes.items())
    ]
    object_types = [
        {
            "name": name,
            "attributes": [
                {"name": attr_name, "type": attr_type}
                for attr_name, attr_type in sorted(
                    object_type_attributes[name].items()
                )
            ],
        }
        for name in OBJECT_TYPE_NAMES
        if object_type_attributes[name]
    ]
    return {
        "eventTypes": event_types,
        "events": events,
        "objectTypes": object_types,
        "objects": serialized_objects,
    }


def _flatten_source_values(value: Any) -> list[Any]:
    """Flatten provenance arrays without changing scalar values."""
    if isinstance(value, (list, tuple, set)):
        return [
            item
            for child in value
            for item in _flatten_source_values(child)
        ]
    return [value]


def _coalesce_trip_events(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Represent a shared physical trip transition once, with many workpieces."""
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    ungrouped: list[dict[str, Any]] = []
    for row in rows:
        trip_id = row.get("FTS_Trip_ID")
        if _is_missing(trip_id):
            ungrouped.append(row)
            continue
        key = (
            str(trip_id),
            str(row.get("activity")),
            _utc_iso(row.get("timestamp")),
            str(row.get("resource")),
            str(row.get("lifecycle")),
            str(row.get("origin")),
            str(row.get("destination")),
        )
        grouped.setdefault(key, []).append(row)

    for grouped_rows in grouped.values():
        row = dict(grouped_rows[0])
        piece_ids = _as_unique_list(
            piece_id
            for candidate in grouped_rows
            for piece_id in [
                candidate.get("workpiece_id"),
                *candidate.get("_related_workpiece_ids", []),
            ]
        )
        piece_types = _as_unique_list(
            candidate.get("workpiece_type") for candidate in grouped_rows
        )
        row["_related_workpiece_ids"] = piece_ids
        if len(grouped_rows) > 1:
            if len(piece_ids) == 1:
                row["workpiece_id"] = piece_ids[0]
                row["workpiece_type"] = piece_types[0] if piece_types else None
            else:
                row["workpiece_id"] = None
                row["workpiece_type"] = None
                row["workpiece_ids"] = piece_ids
                if piece_types:
                    row["workpiece_types"] = piece_types
            for column in ("source_line", "source_topic", "details"):
                values = _as_unique_list(
                    candidate.get(column) for candidate in grouped_rows
                )
                if len(values) > 1:
                    row[column] = values
        ungrouped.append(row)
    return ungrouped


def _source_provenance(
    event: dict[str, Any], source_records: dict[int, dict[str, Any]]
) -> dict[str, Any]:
    """Recover timestamp source and original capture time/sequence."""
    lines = [
        int(value)
        for value in _flatten_source_values(event.get("source_line"))
        if str(value).isdigit() and int(value) in source_records
    ]
    source_line = min(lines) if lines else None
    record = source_records.get(source_line, {})
    payloads = list(_payload_items(record.get("payload")))
    payload = payloads[0] if payloads else {}
    detail = event.get("details")
    try:
        action = json.loads(detail) if isinstance(detail, str) else detail
    except json.JSONDecodeError:
        action = None
    candidates: list[tuple[str, Any]] = []
    if isinstance(action, dict) and action.get("command"):
        candidates.append(("action.timestamp", action.get("timestamp")))
    elif record.get("topic", "").startswith("module/v1/ff/"):
        raw_actions = payload.get("action")
        if isinstance(raw_actions, dict):
            candidates.append(("action.timestamp", raw_actions.get("timestamp")))
        raw_actions = payload.get("actionStates", payload.get("actionState"))
        if isinstance(raw_actions, dict):
            raw_actions = [raw_actions]
        if isinstance(raw_actions, list):
            candidates.extend(
                ("action.timestamp", raw_action.get("timestamp"))
                for raw_action in raw_actions
                if isinstance(raw_action, dict)
                and raw_action.get("command")
            )
    candidates.extend(
        [
            ("payload.timestamp", payload.get("timestamp")),
            ("payload.ts", payload.get("ts")),
            ("capture.timestamp", record.get("timestamp")),
        ]
    )
    event_time = _utc_iso(event["timestamp"])
    timestamp_source = "filtered_event.timestamp"
    for name, value in candidates:
        parsed = _parse_timestamp(value)
        if parsed is not None and _utc_iso(parsed) == event_time:
            timestamp_source = name
            break
    capture = _parse_timestamp(record.get("timestamp"))
    return {
        "event_timestamp_source": timestamp_source,
        "capture_timestamp": _utc_iso(capture) if capture else None,
        "source_sequence": source_line,
    }


def _validate_ocel(ocel: dict[str, Any]) -> None:
    """Reject dangling references, missing links, and invalid declared types."""
    objects_by_id = {obj["id"]: obj for obj in ocel["objects"]}
    event_schemas = {
        item["name"]: {attr["name"]: attr["type"] for attr in item["attributes"]}
        for item in ocel["eventTypes"]
    }
    object_schemas = {
        item["name"]: {attr["name"]: attr["type"] for attr in item["attributes"]}
        for item in ocel["objectTypes"]
    }
    problems: list[str] = []

    def value_matches(value: Any, declared_type: str) -> bool:
        if declared_type == "string":
            return isinstance(value, str)
        if declared_type == "boolean":
            return isinstance(value, bool)
        if declared_type == "integer":
            return isinstance(value, int) and not isinstance(value, bool)
        if declared_type == "float":
            return isinstance(value, float)
        if declared_type == "time":
            return isinstance(value, str) and _parse_timestamp(value) is not None
        return False

    event_ids: set[str] = set()
    for event in ocel["events"]:
        if event["id"] in event_ids:
            problems.append(f"duplicate event id: {event['id']}")
        event_ids.add(event["id"])
        schema = event_schemas.get(event["type"])
        if schema is None:
            problems.append(f"undeclared event type: {event['type']}")
            schema = {}
        if _parse_timestamp(event["time"]) is None:
            problems.append(f"invalid event timestamp: {event['id']}")
        if not event["relationships"]:
            problems.append(f"event has no object relationship: {event['id']}")
        for relation in event["relationships"]:
            if relation.get("objectId") not in objects_by_id:
                problems.append(f"dangling event relationship: {event['id']}")
            if not relation.get("qualifier"):
                problems.append(f"event relationship has no qualifier: {event['id']}")
        for attr in event["attributes"]:
            attr_type = schema.get(attr["name"])
            if attr_type is None or not value_matches(attr["value"], attr_type):
                problems.append(f"invalid event attribute: {event['id']}:{attr['name']}")

    object_ids: set[str] = set()
    for obj in ocel["objects"]:
        if obj["id"] in object_ids:
            problems.append(f"duplicate object id: {obj['id']}")
        object_ids.add(obj["id"])
        schema = object_schemas.get(obj["type"])
        if schema is None:
            problems.append(f"undeclared object type: {obj['type']}")
            schema = {}
        for relation in obj["relationships"]:
            if relation.get("objectId") not in objects_by_id:
                problems.append(f"dangling object relationship: {obj['id']}")
            if not relation.get("qualifier"):
                problems.append(f"object relationship has no qualifier: {obj['id']}")
        for attr in obj["attributes"]:
            attr_type = schema.get(attr["name"])
            if _parse_timestamp(attr.get("time")) is None:
                problems.append(f"invalid object attribute timestamp: {obj['id']}")
            if attr_type is None or not value_matches(attr["value"], attr_type):
                problems.append(f"invalid object attribute: {obj['id']}:{attr['name']}")

    if problems:
        more = len(problems) - 10
        suffix = f"; and {more} more" if more > 0 else ""
        raise ValueError("OCEL validation failed: " + "; ".join(problems[:10]) + suffix)


def build_ocel(
    event_log: pd.DataFrame,
    recording_id: str = "recording",
    raw_records: list[dict[str, Any]] | None = None,
    control_events: list[dict[str, Any]] | None = None,
    order_workpieces: dict[str, list[str]] | None = None,
    source_name: str | None = None,
) -> dict[str, Any]:
    """Build validated OCEL JSON with namespaced IDs and control-event support."""
    raw_records = raw_records or []
    control_events = control_events or []
    order_workpieces = order_workpieces or {}
    source_records = {
        int(record["_source_line"]): record
        for record in raw_records
        if record.get("_source_line") is not None
    }
    rows = event_log.to_dict(orient="records")
    for row in rows:
        row.update(_source_provenance(row, source_records))
        topics = [
            str(topic) for topic in _flatten_source_values(row.get("source_topic"))
        ]
        resource_kinds = {
            "FTS"
            if topic.startswith("fts/v1/ff/")
            else "Module"
            if topic.startswith("module/v1/ff/")
            else None
            for topic in topics
        } - {None}
        if not _is_missing(row.get("resource")) and len(resource_kinds) != 1:
            raise ValueError(
                f"Cannot classify resource {row.get('resource')!r} from "
                f"source topics {topics!r}."
            )
        row["_resource_kind"] = next(iter(resource_kinds), None)
        row["_resource_subtype"] = (
            "FTS"
            if row["_resource_kind"] == "FTS"
            else _module_type(str(row.get("resource", "")))
        )
        row["_related_workpiece_ids"] = (
            [] if _is_missing(row.get("workpiece_id")) else [row["workpiece_id"]]
        )
        row["_related_order_ids"] = []
        row["_related_location_ids"] = []
        row["_related_resources"] = []
        row["_request_id"] = None
        row["_location_id"] = None
        row["_inventory_id"] = None
        row["_trip_id"] = row.get("FTS_Trip_ID")
        row["_object_updates"] = {}
    rows = _coalesce_trip_events(rows) + control_events

    def sort_key(indexed_row: tuple[int, dict[str, Any]]) -> tuple[Any, ...]:
        index, row = indexed_row
        timestamp = _parse_timestamp(row.get("timestamp"))
        sequence_values = [
            int(value)
            for value in _flatten_source_values(row.get("source_sequence"))
            if str(value).isdigit()
        ]
        return (
            timestamp is None,
            timestamp or datetime.max.replace(tzinfo=timezone.utc),
            min(sequence_values) if sequence_values else index,
            index,
        )

    rows = [row for _, row in sorted(enumerate(rows), key=sort_key)]
    objects: dict[str, dict[str, Any]] = {}
    events: list[dict[str, Any]] = []
    event_schemas: dict[str, dict[str, str]] = {}
    object_schemas: dict[str, dict[str, str]] = {
        type_name: {} for type_name in OBJECT_TYPE_NAMES
    }
    recording_object_id = _object_id("Recording", recording_id, recording_id)

    def get_object(
        object_type: str,
        identifier: Any,
        timestamp: str,
        resource_subtype: str | None = None,
    ) -> dict[str, Any]:
        """Create/reuse a run-local or factory-global object."""
        object_id = _object_id(
            object_type,
            identifier,
            recording_id,
            resource_subtype=resource_subtype,
        )
        if object_id not in objects:
            objects[object_id] = {
                "id": object_id,
                "type": object_type,
                "attributes": [],
                "relationships": [],
                "_attribute_values": {},
                "_relationship_keys": set(),
            }
        return objects[object_id]

    def add_object_attribute(
        obj: dict[str, Any], name: str, value: Any, timestamp: str
    ) -> None:
        """Record timestamped object attribute changes only."""
        if _is_missing(value):
            return
        normalized = _json_safe(value)
        if name in TEMPORAL_ATTRIBUTE_NAMES:
            parsed = _parse_timestamp(normalized)
            if parsed is not None:
                normalized = _utc_iso(parsed)
        attr_type = _ocel_type(normalized, name)
        schema = object_schemas[obj["type"]]
        schema[name] = _merge_type(schema.get(name), attr_type)
        if obj["_attribute_values"].get(name) == normalized:
            return
        obj["attributes"].append(
            {"name": name, "time": timestamp, "value": normalized}
        )
        obj["_attribute_values"][name] = normalized

    def add_object_relationship(
        source: dict[str, Any], target: dict[str, Any], qualifier: str
    ) -> None:
        """Add a directed, qualified object relationship exactly once."""
        key = (target["id"], qualifier)
        if key not in source["_relationship_keys"]:
            source["_relationship_keys"].add(key)
            source["relationships"].append(
                {"objectId": target["id"], "qualifier": qualifier}
            )

    def link(
        event_relations: list[dict[str, str]],
        keys: set[tuple[str, str]],
        obj: dict[str, Any],
        qualifier: str,
    ) -> None:
        key = (obj["id"], qualifier)
        if key not in keys:
            keys.add(key)
            event_relations.append(
                {"objectId": obj["id"], "qualifier": qualifier}
            )

    capture_times = [
        parsed
        for parsed in (
            _parse_timestamp(record.get("timestamp")) for record in raw_records
        )
        if parsed is not None
    ]
    window_start = min(capture_times) if capture_times else None
    window_end = max(capture_times) if capture_times else None
    if rows or raw_records:
        reference_time = _utc_iso(
            window_end or datetime(1970, 1, 1, tzinfo=timezone.utc)
        )
        recording = get_object("Recording", recording_id, reference_time)
        for name, value in {
            "recording_id": recording_id,
            "source_file": source_name,
            "source_record_count": len(raw_records),
            "observation_start": _utc_iso(window_start) if window_start else None,
            "observation_end": _utc_iso(window_end) if window_end else None,
        }.items():
            add_object_attribute(recording, name, value, reference_time)

    base_attribute_names = {
        "activity",
        "timestamp",
        "case_id",
        "workpiece_id",
        "FTS_Trip_ID",
        "route",
    }
    internal_names = {
        "_resource_kind",
        "_resource_subtype",
        "_related_workpiece_ids",
        "_related_order_ids",
        "_related_location_ids",
        "_related_resources",
        "_request_id",
        "_location_id",
        "_trip_id",
        "_control_queue_id",
        "_object_updates",
    }
    for event_number, row in enumerate(rows, start=1):
        if _is_missing(row.get("timestamp")):
            raise ValueError(f"Event row {event_number} has no timestamp.")
        event_time = _utc_iso(row["timestamp"])
        activity = str(row.get("activity", ""))
        event_attributes: list[dict[str, Any]] = []
        schema = event_schemas.setdefault(activity, {})
        relationships: list[dict[str, str]] = []
        relation_keys: set[tuple[str, str]] = set()
        event_id = (
            f"event:{quote(recording_id, safe='-_.~')}:{event_number:08d}"
        )

        attribute_values: dict[str, Any] = {
            "source_case_id": row.get("case_id"),
            **{
                key: value
                for key, value in row.items()
                if key not in base_attribute_names
                and key not in internal_names
                and not key.startswith("_")
            },
            "recording_id": recording_id,
        }
        piece_ids = _as_unique_list(
            [
                *_flatten_source_values(row.get("workpiece_id")),
                *row.get("_related_workpiece_ids", []),
            ]
        )
        order_id = row.get("order_id")
        if not _is_missing(order_id):
            piece_ids = _as_unique_list(
                [*piece_ids, *order_workpieces.get(str(order_id), [])]
            )
        if len(piece_ids) > 1:
            attribute_values.pop("workpiece_id", None)
            attribute_values["workpiece_ids"] = piece_ids
        elif len(piece_ids) == 1 and _is_missing(
            attribute_values.get("workpiece_id")
        ):
            attribute_values["workpiece_id"] = piece_ids[0]
        if not _is_missing(row.get("route")):
            attribute_values["route"] = row["route"]

        for name, value in attribute_values.items():
            if _is_missing(value):
                continue
            value_type = _add_typed_attribute(event_attributes, name, value)
            schema[name] = _merge_type(schema.get(name), value_type)

        for piece_id in piece_ids:
            piece = get_object("Workpiece", piece_id, event_time)
            add_object_attribute(piece, "workpiece_id", str(piece_id), event_time)
            workpiece_type = row.get("workpiece_type")
            if _is_missing(workpiece_type):
                types = row.get("workpiece_types", [])
                workpiece_type = types[0] if len(types) == 1 else None
            add_object_attribute(
                piece, "workpiece_type", workpiece_type, event_time
            )
            link(relationships, relation_keys, piece, "workpiece")

        order = None
        if not _is_missing(order_id):
            order = get_object("Order", order_id, event_time)
            add_object_attribute(order, "order_id", str(order_id), event_time)
            link(relationships, relation_keys, order, "order")
            for piece_id in order_workpieces.get(str(order_id), []):
                piece = get_object("Workpiece", piece_id, event_time)
                add_object_relationship(order, piece, "concerns_workpiece")

        request = None
        request_id = row.get("_request_id")
        if not _is_missing(request_id):
            request = get_object("OrderRequest", request_id, event_time)
            add_object_attribute(request, "request_id", str(request_id), event_time)
            link(relationships, relation_keys, request, "request")
            if order is not None:
                add_object_relationship(request, order, "resulted_in")
            for piece_id in piece_ids:
                piece = get_object("Workpiece", piece_id, event_time)
                add_object_relationship(request, piece, "requests_workpiece")

        resource = None
        resource_id = row.get("resource")
        resource_kind = row.get("_resource_kind")
        resource_subtype = row.get("_resource_subtype")
        if not _is_missing(resource_id) and resource_kind:
            resource = get_object(
                "Resource",
                resource_id,
                event_time,
                resource_subtype=resource_kind,
            )
            add_object_attribute(
                resource, "serial_number", str(resource_id), event_time
            )
            add_object_attribute(resource, "resource_type", resource_kind, event_time)
            add_object_attribute(resource, "station_type", resource_subtype, event_time)
            link(relationships, relation_keys, resource, "performer")

        trip_id = row.get("_trip_id")
        trip = None
        if not _is_missing(trip_id):
            trip = get_object("TransportTrip", trip_id, event_time)
            add_object_attribute(trip, "trip_id", str(trip_id), event_time)
            add_object_attribute(trip, "origin", row.get("origin"), event_time)
            add_object_attribute(
                trip, "destination", row.get("destination"), event_time
            )
            add_object_attribute(trip, "route", row.get("route"), event_time)
            link(relationships, relation_keys, trip, "transport_trip")
            for piece_id in piece_ids:
                piece = get_object("Workpiece", piece_id, event_time)
                add_object_relationship(trip, piece, "transports")
            if resource is not None:
                add_object_relationship(trip, resource, "operated_by")

        for endpoint, qualifier in (
            (row.get("origin"), "origin"),
            (row.get("destination"), "destination"),
        ):
            if _is_missing(endpoint):
                continue
            location = get_object("Location", endpoint, event_time)
            add_object_attribute(location, "label", str(endpoint), event_time)
            link(relationships, relation_keys, location, qualifier)
            if trip is not None:
                add_object_relationship(trip, location, qualifier)

        location_ids = _as_unique_list(
            [
                *(
                    [row.get("_location_id")]
                    if not _is_missing(row.get("_location_id"))
                    else []
                ),
                *row.get("_related_location_ids", []),
            ]
        )
        for location_id in location_ids:
            location = get_object("Location", location_id, event_time)
            add_object_attribute(location, "label", str(location_id), event_time)
            link(relationships, relation_keys, location, "storage_slot")

        for related_order_id in row.get("_related_order_ids", []):
            related_order = get_object("Order", related_order_id, event_time)
            add_object_attribute(
                related_order, "order_id", str(related_order_id), event_time
            )
            link(relationships, relation_keys, related_order, "order")

        for related_resource in row.get("_related_resources", []):
            related_id = related_resource["resource_id"]
            related_kind = related_resource["kind"]
            related_subtype = related_resource.get("subtype")
            related = get_object(
                "Resource",
                related_id,
                event_time,
                resource_subtype=related_kind,
            )
            add_object_attribute(
                related, "serial_number", str(related_id), event_time
            )
            add_object_attribute(related, "resource_type", related_kind, event_time)
            add_object_attribute(related, "station_type", related_subtype, event_time)
            link(relationships, relation_keys, related, "warehouse")

        queue_id = row.get("_control_queue_id")
        if not _is_missing(queue_id):
            queue = get_object("ControlQueue", queue_id, event_time)
            add_object_attribute(queue, "queue_id", str(queue_id), event_time)
            link(relationships, relation_keys, queue, "queue")

        inventory_id = row.get("_inventory_id")
        if not _is_missing(inventory_id):
            inventory = get_object("Inventory", inventory_id, event_time)
            add_object_attribute(
                inventory, "inventory_scope", "recording", event_time
            )
            link(relationships, relation_keys, inventory, "inventory")

        if not relationships:
            raise ValueError(f"Event {event_id} has no semantic object relationship.")

        if recording_object_id in objects:
            link(
                relationships,
                relation_keys,
                objects[recording_object_id],
                "recorded_in",
            )

        for object_type, id_updates in row.get("_object_updates", {}).items():
            for identifier, values in id_updates.items():
                if object_type == "Resource":
                    update_kind = resource_kind or (
                        "FTS" if str(identifier) in {"1mO4", "ylK4"} else "Module"
                    )
                    obj = get_object(
                        object_type,
                        identifier,
                        event_time,
                        resource_subtype=update_kind,
                    )
                    add_object_attribute(obj, "serial_number", str(identifier), event_time)
                    add_object_attribute(obj, "resource_type", update_kind, event_time)
                else:
                    obj = get_object(object_type, identifier, event_time)
                    identity_attribute = {
                        "Order": "order_id",
                        "OrderRequest": "request_id",
                        "Workpiece": "workpiece_id",
                    }.get(object_type)
                    if identity_attribute:
                        add_object_attribute(
                            obj, identity_attribute, str(identifier), event_time
                        )
                for name, value in values.items():
                    add_object_attribute(obj, name, value, event_time)

        if activity.startswith("Transport arrived ") and row.get("destination"):
            for piece_id in piece_ids:
                piece = get_object("Workpiece", piece_id, event_time)
                add_object_attribute(
                    piece,
                    "last_transport_destination",
                    str(row["destination"]),
                    event_time,
                )

        events.append(
            {
                "id": event_id,
                "type": activity,
                "time": event_time,
                "attributes": event_attributes,
                "relationships": relationships,
            }
        )

    serialized_objects = [
        {
            "id": obj["id"],
            "type": obj["type"],
            "attributes": obj["attributes"],
            "relationships": obj["relationships"],
        }
        for obj in objects.values()
    ]

    def normalize_string_values(
        records: list[dict[str, Any]],
        schemas: dict[str, dict[str, str]],
        type_key: str,
    ) -> None:
        """Serialize heterogeneous values where an OCEL type resolves to string."""
        for record in records:
            declarations = schemas[record[type_key]]
            for attribute in record["attributes"]:
                if declarations[attribute["name"]] == "string" and not isinstance(
                    attribute["value"], str
                ):
                    attribute["value"] = json.dumps(
                        attribute["value"],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )

    normalize_string_values(events, event_schemas, "type")
    normalize_string_values(serialized_objects, object_schemas, "type")

    event_types = [
        {
            "name": name,
            "attributes": [
                {"name": attr_name, "type": attr_type}
                for attr_name, attr_type in sorted(schema.items())
            ],
        }
        for name, schema in sorted(event_schemas.items())
    ]
    object_types = [
        {
            "name": name,
            "attributes": [
                {"name": attr_name, "type": attr_type}
                for attr_name, attr_type in sorted(object_schemas[name].items())
            ],
        }
        for name in OBJECT_TYPE_NAMES
        if object_schemas[name]
    ]
    ocel = {
        "eventTypes": event_types,
        "events": events,
        "objectTypes": object_types,
        "objects": serialized_objects,
    }
    _validate_ocel(ocel)
    return ocel


def _filtered_module_finish_keys(
    event_log: pd.DataFrame,
) -> set[tuple[int, str, str]]:
    """Identify normalized module finishes to avoid duplicating them as controls."""
    finish_keys: set[tuple[int, str, str]] = set()
    for event in event_log.to_dict(orient="records"):
        topics = [
            str(value)
            for value in _flatten_source_values(event.get("source_topic"))
        ]
        if not any(
            topic.startswith("module/v1/ff/") and topic.endswith("/state")
            for topic in topics
        ):
            continue
        details_values = _flatten_source_values(event.get("details"))
        commands: set[str] = set()
        for value in details_values:
            try:
                details = json.loads(value) if isinstance(value, str) else value
            except json.JSONDecodeError:
                continue
            if isinstance(details, dict) and details.get("command"):
                commands.add(str(details["command"]).upper())
        lines = [
            int(value)
            for value in _flatten_source_values(event.get("source_line"))
            if str(value).isdigit()
        ]
        resource_id = str(event.get("resource", ""))
        for line in lines:
            for command in commands:
                finish_keys.add((line, resource_id, command))
    return finish_keys


def convert_file(
    input_path: Path,
    output_path: Path,
    recording_id: str | None = None,
    policy: dict[str, bool] | None = None,
) -> tuple[int, int]:
    """Build filtered and control events, then write a validated OCEL JSON log."""
    records = read_mqtt_jsonl(input_path)
    recording_id = recording_id or input_path.stem
    for record in records:
        record["_recording_id"] = recording_id
    order_workpieces = _order_workpiece_mapping(records)
    records.sort(key=_record_sort_key)
    # Keep the filtered builder's one-to-one compatibility contract while the
    # OCEL model below retains every verified order/workpiece association.
    order_mapping = {
        order_id: workpiece_ids[0]
        for order_id, workpiece_ids in order_workpieces.items()
        if workpiece_ids
    }
    filtered_log = build_filtered_event_log(
        records,
        case_id=recording_id,
        order_to_workpiece=order_mapping,
    )
    filtered_module_finishes = _filtered_module_finish_keys(filtered_log)

    trip_by_source_line: dict[int, str] = {}
    for row in filtered_log.to_dict(orient="records"):
        trip_id = row.get("FTS_Trip_ID")
        if _is_missing(trip_id):
            continue
        for line in _flatten_source_values(row.get("source_line")):
            if str(line).isdigit():
                trip_by_source_line[int(line)] = str(trip_id)
    control_events = _control_events(
        records,
        recording_id,
        order_workpieces,
        trip_by_source_line,
        filtered_module_finishes,
        policy=policy,
    )
    ocel = build_ocel(
        filtered_log,
        recording_id=recording_id,
        raw_records=records,
        control_events=control_events,
        order_workpieces=order_workpieces,
        source_name=input_path.name,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as destination:
        json.dump(ocel, destination, ensure_ascii=False, indent=2, allow_nan=False)
        destination.write("\n")
    return len(ocel["events"]), len(ocel["objects"])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="MQTT recording in JSON Lines format")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="OCEL JSON output path (default: <input>_ocel2.json)",
    )
    parser.add_argument(
        "--recording-id",
        help=(
            "stable identifier used to namespace events and run-local objects "
            "(default: input filename without extension)"
        ),
    )
    parser.add_argument(
        "--include-queue-snapshots",
        action="store_true",
        help="Include queue snapshot events instead of excluding them.",
    )
    parser.add_argument(
        "--include-inventory-snapshots",
        action="store_true",
        help="Include inventory snapshot events instead of excluding them.",
    )
    parser.add_argument(
        "--emit-initial-state-events",
        action="store_true",
        help="Emit events for the first observed state.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = args.input
    if not input_path.is_file():
        raise ValueError(f"Input JSONL file does not exist: {input_path}")
    output_path = args.output or input_path.with_name(
        f"{input_path.stem}_ocel2.json"
    )
    if output_path.resolve() == input_path.resolve():
        raise ValueError("The output file must differ from the input file.")
    policy = dict(EVENT_POLICY)
    policy["queue_snapshots"] = args.include_queue_snapshots
    policy["inventory_snapshots"] = args.include_inventory_snapshots
    policy["emit_initial_state_events"] = args.emit_initial_state_events
    event_count, object_count = convert_file(
        input_path,
        output_path,
        recording_id=args.recording_id,
        policy=policy,
    )
    print(
        f"OCEL 2.0 JSON exported: {output_path} "
        f"({event_count} events, {object_count} objects)"
    )
    with output_path.open("r", encoding="utf-8") as source:
        ocel = json.load(source)
    event_counts: dict[str, int] = {}
    missing_associations = {"order": 0, "workpiece": 0, "resource": 0}
    for event in ocel["events"]:
        event_counts[event["type"]] = event_counts.get(event["type"], 0) + 1
        qualifiers = {
            relation["qualifier"]: relation["objectId"]
            for relation in event["relationships"]
        }
        if "order" not in qualifiers:
            missing_associations["order"] += 1
        if "workpiece" not in qualifiers:
            missing_associations["workpiece"] += 1
        if "performer" not in qualifiers:
            missing_associations["resource"] += 1
    print("Events per type:")
    for activity, count in sorted(event_counts.items()):
        print(f"  {activity}: {count}")
    object_counts: dict[str, int] = {}
    for obj in ocel["objects"]:
        object_counts[obj["type"]] = object_counts.get(obj["type"], 0) + 1
    print("Objects per type:")
    for object_type, count in sorted(object_counts.items()):
        print(f"  {object_type}: {count}")
    print(
        "Events missing order/workpiece/resource associations: "
        f"{missing_associations['order']}/"
        f"{missing_associations['workpiece']}/"
        f"{missing_associations['resource']}"
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(f"Error: {error}") from error
