import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from event_log_creation.ocel_2_event_log import (
    _order_workpiece_mapping,
    build_ocel,
    convert_file,
)


class Ocel2EventLogTests(unittest.TestCase):
    def test_heterogeneous_attribute_values_match_the_declared_type(self):
        events = pd.DataFrame(
            [
                {
                    "case_id": "run-1",
                    "activity": "Module action",
                    "timestamp": pd.Timestamp("2026-01-01T10:00:00Z"),
                    "resource": "module-1",
                    "source_topic": "module/v1/ff/module-1/state",
                    "source_line": 1,
                },
                {
                    "case_id": "run-1",
                    "activity": "Module action",
                    "timestamp": pd.Timestamp("2026-01-01T10:01:00Z"),
                    "resource": "module-1",
                    "source_topic": "module/v1/ff/module-1/state",
                    "source_line": [2, 3],
                },
            ]
        )

        ocel = build_ocel(events)

        declaration = next(
            item
            for item in ocel["eventTypes"]
            if item["name"] == "Module action"
        )
        self.assertIn(
            {"name": "source_line", "type": "string"}, declaration["attributes"]
        )
        values = [
            next(
                attribute["value"]
                for attribute in event["attributes"]
                if attribute["name"] == "source_line"
            )
            for event in ocel["events"]
        ]
        self.assertEqual(values, ["1", "[2,3]"])

    def test_build_ocel_preserves_relationships_and_attribute_changes(self):
        events = pd.DataFrame(
            [
                {
                    "case_id": "run-1",
                    "activity": "Order created: Mill the workpiece",
                    "timestamp": pd.Timestamp("2026-01-01T10:00:00Z"),
                    "resource": "module-1",
                    "source_topic": "module/v1/ff/module-1/order",
                    "lifecycle": "ORDERED",
                    "order_id": "order-1",
                    "workpiece_id": "piece-1",
                    "workpiece_type": "BLUE",
                    "source_line": 4,
                    "details": '{"command":"MILL"}',
                    "FTS_Trip_ID": None,
                    "origin": None,
                    "destination": None,
                    "route": None,
                    "operation_started_at": "2026-01-01T10:00:00Z",
                },
                {
                    "case_id": "run-1",
                    "activity": "Transport arrived at MILL from DPS",
                    "timestamp": pd.Timestamp("2026-01-01T10:05:00Z"),
                    "resource": "fts-1",
                    "source_topic": "fts/v1/ff/fts-1/state",
                    "lifecycle": "COMPLETE",
                    "order_id": "order-1",
                    "workpiece_id": "piece-1",
                    "workpiece_type": "BLUE",
                    "source_line": 9,
                    "details": "{}",
                    "FTS_Trip_ID": "fts-1:1",
                    "origin": "DPS",
                    "destination": "MILL",
                    "route": ["4"],
                    "operation_started_at": "2026-01-01T10:00:00Z",
                },
            ]
        )

        ocel = build_ocel(events)

        self.assertEqual(
            set(ocel), {"eventTypes", "events", "objectTypes", "objects"}
        )
        self.assertEqual(len(ocel["events"]), 2)
        self.assertTrue(all(event["relationships"] for event in ocel["events"]))

        objects = {obj["id"]: obj for obj in ocel["objects"]}
        workpiece = objects["workpiece:recording:piece-1"]
        self.assertEqual(
            [attribute["name"] for attribute in workpiece["attributes"]],
            ["workpiece_id", "workpiece_type", "last_transport_destination"],
        )
        destination = workpiece["attributes"][-1]
        self.assertEqual(destination["value"], "MILL")
        self.assertEqual(destination["time"], "2026-01-01T10:05:00Z")

        trip = objects["transporttrip:recording:fts-1%3A1"]
        self.assertIn(
            {
                "objectId": "workpiece:recording:piece-1",
                "qualifier": "transports",
            },
            trip["relationships"],
        )
        self.assertIn(
            {"objectId": "location:DPS", "qualifier": "origin"},
            trip["relationships"],
        )
        self.assertIn(
            {"objectId": "location:MILL", "qualifier": "destination"},
            trip["relationships"],
        )

        event_type = next(
            item
            for item in ocel["eventTypes"]
            if item["name"] == "Transport arrived at MILL from DPS"
        )
        self.assertIn(
            {"name": "source_line", "type": "integer"}, event_type["attributes"]
        )
        self.assertIn(
            {"name": "route", "type": "string"}, event_type["attributes"]
        )
        self.assertIn(
            {"name": "operation_started_at", "type": "time"},
            event_type["attributes"],
        )

    def test_convert_file_reuses_filtered_module_event_selection(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "run.jsonl"
            output = root / "run_ocel2.json"
            records = [
                {
                    "timestamp": "2026-01-01T10:00:00Z",
                    "topic": "module/v1/ff/SVR3QL1089/order",
                    "payload": {
                        "serialNumber": "SVR3QL1089",
                        "orderId": "order-1",
                        "action": {
                            "command": "DRILL",
                            "metadata": {
                                "workpieceId": "piece-1",
                                "type": "BLUE",
                            },
                        },
                    },
                },
                {
                    "timestamp": "2026-01-01T10:01:00Z",
                    "topic": "module/v1/ff/SVR3QL1089/state",
                    "payload": {
                        "serialNumber": "SVR3QL1089",
                        "orderId": "order-1",
                        "actionState": {
                            "command": "DRILL",
                            "state": "FINISHED",
                            "timestamp": "2026-01-01T10:01:00Z",
                        },
                    },
                },
                {
                    "timestamp": "2026-01-01T10:02:00Z",
                    "topic": "ccu/pairing/state",
                    "payload": {"modules": []},
                },
            ]
            source.write_text(
                "\n".join(json.dumps(record) for record in records) + "\n",
                encoding="utf-8",
            )

            event_count, object_count = convert_file(source, output)
            ocel = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(event_count, 3)
        self.assertGreaterEqual(object_count, 3)
        self.assertEqual(len(ocel["events"]), 3)
        self.assertEqual(
            [event["type"] for event in ocel["events"]],
            [
                "Order created: Drill the workpiece",
                "Drilling completed",
                "Module control state observed",
            ],
        )
        self.assertTrue(
            all(
                event["attributes"]
                and any(
                    attribute["name"] == "source_case_id"
                    and attribute["value"] == "run"
                    for attribute in event["attributes"]
                )
                for event in ocel["events"]
            )
        )
        self.assertNotIn(
            "ccu/pairing/state",
            {
                attribute["value"]
                for event in ocel["events"]
                for attribute in event["attributes"]
                if attribute["name"] == "source_topic"
            },
        )

    def test_trip_start_events_are_coalesced_across_workpieces(self):
        events = pd.DataFrame(
            [
                {
                    "case_id": "run",
                    "activity": "Transport departed from DPS to DRILL",
                    "timestamp": pd.Timestamp("2026-01-01T10:00:00Z"),
                    "resource": "fts-1",
                    "source_topic": "fts/v1/ff/fts-1/state",
                    "lifecycle": "START",
                    "workpiece_id": "piece-1",
                    "workpiece_type": "BLUE",
                    "source_line": 10,
                    "details": '{"loadId":"piece-1"}',
                    "FTS_Trip_ID": "fts-1:1",
                    "origin": "DPS",
                    "destination": "DRILL",
                    "route": ["4"],
                },
                {
                    "case_id": "run",
                    "activity": "Transport departed from DPS to DRILL",
                    "timestamp": pd.Timestamp("2026-01-01T10:00:00Z"),
                    "resource": "fts-1",
                    "source_topic": "fts/v1/ff/fts-1/state",
                    "lifecycle": "START",
                    "workpiece_id": "piece-2",
                    "workpiece_type": "RED",
                    "source_line": 10,
                    "details": '{"loadId":"piece-2"}',
                    "FTS_Trip_ID": "fts-1:1",
                    "origin": "DPS",
                    "destination": "DRILL",
                    "route": ["4"],
                },
            ]
        )

        ocel = build_ocel(events, recording_id="run-a")

        trip_events = [
            event
            for event in ocel["events"]
            if event["type"] == "Transport departed from DPS to DRILL"
        ]
        self.assertEqual(len(trip_events), 1)
        linked_objects = {
            relation["objectId"] for relation in trip_events[0]["relationships"]
        }
        self.assertIn("workpiece:run-a:piece-1", linked_objects)
        self.assertIn("workpiece:run-a:piece-2", linked_objects)
        self.assertIn(
            "resource:FTS:fts-1",
            linked_objects,
        )

    def test_orders_can_link_multiple_workpieces_without_duplicate_reverse_edges(self):
        events = pd.DataFrame(
            [
                {
                    "case_id": "run",
                    "activity": "Order control state changed",
                    "timestamp": pd.Timestamp("2026-01-01T10:00:00Z"),
                    "resource": None,
                    "source_topic": "ccu/order/response",
                    "order_id": "order-1",
                    "workpiece_id": None,
                    "source_line": 1,
                }
            ]
        )

        ocel = build_ocel(
            events,
            recording_id="run-a",
            order_workpieces={"order-1": ["piece-1", "piece-2"]},
        )

        objects = {obj["id"]: obj for obj in ocel["objects"]}
        order = objects["order:run-a:order-1"]
        self.assertEqual(
            {
                relation["objectId"]
                for relation in order["relationships"]
                if relation["qualifier"] == "concerns_workpiece"
            },
            {
                "workpiece:run-a:piece-1",
                "workpiece:run-a:piece-2",
            },
        )
        self.assertFalse(
            any(
                relation["objectId"] == order["id"]
                for object_id, obj in objects.items()
                if object_id.startswith("workpiece:")
                for relation in obj["relationships"]
            )
        )
        event_relations = {
            relation["objectId"] for relation in ocel["events"][0]["relationships"]
        }
        self.assertIn("workpiece:run-a:piece-1", event_relations)
        self.assertIn("workpiece:run-a:piece-2", event_relations)

    def test_event_without_a_process_object_is_rejected(self):
        events = pd.DataFrame(
            [
                {
                    "case_id": "run",
                    "activity": "Unlinked event",
                    "timestamp": pd.Timestamp("2026-01-01T10:00:00Z"),
                    "resource": None,
                    "source_topic": "unknown/topic",
                    "order_id": None,
                    "workpiece_id": None,
                    "source_line": 1,
                }
            ]
        )

        with self.assertRaisesRegex(ValueError, "no semantic object relationship"):
            build_ocel(events, recording_id="run-a")

    def test_order_mapping_keeps_sibling_records_associated_correctly(self):
        records = [
            {
                "topic": "ccu/order/response",
                "payload": [
                    {"orderId": "order-1", "workpieceId": "piece-1"},
                    {"orderId": "order-2", "workpieceId": "piece-2"},
                    {"orderId": "order-1", "workpieceId": "piece-3"},
                ],
            }
        ]

        self.assertEqual(
            _order_workpiece_mapping(records),
            {"order-1": ["piece-1", "piece-3"], "order-2": ["piece-2"]},
        )

    def test_control_events_capture_order_resource_inventory_and_fts_states(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "control-run.jsonl"
            output = root / "control-run_ocel.json"
            records = [
                {
                    "timestamp": "2026-01-01T10:00:00Z",
                    "topic": "ccu/order/request",
                    "payload": {
                        "timestamp": "2026-01-01T10:00:00Z",
                        "orderType": "PRODUCTION",
                        "type": "BLUE",
                        "workpieceId": "piece-1",
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:01Z",
                    "topic": "ccu/order/response",
                    "payload": {
                        "orderId": "order-1",
                        "orderType": "PRODUCTION",
                        "type": "BLUE",
                        "workpieceId": "piece-1",
                        "state": "IN_PROGRESS",
                        "receivedAt": "2026-01-01T10:00:01Z",
                        "startedAt": "2026-01-01T10:00:01Z",
                        "productionSteps": [
                            {
                                "id": "step-1",
                                "type": "MANUFACTURE",
                                "command": "DRILL",
                                "moduleType": "DRILL",
                                "state": "ENQUEUED",
                            }
                        ],
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:02Z",
                    "topic": "ccu/order/active",
                    "payload": [
                        {
                            "orderId": "order-1",
                            "orderType": "PRODUCTION",
                            "type": "BLUE",
                            "workpieceId": "piece-1",
                            "state": "IN_PROGRESS",
                            "productionSteps": [
                                {
                                    "id": "step-1",
                                    "type": "MANUFACTURE",
                                    "command": "DRILL",
                                    "moduleType": "DRILL",
                                    "state": "IN_PROGRESS",
                                    "startedAt": "2026-01-01T10:00:02Z",
                                }
                            ],
                        }
                    ],
                },
                {
                    "timestamp": "2026-01-01T10:00:03Z",
                    "topic": "ccu/pairing/state",
                    "payload": {
                        "modules": [
                            {
                                "serialNumber": "module-1",
                                "subType": "DRILL",
                                "type": "MODULE",
                                "connected": True,
                                "available": "READY",
                                "assigned": False,
                            }
                        ],
                        "transports": [],
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:04Z",
                    "topic": "ccu/pairing/state",
                    "payload": {
                        "modules": [
                            {
                                "serialNumber": "module-1",
                                "subType": "DRILL",
                                "type": "MODULE",
                                "connected": True,
                                "available": "BUSY",
                                "assigned": True,
                            }
                        ],
                        "transports": [],
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:05Z",
                    "topic": "fts/v1/ff/fts-1/state",
                    "payload": {
                        "serialNumber": "fts-1",
                        "timestamp": "2026-01-01T10:00:05Z",
                        "driving": False,
                        "waitingForLoadHandling": False,
                        "paused": False,
                        "lastNodeId": "DPS",
                        "load": [],
                        "errors": [],
                        "batteryState": {"charging": False, "percentage": 70},
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:06Z",
                    "topic": "module/v1/ff/NodeRed/SVR4H92774/state",
                    "payload": {
                        "serialNumber": "SVR4H92774",
                        "orderId": "order-1",
                        "timestamp": "2026-01-01T10:00:06Z",
                        "paused": False,
                        "errors": [],
                        "actionState": {
                            "id": "rgb-action-1",
                            "command": "INPUT_RGB",
                            "state": "FINISHED",
                            "timestamp": "2026-01-01T10:00:06Z",
                        },
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:06Z",
                    "topic": "fts/v1/ff/fts-1/state",
                    "payload": {
                        "serialNumber": "fts-1",
                        "timestamp": "2026-01-01T10:00:06Z",
                        "driving": True,
                        "waitingForLoadHandling": False,
                        "paused": False,
                        "lastNodeId": "DPS",
                        "load": [{"loadId": "piece-1", "loadType": "BLUE"}],
                        "errors": [],
                        "batteryState": {"charging": False, "percentage": 70},
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:07Z",
                    "topic": "ccu/state/stock",
                    "payload": {
                        "ts": "2026-01-01T10:00:07Z",
                        "stockItems": [
                            {
                                "location": "A1",
                                "hbw": "warehouse-1",
                                "workpiece": {
                                    "id": "piece-1",
                                    "type": "BLUE",
                                    "state": "STORED",
                                },
                            }
                        ],
                    },
                },
                {
                    "timestamp": "2026-01-01T10:00:08Z",
                    "topic": "ccu/state/stock",
                    "payload": {
                        "ts": "2026-01-01T10:00:08Z",
                        "stockItems": [
                            {
                                "location": "A1",
                                "hbw": "warehouse-1",
                                "workpiece": {
                                    "id": "",
                                    "type": "",
                                    "state": "EMPTY",
                                },
                            }
                        ],
                    },
                },
            ]
            source.write_text(
                "\n".join(json.dumps(item) for item in records) + "\n",
                encoding="utf-8",
            )

            convert_file(source, output, recording_id="control-run")
            ocel = json.loads(output.read_text(encoding="utf-8"))

        activities = [event["type"] for event in ocel["events"]]
        for expected in (
            "Order requested",
            "Order control state changed",
            "Production step state changed",
            "Control queue snapshot",
            "Resource availability observed",
            "Resource availability changed",
            "Module control state observed",
            "Module action state changed",
            "FTS control state observed",
            "FTS control state changed",
            "Inventory snapshot observed",
            "Storage slot state observed",
        ):
            self.assertIn(expected, activities)
        objects = {obj["id"]: obj for obj in ocel["objects"]}
        self.assertIn("orderrequest:control-run:1%3A1", objects)
        self.assertIn("order:control-run:order-1", objects)
        self.assertIn("recording:control-run:control-run", objects)
        self.assertIn("controlqueue:control-run:control-run", objects)
        order_request = objects["orderrequest:control-run:1%3A1"]
        self.assertIn(
            {
                "objectId": "order:control-run:order-1",
                "qualifier": "resulted_in",
            },
            order_request["relationships"],
        )
        input_rgb_state = next(
            event
            for event in ocel["events"]
            if event["type"] == "Module action state changed"
        )
        attributes = {
            attribute["name"]: attribute["value"]
            for attribute in input_rgb_state["attributes"]
        }
        self.assertEqual(attributes["controller_action"], "INPUT_RGB")
        self.assertEqual(attributes["controller_action_state"], "FINISHED")
        self.assertEqual(
            attributes["event_timestamp_source"], "action.timestamp"
        )
        location = objects["location:warehouse-1%3AA1"]
        location_attributes = {
            attribute["name"]: attribute["value"]
            for attribute in location["attributes"]
        }
        workpiece_attributes = {
            attribute["name"]: attribute["value"]
            for attribute in objects["workpiece:control-run:piece-1"][
                "attributes"
            ]
        }
        self.assertEqual(location_attributes["workpiece_id"], "")
        self.assertFalse(location_attributes["occupied"])
        self.assertEqual(workpiece_attributes["inventory_location"], "")


if __name__ == "__main__":
    unittest.main()
