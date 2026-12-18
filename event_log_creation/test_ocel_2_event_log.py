import unittest

from event_log_creation.ocel_2_event_log import (
    EVENT_POLICY,
    _control_events,
)


class ControlEventPolicyTests(unittest.TestCase):
    def test_initial_resource_state_is_not_an_event_by_default(self):
        records = [{
            "_source_line": 1,
            "_recording_id": "test",
            "timestamp": "2026-01-01T10:00:00Z",
            "topic": "ccu/pairing/state",
            "payload": {
                "modules": [{
                    "serialNumber": "SVR3QL1089",
                    "connected": True,
                    "available": "READY",
                }]
            },
        }]
        events = _control_events(records, "test", {}, {}, set(), dict(EVENT_POLICY))
        self.assertEqual(events, [])

    def test_resource_state_change_uses_standardized_event_name(self):
        records = [
            {
                "_source_line": 1,
                "_recording_id": "test",
                "timestamp": "2026-01-01T10:00:00Z",
                "topic": "ccu/pairing/state",
                "payload": {"modules": [{
                    "serialNumber": "SVR3QL1089",
                    "connected": True,
                    "available": "READY",
                }]},
            },
            {
                "_source_line": 2,
                "_recording_id": "test",
                "timestamp": "2026-01-01T10:01:00Z",
                "topic": "ccu/pairing/state",
                "payload": {"modules": [{
                    "serialNumber": "SVR3QL1089",
                    "connected": True,
                    "available": "BUSY",
                }]},
            },
        ]
        events = _control_events(records, "test", {}, {}, set(), dict(EVENT_POLICY))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["activity"], "Resource state changed")
        self.assertEqual(events[0]["state_category"], "availability")

    def test_queue_and_inventory_snapshots_are_excluded_by_default(self):
        records = [
            {
                "_source_line": 1,
                "_recording_id": "test",
                "timestamp": "2026-01-01T10:00:00Z",
                "topic": "ccu/order/active",
                "payload": [],
            },
            {
                "_source_line": 2,
                "_recording_id": "test",
                "timestamp": "2026-01-01T10:01:00Z",
                "topic": "ccu/state/stock",
                "payload": {"ts": "2026-01-01T10:01:00Z", "stockItems": []},
            },
        ]
        events = _control_events(records, "test", {}, {}, set(), dict(EVENT_POLICY))
        self.assertFalse(any(
            event["activity"].endswith("snapshot observed")
            or event["activity"] == "Control queue snapshot"
            for event in events
        ))

    def test_battery_only_fts_change_is_not_an_event(self):
        records = [
            {
                "_source_line": 1,
                "_recording_id": "test",
                "timestamp": "2026-01-01T10:00:00Z",
                "topic": "fts/v1/ff/SVRA001/state",
                "payload": {
                    "serialNumber": "SVRA001",
                    "driving": False,
                    "batteryState": {"percentage": 82},
                },
            },
            {
                "_source_line": 2,
                "_recording_id": "test",
                "timestamp": "2026-01-01T10:01:00Z",
                "topic": "fts/v1/ff/SVRA001/state",
                "payload": {
                    "serialNumber": "SVRA001",
                    "driving": False,
                    "batteryState": {"percentage": 81},
                },
            },
        ]
        events = _control_events(records, "test", {}, {}, set(), dict(EVENT_POLICY))
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
