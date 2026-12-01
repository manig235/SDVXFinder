"""Exercise the HTTP interface with an isolated, real search index."""
import json
import gzip
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
from pathlib import Path

from search_index.index import connect, load_chart
from search_index.model import explicit_chart
from search_index.search import search
from search_index.tests.test_engine import Fixture, sequence
from search_index.web import Server, WEB_BEAT_TOLERANCE, run_query
from search_index.chart_preview import compact


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.fixture = Fixture(Path(cls.temp.name))
        data = sequence("A B C D", bpm=180)
        for m in data["measures"]:
            m["pixels_per_beat"] = 48
        cls.fixture.put("query", data)
        # Ganymede INF has an explicit null spacing in measure 42. Keep it
        # on the existing slow fixture to cover both preview and search APIs.
        slow = sequence("A B C D", bpm=120)
        slow["measures"][0]["pixels_per_beat"] = None
        cls.fixture.put("slow", slow)
        cls.fixture.build()
        cls.server = Server(("127.0.0.1", 0), cls.fixture.db)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, path, body=None, headers=None):
        return urllib.request.urlopen(urllib.request.Request(
            self.base + path, data=json.dumps(body).encode() if body is not None else None,
            headers=headers or {"Content-Type": "application/json"}), timeout=10)

    def test_catalog_detail_and_static_isolation(self):
        with self.request("/api/catalog") as response:
            data = json.load(response)
        self.assertEqual(data["indexed"], 2)
        self.assertEqual({x["title"] for x in data["charts"]}, {"query", "slow"})
        with self.request("/api/chart?key=query") as response:
            chart = json.load(response)
        self.assertEqual(chart["song"], "query")
        self.assertEqual(chart["points"][0]["new"], ["BT-A"])
        with self.request("/") as response:
            self.assertIn(b"Content-Security-Policy", str(response.headers).encode())
            self.assertIn(b"SDVX", response.read())
        for path in ("/../index.sqlite", "/search_index/index.sqlite", "/api/chart?key=missing"):
            with self.assertRaises(urllib.error.HTTPError):
                self.request(path)

    def test_local_jackets_cache_and_path_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            assets = Path(folder)
            jackets = assets / "jackets"
            jackets.mkdir()
            name = "a" * 64 + ".webp"
            image = b"RIFF\x04\x00\x00\x00WEBP"
            (jackets / name).write_bytes(image)
            (assets / "private.webp").write_bytes(b"private")
            with patch("search_index.web.ASSETS", assets):
                with self.request("/jackets/" + name) as response:
                    self.assertEqual(response.read(), image)
                    self.assertEqual(response.headers.get_content_type(), "image/webp")
                    self.assertEqual(response.headers["Cache-Control"], "public, max-age=86400")
                    self.assertNotIn("sdvxindex.com", response.headers["Content-Security-Policy"])
                for path in ("/jackets/../private.webp", "/jackets/%2e%2e/private.webp",
                             "/jackets/private.webp", "/jackets/" + "b" * 64 + ".webp"):
                    with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as error:
                        self.request(path)
                    self.assertEqual(error.exception.code, 404)

    def test_progressive_catalog_and_stale_generation(self):
        with self.request("/api/catalog?initial=1") as response:
            initial = json.load(response)
        self.assertEqual(initial["indexed"], 2)
        self.assertIn("metadata", initial)
        self.assertIn("summary", initial)
        offset = initial["pagination"]["next_offset"]
        with self.request("/api/catalog?offset=%s&limit=10000&generation=%s" % (offset, initial["generation"])) as response:
            rest = json.load(response)
        self.assertEqual({c["key"] for c in initial["charts"] + rest["charts"]}, {"query", "slow"})
        for query in ("offset=-1", "limit=0", "initial=10001", "offset=x", "generation=stale"):
            with self.subTest(query=query), self.assertRaises(urllib.error.HTTPError) as error:
                self.request("/api/catalog?" + query)
            self.assertEqual(error.exception.code, 400)

    def test_catalog_compression_negotiation(self):
        for accept, encoded in (("gzip", True), ("gzip;q=0.5", True), ("gzip;q=0", False)):
            with self.subTest(accept=accept), self.request("/api/catalog?initial=1", headers={"Accept-Encoding": accept}) as response:
                raw = response.read()
                self.assertEqual(response.headers.get("Content-Encoding") == "gzip", encoded)
                self.assertEqual(response.headers["Vary"], "Accept-Encoding")
                self.assertEqual(json.loads(gzip.decompress(raw) if encoded else raw)["indexed"], 2)

    def test_chart_search_equals_engine_and_keeps_generation(self):
        with self.request("/api/catalog") as response:
            before = json.load(response)["generation"]
        body = {"chart_key": "query", "start": "1:0", "end": "1:4", "slower": True}
        with self.request("/api/search", body) as response:
            actual = json.load(response)
        db = connect(self.fixture.db, readonly=True)
        try:
            db.execute("BEGIN")
            expected = search(db, load_chart(db, "query"), 0, 4, slower=True,
                              beat_tolerance=WEB_BEAT_TOLERANCE)
        finally:
            db.close()
        self.assertEqual(actual["query"], expected["query"])
        self.assertEqual(actual["results"], expected["results"])
        self.assertEqual([r["candidate"]["song"] for r in actual["results"]], ["slow"])
        with self.request("/api/catalog") as response:
            self.assertEqual(json.load(response)["generation"], before)

    def test_direct_sequence_equals_engine(self):
        with self.request("/api/search", {"mode": "sequence", "sequence": "A B C D", "bpm": 180}) as response:
            actual = json.load(response)
        db = connect(self.fixture.db, readonly=True)
        try:
            db.execute("BEGIN")
            chart, end = explicit_chart("A B C D", .25, 180)
            expected = search(db, chart, 0, end)
        finally:
            db.close()
        self.assertEqual(actual["results"], expected["results"])
        self.assertTrue(actual["results"])

    def test_song_pages_require_the_original_index_generation(self):
        body = {"mode": "sequence", "sequence": "A B C D", "bpm": 150,
                "unique_songs": True, "limit": 1}
        with self.request("/api/search", body) as response:
            first = json.load(response)
        self.assertEqual(first["pagination"]["total"], 2)
        self.assertEqual(len(first["results"]), 1)
        self.assertTrue(first["pagination"]["has_more"])
        with self.request("/api/search", {**body, "offset": first["pagination"]["next_offset"],
                          "expected_generation": first["metrics"]["generation"]}) as response:
            second = json.load(response)
        self.assertFalse(second["pagination"]["has_more"])
        self.assertNotEqual(first["results"][0]["song_identity"], second["results"][0]["song_identity"])
        self.assertEqual(first["query_preview"], second["query_preview"])
        invalid = [{"offset": 1}, {"offset": 1, "expected_generation": "stale"},
                   {"offset": -1}, {"offset": True}, {"offset": "1"}, {"offset": 1.5},
                   {"unique_songs": "true"},
                   {"offset": 1, "unique_songs": False, "expected_generation": first["metrics"]["generation"]}]
        for extra in invalid:
            with self.subTest(extra=extra), self.assertRaises(urllib.error.HTTPError) as error:
                self.request("/api/search", {**body, **extra})
            self.assertEqual(error.exception.code, 400)

    def test_preview_uses_selected_measures_and_shared_renderer(self):
        with self.request("/api/preview?key=query&start=1:0.25&end=1:0.75") as response:
            actual = json.load(response)
        self.assertEqual(actual["selection"], [.25, .75])
        self.assertEqual(actual["columns"][0]["chips"], [[0, 0], [1, .25], [2, .5], [3, .75]])
        self.assertEqual(actual["columns"][0]["measures"], [[1, 0, 4, 48]])
        self.assertEqual(actual["representation"], "normal_transcription_not_site_simplified")
        with self.request("/chart-renderer.js") as response:
            self.assertIn(b"function renderChart", response.read())
        with self.assertRaises(urllib.error.HTTPError):
            self.request("/api/preview?key=query&start=1:2&end=1:1")

    def test_comparison_preview_checks_search_snapshot(self):
        with self.request("/api/chart?key=query") as response:
            sha = json.load(response)["source_chart_sha256"]
        with self.request("/api/preview?key=query&start=1:0&end=1:1&sha=" + sha) as response:
            self.assertEqual(json.load(response)["selection"], [0, 1])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/preview?key=query&start=1:0&end=1:1&sha=stale")
        self.assertEqual(error.exception.code, 400)
        with self.request("/explorer.js") as response:
            self.assertEqual(response.headers.get_content_type(), "text/javascript")
            self.assertTrue(response.read())

    def test_preview_with_null_spacing_uses_display_default(self):
        with self.request("/api/preview?key=slow&start=1:0&end=1:4") as response:
            actual = json.load(response)
        self.assertEqual(actual["columns"][0]["measures"], [[1, 0, 4, 48]])
        with self.request("/api/search", {"chart_key": "slow", "start": "1:0", "end": "1:4"}) as response:
            self.assertEqual(json.load(response)["query_preview"]["columns"][0]["measures"], [[1, 0, 4, 48]])
        db = connect(self.fixture.db, readonly=True)
        try:
            self.assertIsNone(load_chart(db, "slow").measures[0]["pixels_per_beat"])
        finally:
            db.close()

    def test_invalid_queries_and_cross_origin_are_rejected(self):
        invalid = [
            {"chart_key": "query", "start": "1:3", "end": "1:2"},
            {"chart_key": "query", "start": "999:0", "end": "1:4"},
            {"mode": "sequence", "sequence": "A B", "bpm": "nan"},
            {"mode": "sequence", "sequence": "A B", "limit": 0},
            {"mode": "sequence", "sequence": "A B", "mirror": "false"},
        ]
        for body in invalid:
            with self.subTest(body=body), self.assertRaises(urllib.error.HTTPError) as error:
                self.request("/api/search", body)
            self.assertEqual(error.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/search", {}, {"Origin": "http://other.example"})
        self.assertEqual(error.exception.code, 403)


class RoundedRhythmRegressionTests(unittest.TestCase):
    def test_rounded_triplets_find_scaled_sixteenths_without_hiding_rhythm_changes(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            fixture = Fixture(Path(folder))
            # Same six inputs as the Last Resort / Pure Ruby regression,
            # with the source's six-decimal quarter-beat serialization.
            query = explicit_chart(
                "0:R 0.333333:4 0.666667:3 1:R 1.333333:4 1.666667:3",
                bpm=252, duration=2)[0].data
            fixture.put("query", query)
            fixture.put("scaled", explicit_chart("R43R43", step=.25, bpm=178,
                                                 duration=4)[0].data)
            fixture.put("changed-rhythm", explicit_chart(
                "0:R 0.25:4 0.5:3 0.75:R 1:4 1.26:3", bpm=178,
                duration=4)[0].data)
            fixture.build()
            db = connect(fixture.db, readonly=True)
            try:
                strict = search(db, load_chart(db, "query"), 0, 2, slower=True)
                self.assertNotIn("scaled", {r["candidate"]["chart_key"] for r in strict["results"]})
                actual = run_query(db, {"chart_key": "query", "start": "1:0",
                                        "end": "1:2", "slower": True})
                self.assertEqual({r["candidate"]["chart_key"] for r in actual["results"]}, {"scaled"})
                match = actual["results"][0]
                self.assertEqual(match["structure"]["match_kind"], "within_algorithm_tolerance")
                self.assertEqual(actual["query"]["button_points"][1]["q"], .333333)
            finally:
                db.close()


class AcceptedPreviewRegressionTests(unittest.TestCase):
    def test_payload_matches_accepted_comparison_cases(self):
        root = Path(__file__).resolve().parents[2]
        for sample, number in (("daisycutter-mxm", 1), ("feels-seasickness-mxm", 6)):
            with self.subTest(sample=sample):
                expected = json.loads((root / "benchmarks/json-render-preview-2026-10-24" / ("case-%d.json" % number)).read_text(encoding="utf-8"))
                data = json.loads((root / "samples" / sample / "full/chart-full.json").read_text(encoding="utf-8"))
                measures = [m for m in data["measures"] if expected["start"] <= m["quarter_beat_start"] < expected["end"]]
                self.assertEqual(compact(data, measures), expected)


if __name__ == "__main__":
    unittest.main()
