"""Knob color and full geometry must be distinct search predicates."""
import copy
import tempfile
import unittest
from pathlib import Path

from search_index.tests.test_engine import Fixture, keys, sequence


def chart_with_path(side="left", middle=.5, extra=False):
    data = sequence("A B C D")
    points = [(0, 0), (1, middle), (3, 1)]
    if extra:
        points.insert(1, (.5, middle / 2))
    data["knob_paths"] = [{"id": "path", "knob": side,
        "points": [{"quarter_beat": q, "seconds_from_chart_start": q/2, "position": p} for q, p in points]}]
    return data


class KnobModeTests(unittest.TestCase):
    def test_color_ignores_shape_full_geometry_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Fixture(Path(folder))
            fixture.put("query", chart_with_path())
            fixture.put("different-shape", chart_with_path(middle=.8))
            fixture.put("other-color", chart_with_path(side="right"))
            fixture.put("same-geometry-extra-point", chart_with_path(extra=True))
            fixture.build()
            self.assertEqual(keys(fixture.run(knob="any")), {"different-shape", "other-color", "same-geometry-extra-point"})
            self.assertEqual(keys(fixture.run(knob="color")), {"different-shape", "same-geometry-extra-point"})
            self.assertEqual(keys(fixture.run(knob="exact")), {"same-geometry-extra-point"})

    def test_slam_endpoints_and_mirror(self):
        data = chart_with_path()
        data["slams"] = [{"id": "slam", "knob": "left", "quarter_beat": 1, "seconds_from_chart_start": .5,
                          "direction": "right", "from_position": .2, "to_position": .8}]
        changed = copy.deepcopy(data)
        changed["slams"][0].update(direction="left", from_position=.8, to_position=.2)
        mirrored = chart_with_path(side="right")
        for point in mirrored["knob_paths"][0]["points"]:
            point["position"] = 1 - point["position"]
        mirrored["slams"] = [{**data["slams"][0], "knob": "right", "direction": "left",
                              "from_position": .8, "to_position": .2}]
        # Mirror the button sequence too.
        buttons = sequence("D C B A")
        mirrored["chips"] = buttons["chips"]
        with tempfile.TemporaryDirectory() as folder:
            fixture = Fixture(Path(folder))
            fixture.put("query", data)
            fixture.put("different-slam", changed)
            fixture.put("mirrored", mirrored)
            fixture.build()
            self.assertIn("different-slam", keys(fixture.run(knob="color")))
            self.assertNotIn("different-slam", keys(fixture.run(knob="exact")))
            self.assertIn("mirrored", keys(fixture.run(knob="exact", mirror=True)))


if __name__ == "__main__":
    unittest.main()
