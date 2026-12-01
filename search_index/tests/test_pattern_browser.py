import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pattern_taxonomy.build import SCHEMA, Stream, describe, detect
from search_index.index import connect, load_chart
from search_index.pattern_browser import browse
from search_index.tests.test_engine import Fixture, sequence
from search_index.web import run_query


class PatternBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.fixture = Fixture(root)
        for key, text in (("vertical", "D R D R D R D R 2.5:A"),
                          ("compound", "B+C+L+R A D+L+R A+C"),
                          ("stairs", "A+L B C D C+L B A B C D"),
                          ("stale", "D R D R D R D R")):
            data = sequence(text)
            data["source_url"] = "https://example.com/" + key
            self.fixture.put(key, data)
        self.fixture.build()
        self.taxonomy = root / "taxonomy.sqlite"
        target = sqlite3.connect(self.taxonomy)
        target.executescript(SCHEMA)
        taxonomy = json.loads((Path(__file__).resolve().parents[2] / "pattern_taxonomy/taxonomy.json").read_text(encoding="utf-8"))
        target.execute("INSERT INTO meta VALUES('taxonomy',?)", (json.dumps(taxonomy),))
        source = connect(self.fixture.db, readonly=True)
        for key in ("vertical", "stairs", "stale", "compound"):
            chart = load_chart(source, key)
            sha = chart.metadata["source_chart_sha256"] if key != "stale" else "old-snapshot"
            target.execute("INSERT INTO charts VALUES(?,?,?,?,?,?)", (key, key, "query", sha, "test.json", "{}"))
            stream = Stream(chart.data)
            for row in detect(stream):
                r = describe(stream, row, {"chart_key": key, "chart_json": "test.json"}, sha)
                target.execute("INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?,?,?,?)", (r["id"], r["category"], r["subtype"], key,
                    r["start"]["quarter_beat"], r["last_event"]["quarter_beat"], r["primary"], r["onset_count"],
                    r["gap_ms_min"], r["gap_ms_max"], json.dumps(r)))
        target.commit()
        target.close()
        source.close()

    def tearDown(self):
        self.temp.cleanup()

    def browse(self, **params):
        db = connect(self.fixture.db, readonly=True)
        try:
            db.execute("BEGIN")
            return browse(db, self.taxonomy, params)
        finally:
            db.close()

    def test_named_pattern_keeps_last_onset_and_excludes_stale_snapshot(self):
        result = self.browse(q="상하트릴")
        self.assertEqual(result["total"], 1)
        r = result["results"][0]
        self.assertEqual((r["chart_key"], r["primary"]), ("vertical", "BT·FX 복합"))
        self.assertEqual(r["last_event"]["quarter_beat"], 1.75)
        self.assertEqual(r["search_end"]["quarter_beat"], 2.5)
        db = connect(self.fixture.db, readonly=True)
        try:
            phrase = load_chart(db, "vertical").phrase(r["start"]["quarter_beat"], r["search_end"]["quarter_beat"])
            self.assertEqual(len(phrase["onsets"]), 8)
            self.assertEqual(phrase["onsets"][-1]["new"], ["FX-R"])
        finally:
            db.close()

    def test_compound_stairs_search_and_pagination(self):
        result = self.browse(q="FX가 섞인 왕복계단", fx="inputs")
        self.assertGreater(result["total"], 0)
        for r in result["results"]:
            self.assertEqual(r["chart_key"], "stairs")
            self.assertIn("FX", r["primary"])
            self.assertGreater(r["fx_integration"]["input_count"], 0)
        all_rows = self.browse()
        first, second = self.browse(limit=1), self.browse(limit=1, offset=1)
        self.assertEqual(first["total"], all_rows["total"])
        self.assertNotEqual(first["results"][0]["id"], second["results"][0]["id"])
        self.assertEqual(self.browse(q="%' OR 1=1 --")["total"], 0)

    def test_validation_and_missing_catalog(self):
        for params in ({"category": "bad"}, {"limit": 51}, {"offset": -1}, {"fx": "bad"}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.browse(**params)
        db = connect(self.fixture.db, readonly=True)
        try:
            with self.assertRaises(ValueError):
                browse(db, self.taxonomy.with_name("absent.sqlite"), {})
        finally:
            db.close()

    def test_timing_offset_is_not_a_search_category_or_result(self):
        before = self.browse()
        target = sqlite3.connect(self.taxonomy)
        try:
            row = list(target.execute("SELECT * FROM patterns LIMIT 1").fetchone())
            row[0:3] = ["archived-offset", "boundary_offset", "홀드 경계 시차 관측"]
            record = json.loads(row[-1])
            record.update(id=row[0], category=row[1], subtype=row[2])
            row[-1] = json.dumps(record)
            target.execute("INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?,?,?,?)", row)
            target.commit()
        finally:
            target.close()
        after = self.browse()
        self.assertEqual(after["total"], before["total"])
        self.assertEqual(len(after["categories"]), 11)
        self.assertNotIn("boundary_offset", {c["id"] for c in after["categories"]})
        self.assertNotIn("boundary_offset", {r["category"] for r in after["results"]})
        self.assertEqual(self.browse(q="홀드 경계 시차")["total"], 0)
        with self.assertRaises(ValueError):
            self.browse(category="boundary_offset")

    def test_explicit_query_has_comparable_hold_preview(self):
        db = connect(self.fixture.db, readonly=True)
        try:
            r = run_query(db, {"mode": "sequence", "sequence": "0:L^+A 0.25:B 0.5:L$", "bpm": 180})
            preview = r["query_preview"]
            self.assertEqual(preview["selection"], [0, .75])
            self.assertEqual(preview["columns"][0]["holds"], [[4, 0, .5]])
            self.assertEqual(preview["columns"][0]["measures"][0][3], 48)
        finally:
            db.close()

    def test_user_named_fx_compound_chords_are_searchable(self):
        r = self.browse(q="FX 복합 동타")
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["results"][0]["chart_key"], "compound")
        self.assertEqual(r["results"][0]["subtype"], "FX 복합 동타")
        self.assertIn("fx_compound_chord", {c["id"] for c in r["categories"]})


if __name__ == "__main__":
    unittest.main()
