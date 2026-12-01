import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from search_index.index import connect, generation, load_chart, stats, update
from search_index.model import Chart, explicit_chart
from search_index.search import search

PROJECT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def sequence(text, bpm=120, duration=4):
    return explicit_chart(text, bpm=bpm, duration=duration)[0].data


class Fixture:
    def __init__(self, root):
        self.root, self.entries = Path(root), []
        self.manifest = self.root / "corpus/manifest.json"
        self.db = self.root / "index.sqlite"

    def put(self, key, data, state="success", bad_hash=False):
        chart = self.root / "data" / key / "chart.json"
        validation = chart.with_name("validation.json")
        write_json(chart, {**data, "song": key})
        write_json(validation, {"structural_errors": [], "review_status": "pending_user"})
        entry = {"chart_key": key, "chart_json": chart.relative_to(self.root).as_posix(),
                 "validation_json": validation.relative_to(self.root).as_posix()}
        self.entries = [e for e in self.entries if e["chart_key"] != key] + [entry]
        write_json(self.manifest, {"charts": self.entries})
        write_json(self.root / "corpus/status" / (key + ".json"),
                   {"status": state, "chart_json": entry["chart_json"],
                    "chart_sha256": "bad" if bad_hash else hashlib.sha256(chart.read_bytes()).hexdigest()})

    def build(self, **kwargs):
        return update(self.db, self.root, self.manifest, samples=False, **kwargs)

    def run(self, key="query", start=0, end=4, **kwargs):
        db = connect(self.db, readonly=True)
        try:
            db.execute("BEGIN")
            chart = load_chart(db, key)
            return search(db, chart, start, end, limit=0, **kwargs)
        finally:
            db.close()


def keys(result):
    return {r["candidate"]["chart_key"] for r in result["results"]}


def locations(result):
    return {(r["candidate"]["chart_key"], r["candidate"]["start"]["quarter_beat"],
             r["candidate"]["end"]["quarter_beat"], r["mirrored"]) for r in result["results"]}


class SemanticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / "tests")
        self.f = Fixture(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_slower_tempo_and_strict_fx_vs_relaxed_explanation(self):
        text = "0:L^+R^+C 0.25:B 0.5:A 0.75:B 1:C 1.25:D 2:L$+R$"
        self.f.put("query", sequence(text))
        self.f.put("slow", sequence(text, bpm=60))
        self.f.put("no-fx", sequence("0:L+R+C 0.25:B 0.5:A 0.75:B 1:C 1.25:D", bpm=60))
        self.f.build()
        strict = self.f.run(slower=True)
        self.assertEqual(keys(strict), {"slow"})
        slow = strict["results"][0]
        self.assertTrue(slow["structure"]["hold_conditions_match"])
        self.assertEqual(slow["speed"]["per_interval_rate_ratios"], [0.5] * 5)
        relaxed = self.f.run(slower=True, hold_mode="relaxed")
        self.assertEqual(keys(relaxed), {"slow", "no-fx"})
        changed = next(r for r in relaxed["results"] if r["candidate"]["chart_key"] == "no-fx")
        self.assertFalse(changed["structure"]["hold_conditions_match"])
        self.assertTrue(changed["structure"]["differences"])
        self.assertIn("transition_missing", {d["kind"] for d in changed["structure"]["differences"]})

    def test_inherited_holds_end_without_input_and_restart(self):
        text = "0:L^ 1:A 1.5:L$ 1.75:L^ 2:B 3:L$"
        self.f.put("query", sequence(text))
        self.f.put("slow", sequence(text, bpm=80))
        self.f.put("unbroken", sequence("0:L^ 1:A 1.75:L 2:B 3:L$", bpm=80))
        self.f.build()
        result = self.f.run(start=0.5, end=3, slower=True)
        self.assertEqual(keys(result), {"slow"})
        p = result["query"]
        self.assertEqual(p["initial_held"], ["FX-L"])
        self.assertTrue(any(x["q"] == 1.5 and not x["new"] and x["ends"] for x in p["button_points"]))
        self.assertTrue(any(x["q"] == 3 and x["ends"] for x in p["button_points"]))
        self.assertIn("holds:explicit-hold-0", p["source_event_ids"])

    def test_simultaneous_and_small_offsets_are_not_quantized(self):
        self.f.put("query", sequence("0:L^ 1:A 1.001:L$ 2:B"))
        self.f.put("same-slow", sequence("0:L^ 1:A 1.001:L$ 2:B", bpm=60))
        self.f.put("simultaneous", sequence("0:L^ 1:A+L$ 2:B", bpm=60))
        self.f.put("different-small-offset", sequence("0:L^ 1:A 1.002:L$ 2:B", bpm=60))
        self.f.build()
        result = self.f.run(slower=True)
        self.assertEqual(keys(result), {"same-slow"})
        self.assertEqual(len(result["query"]["button_points"]), 4)
        tolerant = self.f.run(slower=True, beat_tolerance=0.0011)
        self.assertIn("different-small-offset", keys(tolerant))
        match = next(r for r in tolerant["results"] if r["candidate"]["chart_key"] == "different-small-offset")
        self.assertEqual(match["structure"]["match_kind"], "within_algorithm_tolerance")
        self.assertAlmostEqual(match["structure"]["max_alignment_residual_query_beats"], 0.001)
        # simultaneous release changes held state at input, even with a permissive offset tolerance
        self.assertNotIn("simultaneous", keys(tolerant))
        self.f.put("chord", sequence("0:L^ 1:A+B 1.001:L$ 2:B", bpm=60))
        self.f.build()
        self.assertNotIn("chord", keys(self.f.run(hold_mode="relaxed")))

    def test_mirror_is_explicit_and_does_not_permute_fx_with_bt(self):
        self.f.put("query", sequence("A B L C"))
        self.f.put("mirrored", sequence("D C R B", bpm=60))
        self.f.put("permuted", sequence("L B A C", bpm=60))
        self.f.build()
        self.assertEqual(keys(self.f.run(slower=True)), set())
        result = self.f.run(slower=True, mirror=True)
        self.assertEqual(keys(result), {"mirrored"})
        self.assertTrue(result["results"][0]["mirrored"])

    def test_tempo_changes_and_rests_cannot_hide_faster_intervals(self):
        q = sequence("0:A 0.25:B 2:C 3:D")
        c = copy.deepcopy(q)
        c["tempo_events"] = [{**q["tempo_events"][0], "bpm": 60},
                             {"measure": 1, "beat_offset": 2, "quarter_beat": 2,
                              "seconds_from_chart_start": 2, "bpm": 240}]
        def retime(obj):
            if isinstance(obj, dict):
                if "quarter_beat" in obj and "seconds_from_chart_start" in obj:
                    t = obj["quarter_beat"]
                    obj["seconds_from_chart_start"] = t if t <= 2 else 2 + (t - 2) * 0.25
                for x in obj.values():
                    retime(x)
            elif isinstance(obj, list):
                for x in obj:
                    retime(x)
        retime(c)
        self.f.put("query", q)
        self.f.put("mixed", c)
        self.f.build()
        result = self.f.run()
        self.assertEqual(keys(result), {"mixed"})
        s = result["results"][0]["speed"]
        self.assertEqual(s["relation"], "mixed_local_speeds")
        self.assertEqual(s["per_interval_rate_ratios"], [0.5, 0.5, 2])
        self.assertEqual(s["candidate"]["new_input_intervals"][1]["beats"], 1.75)
        self.assertEqual(keys(self.f.run(slower=True)), set())
        self.assertEqual(keys(self.f.run(speed_max=1)), set())
        self.assertEqual(keys(self.f.run(speed_min=0.4, speed_max=2.1)), {"mixed"})

    def test_cross_measure_variable_meter_and_uniform_beat_scale(self):
        self.f.put("query", sequence("2.5:A 3:B 3.5:C 4:D", duration=5))
        self.f.put("slow", sequence("1:A 2:B 3:C 4:D", bpm=120, duration=6))
        self.f.build()
        result = self.f.run(start=2.5, end=5, slower=True)
        self.assertEqual(keys(result), {"slow"})
        self.assertEqual(result["results"][0]["structure"]["beat_scale_candidate_over_query"], 2)
        self.assertEqual(result["results"][0]["candidate"]["end"]["quarter_beat"], 6)
        d = sequence("2.5:A 3:B 4:C", duration=6)
        d["measures"] = [{"measure": 1, "quarter_beat_start": 0, "beats_per_measure": 3},
                         {"measure": 2, "quarter_beat_start": 3, "beats_per_measure": 5}]
        chart = Chart(d)
        self.assertEqual(chart.locate(4)["measure"], 2)
        self.assertEqual(chart.position("2:1"), 4)

    def test_knob_context_filter_and_additional_burden(self):
        q = sequence("A B C D")
        c = sequence("A B C D", bpm=60)
        c["knob_connections"] = [{"id": "connection", "knob": "right",
                                   "start": {"quarter_beat": 0.1, "seconds_from_chart_start": 0.1},
                                   "end": {"quarter_beat": 0.2, "seconds_from_chart_start": 0.2}}]
        self.f.put("query", q)
        self.f.put("knob-between-inputs", c)
        self.f.build()
        result = self.f.run(slower=True)
        self.assertTrue(result["results"][0]["knob_context"]["candidate_additional_knob_activity"])
        self.assertEqual(keys(self.f.run(knob="none")), set())
        self.assertEqual(keys(self.f.run(knob="same")), set())
        # Original path geometry still exposes activity if connections are absent.
        c["knob_connections"] = []
        c["knob_paths"] = [{"id": "path", "knob": "right", "points": [
            {"quarter_beat": 0.1, "seconds_from_chart_start": 0.1, "position": 0},
            {"quarter_beat": 0.2, "seconds_from_chart_start": 0.2, "position": 1}]}]
        self.f.put("path-only", c)
        self.f.build()
        self.assertNotIn("path-only", keys(self.f.run(knob="none")))

    def test_duplicate_collections_and_source_range_exclusion(self):
        d = sequence("0:A 0.25:B 0.5:C 0.75:D 2:A 2.25:B 2.5:C 2.75:D")
        self.f.put("query", d)
        copy_data = copy.deepcopy(d)
        for chip in copy_data["chips"]:
            chip["id"] += "-recollected"
        self.f.put("duplicate-different-title", copy_data)
        self.f.build()
        self.assertEqual(keys(self.f.run(start=0, end=1)), set())
        result = self.f.run(start=0, end=1, allow_same_song=True)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["candidate"]["start"]["quarter_beat"], 2)

    def test_multiple_lengths_and_short_queries_match_oracle(self):
        for i, text in enumerate(("A B C A B C D", "A B C D A B C", "D C B A A B C", "A+C B C D")):
            self.f.put("q" + str(i), sequence(text, bpm=80 + i * 20))
        self.f.build()
        for end in (0.25, 0.5, 0.75, 1, 1.75):
            for mode in ("strict", "relaxed"):
                a = self.f.run(key="q0", end=end, include_self=True, mirror=True, hold_mode=mode)
                b = self.f.run(key="q0", end=end, include_self=True, mirror=True, hold_mode=mode, exhaustive=True)
                self.assertEqual(locations(a), locations(b))

    def test_result_limit_preserves_total_count_and_ranking(self):
        self.f.put("query", sequence("A B C D"))
        for i in range(8):
            self.f.put("slow-" + str(i), sequence("A B C D", bpm=60 + i * 5))
        self.f.build()
        all_results = self.f.run(slower=True)
        db = connect(self.f.db, readonly=True)
        db.execute("BEGIN")
        limited = search(db, load_chart(db, "query"), 0, 4, slower=True, limit=2)
        db.close()
        self.assertEqual(limited["metrics"]["matches_before_limit"], 8)
        self.assertEqual(limited["results"], all_results["results"][:2])


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / "tests")
        self.f = Fixture(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_status_hash_invalid_json_exclusion_and_no_sample_bypass(self):
        self.f.put("good", sequence("A B C"))
        self.f.put("failed", sequence("A B C"), state="failed")
        self.f.put("running", sequence("A B C"), state="running")
        self.f.put("hash", sequence("A B C"), bad_hash=True)
        self.f.put("broken", sequence("A B C"))
        broken_path = self.f.root / "data/broken/chart.json"
        broken_path.write_text('{"schema_version":', encoding="utf-8")
        write_json(self.f.root / "corpus/status/broken.json", {"status": "success",
                   "chart_sha256": hashlib.sha256(broken_path.read_bytes()).hexdigest()})
        report = self.f.build()
        self.assertEqual(report["charts"], 1)
        self.assertEqual(report["excluded_count"], 4)
        # Missing status must not import a manifest-listed sample via fallback discovery.
        e = self.f.entries[0]
        target = self.f.root / "samples/good/full/chart-full.json"
        write_json(target, sequence("A B C"))
        write_json(target.parent / "validation-full.json", {"structural_errors": []})
        e["chart_json"] = target.relative_to(self.f.root).as_posix()
        write_json(self.f.manifest, {"charts": [e]})
        (self.f.root / "corpus/status/good.json").unlink()
        report = update(self.f.db, self.f.root, self.f.manifest, samples=True)
        self.assertEqual(report["charts"], 0)

    def test_incremental_change_delete_exclude_and_version(self):
        self.f.put("a", sequence("A B C"))
        self.f.put("b", sequence("D C B"))
        self.assertEqual(self.f.build()["updated"], 2)
        with patch("search_index.index.Chart") as tokenizer:
            self.assertEqual(self.f.build()["unchanged"], 2)
            tokenizer.assert_not_called()
        status_path = self.f.root / "corpus/status/a.json"
        status = json.loads(status_path.read_text(encoding="utf-8"))
        write_json(status_path, {**status, "review_status": "review_note_changed"})
        with patch("search_index.index.Chart") as tokenizer:
            self.assertEqual(self.f.build()["metadata_updated"], 1)
            tokenizer.assert_not_called()
        self.f.put("a", sequence("A B D"))
        r = self.f.build()
        self.assertEqual((r["updated"], r["unchanged"]), (1, 1))
        db = connect(self.f.db)
        with db:
            db.execute("UPDATE charts SET tokenizer_version='old' WHERE chart_key='b'")
        db.close()
        self.assertEqual(self.f.build()["updated"], 1)
        write_json(self.f.manifest, {"charts": [self.f.entries[0]]})
        self.assertEqual(self.f.build()["deleted_or_excluded"], 1)
        key = self.f.entries[0]["chart_key"]
        write_json(self.f.root / "corpus/status" / (key + ".json"), {"status": "failed"})
        r = self.f.build()
        self.assertEqual(r["charts"], 0)
        db = connect(self.f.db, readonly=True)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 0)
        db.close()

    def test_interruption_resume_has_no_duplicate_postings(self):
        self.f.put("a", sequence("A B C"))
        self.f.put("b", sequence("D C B"))
        def interrupt(key):
            if key == "b":
                raise KeyboardInterrupt("simulated process cancellation before commit")
        with self.assertRaises(KeyboardInterrupt):
            self.f.build(after_prepare=interrupt)
        r = self.f.build()
        self.assertEqual((r["charts"], r["updated"], r["unchanged"]), (2, 1, 1))
        again = self.f.build()
        self.assertEqual(again["postings"], r["postings"])
        self.assertEqual(again["generation"], r["generation"])

    def test_live_source_status_race_is_not_committed(self):
        self.f.put("a", sequence("A B C"))
        def race(key):
            write_json(self.f.root / "corpus/status/a.json", {"status": "running"})
        r = self.f.build(after_prepare=race)
        self.assertEqual(r["charts"], 0)
        self.assertIn("status changed before commit", r["excluded"][0]["reason"])

    def test_transaction_failure_preserves_old_chart_and_postings(self):
        self.f.put("a", sequence("A B C"))
        self.f.build()
        db = connect(self.f.db)
        old = db.execute("SELECT sha256 FROM charts WHERE chart_key='a'").fetchone()[0]
        old_count = stats(db)["postings"]
        db.execute("CREATE TRIGGER injected_failure BEFORE INSERT ON postings BEGIN SELECT RAISE(ABORT,'injected transaction failure'); END")
        db.commit()
        db.close()
        self.f.put("a", sequence("A B D"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.f.build()
        db = connect(self.f.db)
        self.assertEqual(db.execute("SELECT sha256 FROM charts WHERE chart_key='a'").fetchone()[0], old)
        self.assertEqual(stats(db)["postings"], old_count)
        db.execute("DROP TRIGGER injected_failure")
        db.commit()
        db.close()
        self.assertEqual(self.f.build()["updated"], 1)

    def test_wal_reader_keeps_consistent_old_generation_during_update(self):
        self.f.put("a", sequence("A B C"))
        self.f.build()
        reader = connect(self.f.db, readonly=True)
        reader.execute("BEGIN")
        old_generation = generation(reader)
        old_hash = reader.execute("SELECT sha256 FROM charts").fetchone()[0]
        self.f.put("a", sequence("A B D"))
        r = self.f.build()
        self.assertEqual(generation(reader), old_generation)
        self.assertEqual(reader.execute("SELECT sha256 FROM charts").fetchone()[0], old_hash)
        reader.close()
        self.assertGreater(r["generation"], old_generation)


class PublicRegressionTests(unittest.TestCase):
    def test_dyscontrolled_half_measure_same_song_scope(self):
        path = PROJECT.parent / "samples/dyscontrolled-galaxy-mxm/full/chart-full.json"
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        with tempfile.TemporaryDirectory(dir=PROJECT / "tests") as temporary:
            fixture = Fixture(temporary)
            fixture.put("dyscontrolled", data)
            fixture.build()
            excluded = fixture.run(key="dyscontrolled", start=60, end=62)
            included = fixture.run(key="dyscontrolled", start=60, end=62, allow_same_song=True)
            self.assertEqual(excluded["results"], [])
            self.assertEqual([(r["candidate"]["start"]["measure"],
                               r["candidate"]["start"]["beat_offset"],
                               r["candidate"]["end"]["beat_offset"])
                              for r in included["results"]], [(54, 0, 2)])
            self.assertTrue(included["results"][0]["structure"]["hold_conditions_match"])

    def test_dyscontrolled_16_54_original_transcription(self):
        path = PROJECT.parent / "samples/dyscontrolled-galaxy-mxm/full/chart-full.json"
        chart = Chart(json.loads(path.read_text(encoding="utf-8-sig")), "original")
        from search_index.search import compare
        a, b = chart.phrase(60, 64), chart.phrase(212, 216)
        match = compare(a, b, 1, False, "strict", 1e-8)
        self.assertIsNotNone(match)
        self.assertEqual(a["onsets"][0]["starts"], ["FX-L", "FX-R"])
        self.assertEqual(b["onsets"][0]["starts"], ["FX-L", "FX-R"])
        self.assertEqual(len(a["onsets"]), 22)
        self.assertEqual(chart.data["review_status"], "pending_user")


if __name__ == "__main__":
    unittest.main()
