"""Candidate pruning must preserve full matching semantics and migration safety."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from search_index.features import feature_status, optimize
from search_index.index import connect, load_chart, stats
from search_index.model import explicit_chart
from search_index.search import search
from search_index.tests.test_engine import Fixture, sequence, write_json

DIRECTORY = Path(__file__).resolve().parent


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=DIRECTORY)
        self.f = Fixture(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def compare_modes(self, key="query", start=0, end=4, **options):
        db = connect(self.f.db, readonly=True)
        try:
            db.execute("BEGIN")
            q = load_chart(db, key)
            indexed = search(db, q, start, end, limit=0, **options)
            legacy = search(db, q, start, end, retrieval="legacy", limit=0, **options)
            oracle = search(db, q, start, end, exhaustive=True, limit=0, **options)
            self.assertEqual(indexed["results"], legacy["results"])
            self.assertEqual(indexed["results"], oracle["results"])
            return indexed, legacy
        finally:
            db.close()

    def test_all_grams_must_align_and_only_survivors_decode_sources(self):
        self.f.put("query", sequence("A B C D L R"))
        self.f.put("slow", sequence("A B C D L R", bpm=60))
        for i in range(8):
            # Every query trigram exists, but the last two occur at wrong offsets.
            self.f.put("decoy-" + str(i), sequence("A B C D C D L R", bpm=60))
        self.f.build()
        indexed, legacy = self.compare_modes(slower=True)
        m = indexed["metrics"]
        self.assertTrue(m["features_used"])
        self.assertGreater(m["seed_candidate_positions"], m["sequence_candidate_positions"])
        self.assertEqual(m["candidate_positions"], 1)
        self.assertEqual(m["charts_decoded"], 1)
        self.assertGreater(legacy["metrics"]["charts_decoded"], m["charts_decoded"])
        db = connect(self.f.db, readonly=True)
        db.execute("BEGIN")
        q = load_chart(db, "query")
        with patch("search_index.search.load_chart", wraps=load_chart) as loader:
            result = search(db, q, 0, 4, slower=True)
            self.assertEqual(loader.call_count, 1)
            self.assertEqual(result["results"][0]["candidate"]["chart_key"], "slow")
        db.close()

    def test_hold_prefilter_is_strict_only_and_end_only_events_still_checked(self):
        self.f.put("query", sequence("0:L^+A 0.25:B 0.5:C 1:L$"))
        self.f.put("tap", sequence("0:L+A 0.25:B 0.5:C", bpm=60))
        # Same onset state at every input; only an input-free hold end differs.
        self.f.put("late-release", sequence("0:L^+A 0.25:B 0.5:C 1.1:L$", bpm=60))
        self.f.build()
        indexed, _ = self.compare_modes(slower=True)
        self.assertEqual(indexed["results"], [])
        self.assertGreater(indexed["metrics"]["feature_rejections"].get("hold_state", 0), 0)
        self.assertEqual(indexed["metrics"]["charts_decoded"], 1)
        relaxed, _ = self.compare_modes(slower=True, hold_mode="relaxed")
        self.assertEqual({x["candidate"]["chart_key"] for x in relaxed["results"]}, {"tap", "late-release"})
        self.assertTrue(all(not x["structure"]["hold_conditions_match"] for x in relaxed["results"]))

    def test_boundary_holds_tolerances_chords_mirror_and_speed_bounds(self):
        texts = ["0:L^ 0.5:A+C 0.833333:B 1:C 1.2:L$ 1.5:R^+D 2:R$",
                 "0:L^ 0.5:A+C 0.833334:B 1:C 1.200001:L$ 1.5:R^+D 2:R$",
                 "0:R^ 0.5:B+D 0.833333:C 1:B 1.2:R$ 1.5:L^+A 2:L$"]
        self.f.put("query", sequence(texts[0]))
        for i, text in enumerate(texts):
            self.f.put("candidate-" + str(i), sequence(text, bpm=60 + 20 * i))
        self.f.build()
        for mode in ("strict", "relaxed"):
            for tolerance in (1e-8, 1e-5):
                for start, end in ((0, 4), (0.25, 2), (0.5, 1.5), (0.6, 2.5)):
                    self.compare_modes(start=start, end=end, hold_mode=mode, mirror=True,
                                       beat_tolerance=tolerance, speed_min=0.4, speed_max=0.9)

    def test_short_queries_and_long_duration_extra_inputs(self):
        self.f.put("query", sequence("0:A 0.5:B 1:C"))
        self.f.put("slow", sequence("0:A 0.5:B 1:C", bpm=60))
        self.f.put("extra-leading", sequence("0:R 0.25:A 0.75:B 1.25:C", bpm=60))
        self.f.put("extra-trailing", sequence("0:A 0.5:B 1:C 1.5:D", bpm=60))
        self.f.build()
        for end in (0.25, 0.75, 2, 4):
            for slower in (False, True):
                self.compare_modes(end=end, slower=slower)

    def test_serialized_thirds_and_nearby_endpoints_keep_original_boundary_semantics(self):
        q, _ = explicit_chart("R34R34", step=0.333333333333333, bpm=252, duration=3)
        self.f.put("query", q.data)
        self.f.put("slow", sequence("0:R 0.25:C 0.5:D 0.75:R 1:C 1.25:D 1.5:R", bpm=160))
        self.f.build()
        # A next input at the window edge must be treated identically to the
        # original algorithm, even when uniform beat scaling has floating error.
        for end in (1.999999999999998, 2.0, 2.000000000001):
            self.compare_modes(end=end, slower=True, beat_tolerance=1e-5)

    def test_legacy_db_partial_backfill_interruption_resume_and_snapshot(self):
        self.f.put("query", sequence("A B C"))
        self.f.put("slow", sequence("A B C", bpm=60))
        self.f.build()
        writer = connect(self.f.db)
        before_stats = stats(writer)
        before_sources = [tuple(r) for r in writer.execute("SELECT chart_key,sha256 FROM charts ORDER BY chart_key")]
        writer.execute("DROP TABLE onset_features")
        writer.execute("DROP TABLE feature_charts")
        writer.commit()
        writer.close()
        fallback, _ = self.compare_modes(slower=True)
        self.assertFalse(fallback["metrics"]["features_used"])
        self.assertEqual(fallback["metrics"]["retrieval"], "positional_intersection")
        def interrupt(key):
            if key == "slow":
                raise KeyboardInterrupt("partial migration")
        with self.assertRaises(KeyboardInterrupt):
            optimize(self.f.db, after_prepare=interrupt)
        reader = connect(self.f.db, readonly=True)
        reader.execute("BEGIN")
        self.assertFalse(feature_status(reader)["complete"])
        report = optimize(self.f.db)
        self.assertEqual((report["updated"], report["unchanged"]), (1, 1))
        self.assertFalse(feature_status(reader)["complete"])
        reader.close()
        again = optimize(self.f.db)
        self.assertEqual(again["updated"], 0)
        db = connect(self.f.db, readonly=True)
        self.assertTrue(feature_status(db)["complete"])
        self.assertEqual(stats(db), before_stats)
        self.assertEqual([tuple(r) for r in db.execute("SELECT chart_key,sha256 FROM charts ORDER BY chart_key")], before_sources)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM onset_features").fetchone()[0], before_stats["onsets"])
        db.close()
        indexed, _ = self.compare_modes(slower=True)
        self.assertEqual(indexed["results"], fallback["results"])

    def test_feature_rows_follow_changed_and_removed_sources_atomically(self):
        self.f.put("query", sequence("A B C"))
        self.f.put("slow", sequence("A B C D", bpm=60))
        self.f.build()
        self.f.put("slow", sequence("A B C D L R", bpm=60))
        self.f.build()
        db = connect(self.f.db, readonly=True)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM onset_features").fetchone()[0], 9)
        self.assertEqual(db.execute("SELECT source_sha256 FROM feature_charts WHERE chart_key='slow'").fetchone()[0],
                         db.execute("SELECT sha256 FROM charts WHERE chart_key='slow'").fetchone()[0])
        db.close()
        write_json(self.f.manifest, {"charts": [e for e in self.f.entries if e["chart_key"] == "query"]})
        self.f.build()
        db = connect(self.f.db, readonly=True)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM onset_features").fetchone()[0], 3)
        self.assertTrue(feature_status(db)["complete"])
        db.close()


if __name__ == "__main__":
    unittest.main()
