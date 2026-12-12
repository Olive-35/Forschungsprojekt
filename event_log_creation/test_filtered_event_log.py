import unittest

import pandas as pd

from event_log_creation.filtered_event_log import build_filtered_event_log


def record(topic, timestamp, payload, source_line):
    return {
        "topic": topic,
        "timestamp": timestamp,
        "payload": payload,
        "_source_line": source_line,
    }


class FilteredEventLogTests(unittest.TestCase):
    def test_pick_drop_order_and_completion_events_are_separate(self):
        serial = "SVR3QL1089"
        records = [
            record(
                f"module/v1/ff/{serial}/order",
                "2026-01-01T00:00:00Z",
                {"action": {"command": "PICK"}},
                1,
            ),
            record(
                f"module/v1/ff/{serial}/state",
                "2026-01-01T00:00:01Z",
                {"actionStates": [{"command": "PICK", "state": "FINISHED"}]},
                2,
            ),
            record(
                f"module/v1/ff/{serial}/state",
                "2026-01-01T00:00:02Z",
                {"actionStates": [{"command": "DRILL", "state": "FINISHED"}]},
                3,
            ),
            record(
                f"module/v1/ff/{serial}/order",
                "2026-01-01T00:00:03Z",
                {"action": {"command": "DROP"}},
                4,
            ),
            record(
                f"module/v1/ff/{serial}/state",
                "2026-01-01T00:00:04Z",
                {"actionStates": [{"command": "DROP", "state": "FINISHED"}]},
                5,
            ),
        ]

        event_log = build_filtered_event_log(records, "case-1", {})

        self.assertEqual(len(event_log), 5)
        self.assertEqual(
            event_log["activity"].tolist(),
            [
                "Order created: Receive the workpiece at the drilling station",
                "Drilling started",
                "Drilling completed",
                "Order created: Return the workpiece from the drilling station to the FTS",
                "Workpiece picked up by the FTS after drilling",
            ],
        )

    def test_empty_transport_has_start_and_arrival_events(self):
        topic = "fts/v1/ff/robot1/state"
        records = [
            record(
                topic,
                "2026-01-01T00:00:00Z",
                {"serialNumber": "robot1", "driving": False, "lastNodeId": "DPS"},
                1,
            ),
            record(
                topic,
                "2026-01-01T00:00:01Z",
                {"serialNumber": "robot1", "driving": True, "lastNodeId": "DPS"},
                2,
            ),
            record(
                topic,
                "2026-01-01T00:00:02Z",
                {"serialNumber": "robot1", "driving": True, "lastNodeId": "HBW"},
                3,
            ),
            record(
                topic,
                "2026-01-01T00:00:03Z",
                {
                    "serialNumber": "robot1",
                    "driving": False,
                    "lastNodeId": "HBW",
                    "waitingForLoadHandling": True,
                    "load": [{"loadId": "workpiece-picked-at-HBW"}],
                },
                4,
            ),
        ]

        event_log = build_filtered_event_log(records, "case-1", {})
        empty_events = event_log[event_log["activity"].str.startswith("Empty transport")]

        self.assertEqual(
            empty_events["activity"].tolist(),
            [
                "Empty transport departed from DPS to HBW",
                "Empty transport arrived at HBW from DPS",
            ],
        )
        self.assertEqual(empty_events["lifecycle"].tolist(), ["START", "COMPLETE"])
        self.assertEqual(empty_events["FTS_Trip_ID"].nunique(), 1)
        self.assertTrue(empty_events["workpiece_id"].isna().all())
        self.assertEqual(
            empty_events["timestamp"].tolist(),
            list(
                pd.to_datetime(
                    ["2026-01-01T00:00:01Z", "2026-01-01T00:00:03Z"],
                    utc=True,
                )
            ),
        )

    def test_loaded_transport_event_pair_is_preserved(self):
        topic = "fts/v1/ff/robot1/state"
        load = {"loadId": "workpiece-1", "loadType": "BASE"}
        records = [
            record(
                topic,
                "2026-01-01T00:00:00Z",
                {"serialNumber": "robot1", "driving": False, "lastNodeId": "DPS"},
                1,
            ),
            record(
                topic,
                "2026-01-01T00:00:01Z",
                {
                    "serialNumber": "robot1",
                    "driving": True,
                    "lastNodeId": "DPS",
                    "load": [load],
                },
                2,
            ),
            record(
                topic,
                "2026-01-01T00:00:02Z",
                {
                    "serialNumber": "robot1",
                    "driving": False,
                    "lastNodeId": "HBW",
                    "waitingForLoadHandling": True,
                    "load": [load],
                },
                3,
            ),
        ]

        event_log = build_filtered_event_log(records, "case-1", {})
        transport_events = event_log[event_log["workpiece_id"] == "workpiece-1"]

        self.assertEqual(
            transport_events["activity"].tolist(),
            [
                "Transport departed from DPS to HBW",
                "Transport arrived at HBW from DPS",
            ],
        )
