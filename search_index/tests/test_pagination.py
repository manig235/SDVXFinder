"""Song grouping must preserve the best match before applying page boundaries."""
import tempfile
import unittest
from pathlib import Path

from search_index.index import connect, load_chart
from search_index.search import search
from search_index.tests.test_engine import Fixture, sequence


class SongPaginationTests(unittest.TestCase):
    def test_pages_equal_grouped_unbounded_ranking_including_late_best_match(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            fixture = Fixture(folder)
            fixture.put("query", sequence("A B C D", bpm=180, duration=1))
            # Two difficulties and two matching phrases per song. A better
            # chart for the first song arrives after bounded retention prunes it.
            for song in range(12):
                for difficulty in (3, 5):
                    data = sequence("A B C D A B C D", bpm=60 + song * 5 + difficulty)
                    data["source_url"] = "https://sdvxindex.com/s/%04d/%d/" % (song + 1, difficulty)
                    fixture.put("song-%02d-%d" % (song, difficulty), data)
            best = sequence("A B C D A B C D", bpm=180)
            best["source_url"] = "https://sdvxindex.com/s/0001/6/"
            fixture.put("z-best", best)
            fixture.build()
            db = connect(fixture.db, readonly=True)
            try:
                db.execute("BEGIN")
                chart = load_chart(db, "query")
                raw = search(db, chart, 0, 1, limit=0)
                oracle = {}
                for result in raw["results"]:
                    identity = load_chart(db, result["candidate"]["chart_key"]).song_identity
                    oracle.setdefault(identity, {**result, "song_identity": identity})
                expected = list(oracle.values())
                self.assertEqual(len(expected), 12)
                self.assertEqual(expected[0]["candidate"]["chart_key"], "z-best")
                self.assertGreater(raw["metrics"]["matches_before_limit"], 12)
                actual = []
                for offset in range(0, 12, 2):
                    page = search(db, chart, 0, 1, unique_songs=True, offset=offset, limit=2)
                    actual.extend(page["results"])
                    self.assertEqual(page["results"], expected[offset:offset + 2])
                    self.assertEqual(page["pagination"], {
                        "offset": offset, "limit": 2, "total": 12,
                        "has_more": offset < 10, "next_offset": offset + 2 if offset < 10 else None})
                    self.assertEqual(page["metrics"]["matched_songs"], 12)
                    self.assertEqual(page["metrics"]["matches_before_limit"], raw["metrics"]["matches_before_limit"])
                self.assertEqual(actual, expected)
                self.assertEqual(len({r["song_identity"] for r in actual}), 12)
                end = search(db, chart, 0, 1, unique_songs=True, offset=20, limit=2)
                self.assertEqual(end["results"], [])
                self.assertFalse(end["pagination"]["has_more"])
                all_songs = search(db, chart, 0, 1, unique_songs=True, limit=0)
                self.assertEqual(all_songs["results"], expected)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
