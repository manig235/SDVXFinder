import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from search_index.catalog import CatalogCache, build_catalog
from search_index.index import connect
from search_index.tests.test_engine import Fixture, sequence


class CatalogTests(unittest.TestCase):
    def test_initial_date_ties_metadata_subsets_and_complete_remainder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixture = Fixture(root)
            for key in ("alpha", "beta", "gamma", "delta"):
                fixture.put(key, sequence("A B"))
            fixture.build()
            metadata_path, summary_path = root / "metadata.json", root / "summary.json"
            metadata = {"charts": {k: {"song_id": k, "jacket_url": "/jackets/" + k} for k in ("alpha", "beta", "gamma", "delta")},
                        "songs": {k: {"date": d, "bpm": "205"} for k, d in
                                  (("alpha", "2026-10-25"), ("beta", "2026-10-24"),
                                   ("gamma", "2026-10-24"), ("delta", "2026-10-23"))}}
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            summary_path.write_text("{}", encoding="utf-8")
            db = connect(fixture.db, readonly=True)
            try:
                built = build_catalog(db, metadata_path, summary_path)
                cache = CatalogCache(fixture.db)
                cache.path.write_text(json.dumps(built), encoding="utf-8")
                # A fresh process uses the prepared cache without expanding source charts.
                with patch("search_index.catalog.build_catalog", side_effect=AssertionError("slow DB scan")):
                    data = cache.get(db, metadata_path, summary_path)
                initial = cache.page(data, 0, 2, initial=True)
                self.assertEqual([c["key"] for c in initial["charts"]], ["alpha", "beta", "gamma"])
                self.assertEqual(set(initial["metadata"]["charts"]), {"alpha", "beta", "gamma"})
                self.assertEqual(set(initial["metadata"]["songs"]), {"alpha", "beta", "gamma"})
                rest = cache.page(data, initial["pagination"]["next_offset"], 10000)
                self.assertEqual([c["key"] for c in rest["charts"]], ["delta"])
                self.assertFalse(rest["pagination"]["has_more"])
                self.assertEqual(initial["summary"]["songs"], 4)
                self.assertEqual(len({c["key"] for c in initial["charts"] + rest["charts"]}), 4)
                self.assertEqual(cache.get(db, metadata_path, summary_path), data)
            finally:
                db.close()
            # Metadata edits and new index generations invalidate both cache levels.
            metadata["songs"]["delta"]["date"] = "2027-01-01"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            fixture.put("epsilon", sequence("C D"))
            fixture.build()
            db = connect(fixture.db, readonly=True)
            try:
                updated = cache.get(db, metadata_path, summary_path)
                self.assertEqual(updated["catalog"]["indexed"], 5)
                self.assertEqual(cache.page(updated, 0, 1, initial=True)["charts"][0]["key"], "delta")
                self.assertNotEqual(data["catalog"]["generation"], updated["catalog"]["generation"])
            finally:
                db.close()
