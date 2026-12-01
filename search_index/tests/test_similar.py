import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pattern_taxonomy.build import SCHEMA, Stream, describe, detect
from search_index.index import connect, load_chart
from search_index.model import explicit_chart
from search_index.similar import similar, hold_shape, holds_match
from search_index.tests.test_engine import Fixture, sequence


class SimilarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.fixture = Fixture(Path(self.temp.name))
        patterns = {
            "compound-source": sequence("B+C+L+R A D+L+R A+C", bpm=120),
            "compound-both": sequence("D+L+R B+C A+L+R B+C D+L+R B+C", bpm=90),
            "compound-one": sequence("D+L B+C A+L B+C D+L B+C", bpm=90),
            "compound-fixed": sequence("D+L+R B+C D+L+R B+C D+L+R B+C", bpm=90),
            "source": sequence("A B A B A B A B", bpm=120),
            "shifted": sequence("C D C D C D C D", bpm=90),
            "vertical": sequence("D R D R D R D R", bpm=90),
            "half": explicit_chart("C D C D C D C D", step=.125, bpm=60, duration=4)[0].data,
            "hold-source": sequence("0:L^ 1:A 1.25:B 1.5:A 1.75:B 2:A 2.25:B 2.5:A 2.75:B 3:L$"),
            "hold-shifted": sequence("0:R^ 1:C 1.25:D 1.5:C 1.75:D 2:C 2.25:D 2.5:C 2.75:D 3:R$", bpm=90),
            "hold-both": sequence("0:L^+R^ 1:C 1.25:D 1.5:C 1.75:D 2:C 2.25:D 2.5:C 2.75:D 3:L$+R$", bpm=90),
            "stale": sequence("C D C D C D C D", bpm=90),
        }
        for key, data in patterns.items():
            data["source_url"] = "https://example.com/" + key
            self.fixture.put(key, data)
        self.fixture.build()
        self.taxonomy = Path(self.temp.name) / "taxonomy.sqlite"
        target = sqlite3.connect(self.taxonomy)
        target.executescript(SCHEMA)
        db = connect(self.fixture.db, readonly=True)
        for key in patterns:
            c = load_chart(db, key)
            sha = c.metadata["source_chart_sha256"] if key != "stale" else "old-sha"
            target.execute("INSERT INTO charts VALUES(?,?,?,?,?,?)", (key, key, "query", sha, "test.json", "{}"))
            stream = Stream(c.data)
            for row in detect(stream):
                r = describe(stream, row, {"chart_key": key, "chart_json": "test.json"}, sha)
                target.execute("INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?,?,?,?)", (r["id"], r["category"], r["subtype"], key,
                    r["start"]["quarter_beat"], r["last_event"]["quarter_beat"], r["primary"], r["onset_count"], r["gap_ms_min"], r["gap_ms_max"], json.dumps(r)))
        target.commit()
        target.close()
        db.close()

    def tearDown(self):
        self.temp.cleanup()

    def run_similar(self, **opts):
        db = connect(self.fixture.db, readonly=True)
        try:
            db.execute("BEGIN")
            return similar(db, self.taxonomy, {"chart_key": "source", "start": "1:0", "end": "1:2", **opts})
        finally:
            db.close()

    def test_shifted_button_sequence_matches_but_vertical_and_stale_do_not(self):
        r = self.run_similar()
        self.assertEqual({x["candidate"]["chart_key"] for x in r["results"]}, {"shifted"})
        self.assertFalse(r["results"][0]["array_identical"])
        self.assertEqual(r["selected_descriptor"]["subtype"], "한손 BT 트릴")
        self.assertAlmostEqual(r["results"][0]["input_rate_range"]["min"], .75)
        self.assertEqual(r["query"]["start"]["quarter_beat"], 0)
        self.assertEqual(len(r["query"]["button_points"]), 8)

    def test_absolute_rhythm_and_relative_rhythm_are_distinct(self):
        self.assertNotIn("half", {x["candidate"]["chart_key"] for x in self.run_similar()["results"]})
        r = self.run_similar(rhythm="relative")
        half = next(x for x in r["results"] if x["candidate"]["chart_key"] == "half")
        self.assertIn("원래 음표 간격은 다를 수 있음", half["reasons"][1])
        self.assertAlmostEqual(half["input_rate_range"]["min"], 1)

    def test_hold_topology_preserves_bt_fx_counts_without_forcing_lanes(self):
        r = self.run_similar(chart_key="hold-source", start="1:1", end="1:3")
        self.assertEqual({x["candidate"]["chart_key"] for x in r["results"]}, {"hold-shifted"})
        self.assertEqual(r["selected_descriptor"]["hold_shape"]["held_counts"], [(0, 1)])
        relaxed = self.run_similar(chart_key="hold-source", start="1:1", end="1:3", hold="any")
        self.assertIn("hold-both", {x["candidate"]["chart_key"] for x in relaxed["results"]})

    def test_selection_bounds_unsupported_fragments_and_speed_filters(self):
        self.assertEqual(self.run_similar(speed_max=.7)["results"], [])
        r = self.run_similar(end="1:0.125")
        self.assertEqual(r["results"], [])
        self.assertIsNone(r["selected_descriptor"])
        self.assertIn("검출하지 못", r["message"])
        self.assertEqual(self.run_similar(allow_same_song=True)["total"], 1)

    def test_bad_parameters_and_snapshot_are_rejected(self):
        for opts in ({"speed_min": float("nan")}, {"speed_min": 2, "speed_max": 1}, {"rhythm": "bad"},
                     {"hold": "bad"}, {"sha": "stale"}, {"limit": 100}, {"allow_same_song": "true"}, {"end": "1:0"}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.run_similar(**opts)

    def test_changing_holds_preserve_transition_order_not_just_state_counts(self):
        records = []
        for text in ("0:L^+A 0.25:B^ 0.5:L$+C 0.75:B$+D", "0:B^+A 0.25:L^ 0.5:B$+C 0.75:L$+D"):
            data = sequence(text)
            data["source_url"] = "https://example.com/test"
            records.append(describe(Stream(data), ("hold_state", "유지 대상 전환", 0, .75, {}),
                                    {"chart_key": "test", "chart_json": "test.json"}, "test-sha"))
        self.assertEqual(hold_shape(records[0])["held_counts"], hold_shape(records[1])["held_counts"])
        self.assertFalse(holds_match(*records))

    def test_fx_compound_chords_match_different_bt_but_preserve_fx_sides_and_count(self):
        r = self.run_similar(chart_key="compound-source", end="1:1")
        self.assertEqual(r["selected_descriptor"]["subtype"], "FX 복합 동타")
        self.assertEqual({x["candidate"]["chart_key"] for x in r["results"]}, {"compound-both"})
        self.assertAlmostEqual(r["results"][0]["input_rate_range"]["min"], .75)


if __name__ == "__main__":
    unittest.main()
