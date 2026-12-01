"""Behavioral checks for the user's slam absorption rule and its context boundaries."""
from pathlib import Path
import json
import unittest
from simplify_knob_patterns import classify_slam, display_moves


def point(t):
    return {"quarter_beat": t}


def move(identifier, start, end, direction, knob="left"):
    return {"id": identifier, "knob": knob, "start": point(start), "end": point(end), "direction": direction}


def slam(identifier, t, direction, knob="left"):
    return {"id": identifier, "knob": knob, "quarter_beat": t, "direction": direction}


def connection(a, b, knob="left"):
    return {"knob": knob, "start": point(a), "end": point(b)}


class KnobSimplificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = json.loads((Path(__file__).parent / "full/chart-full.json").read_text(encoding="utf-8"))

    def test_measure93_keeps_only_counter_direction_insertions(self):
        events = [s for s in self.real["slams"] if s["measure"] == 93]
        classified = {(s["knob"], s["beat_offset"]): classify_slam(self.real, s) for s in events}
        self.assertEqual(classified[("left", 1.25)]["disposition"], "retain_counter_slam")
        self.assertEqual(classified[("right", 1.25)]["disposition"], "absorb_into_diagonal")
        self.assertEqual(classified[("left", 2.75)]["disposition"], "absorb_into_diagonal")
        self.assertEqual(classified[("right", 2.75)]["disposition"], "retain_counter_slam")
        self.assertEqual(sum(c["disposition"] == "retain_counter_slam" for c in classified.values()), 4)

    def test_viewport_entry_uses_earlier_measure_context(self):
        event = next(s for s in self.real["slams"] if s["measure"] == 93 and s["beat_offset"] == .5 and s["knob"] == "left")
        c = classify_slam(self.real, event)
        earlier = next(m for m in self.real["knob_moves"] if m["id"] == c["before_move_id"])
        self.assertLess(earlier["end"]["measure"], 93)
        self.assertEqual(c["disposition"], "retain_counter_slam")

    def test_matching_either_side_of_a_reversal_is_absorbed(self):
        chart = {"knob_moves": [move("a", 0, 1, "left"), move("b", 1, 2, "right")],
                 "slams": [], "knob_connections": [connection(0, 2)]}
        for direction in ("left", "right"):
            event = slam("s", 1, direction)
            chart["slams"] = [event]
            self.assertEqual(classify_slam(chart, event)["disposition"], "absorb_into_diagonal")

    def test_other_knob_cannot_supply_matching_neighbor(self):
        event = slam("s", 1, "right")
        chart = {"knob_moves": [move("a", 0, 1, "left"), move("b", 1, 2, "left"),
                                move("other", 0, 2, "right", "right")],
                 "slams": [event], "knob_connections": [connection(0, 2), connection(0, 2, "right")]}
        self.assertEqual(classify_slam(chart, event)["disposition"], "retain_counter_slam")

    def test_disconnection_and_intervening_slam_block_neighbor_search(self):
        event = slam("s", 2, "right")
        chart = {"knob_moves": [move("a", 0, 1, "left"), move("b", 3, 4, "left")],
                 "slams": [event], "knob_connections": [connection(0, 1), connection(2, 4)]}
        c = classify_slam(chart, event)
        self.assertIsNone(c["before_move_id"])
        self.assertEqual(c["disposition"], "short_diagonal")
        chart["knob_connections"] = [connection(0, 4)]
        chart["slams"].append(slam("blocker", 1.5, "right"))
        self.assertIsNone(classify_slam(chart, event)["before_move_id"])

    def test_isolated_slams_remain_as_short_diagonals(self):
        events = [s for s in self.real["slams"] if 55 <= s["measure"] <= 58]
        self.assertEqual(len(events), 11)
        self.assertTrue(all(classify_slam(self.real, s)["disposition"] == "short_diagonal" for s in events))

    def test_absorbed_ribbon_gap_is_display_only(self):
        original = json.dumps(self.real, sort_keys=True)
        events = [{**s, **classify_slam(self.real, s)} for s in self.real["slams"]]
        _, adjustments = display_moves(self.real, events)
        self.assertEqual(json.dumps(self.real, sort_keys=True), original)
        self.assertTrue(any(a["slam_id"] == "slam-0107" and a["endpoint"] == "start" for a in adjustments))


if __name__ == "__main__":
    unittest.main()
