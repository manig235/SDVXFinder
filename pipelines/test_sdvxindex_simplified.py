"""Verify source selection, cache integrity, and protected-output boundaries."""
from contextlib import redirect_stderr
from pathlib import Path
import hashlib
import io
import json
import unittest

from pipelines.sdvxindex_simplified import PROJECT, layer_selection, main, png_info


class SiteSimplificationTests(unittest.TestCase):
    def test_source_indices_preserve_declared_order(self):
        sources = [f"https://sdvxindexasset.com/asset{i}.png" for i in range(5)]
        metadata = {"difficulties": [{"type": "maximum", "xlChartLayers": {"horizontal": {
            "sources": sources, "normal": {"normal": [0, 3]}, "simplified": {"normal": [4, 1]}
        }}}]}
        _, selections = layer_selection(metadata)
        self.assertEqual([r["index"] for r in selections["normal"]], [0, 3])
        self.assertEqual([r["url"] for r in selections["simplified"]], [sources[4], sources[1]])

    def test_non_png_response_rejected(self):
        with self.assertRaisesRegex(ValueError, "not a PNG"):
            png_info(b"<html>error</html>")

    def test_protected_output_overlap_rejected(self):
        sample = PROJECT / "samples/daisycutter-mxm"
        for relative in (".", "source", "source/nested", "full", "full/nested"):
            with self.subTest(output=relative), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["--sample", str(sample), "--output", str(sample / relative), "--offline"])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--sample", str(sample), "--offline", "--inline-output", str(sample / "full/chart-full.json")])

    def test_daisycutter_cache_complete_and_unchanged(self):
        sample = PROJECT / "samples/daisycutter-mxm"
        output = sample / "site-simplified"
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        metadata = json.loads((output / "source/song-metadata.json").read_text(encoding="utf-8"))
        _, selections = layer_selection(metadata)
        self.assertEqual(manifest["selections"], selections)
        self.assertEqual(len(manifest["files"]), 18)
        self.assertEqual(sum("simplified" in r["file"] for r in manifest["files"]), 6)
        for record in manifest["files"]:
            info = png_info((output / "source" / record["file"]).read_bytes())
            self.assertEqual(info["sha256"], record["sha256"])
            self.assertEqual(info["size"], [151, 18443])
        original = json.loads((sample / "source/manifest.json").read_text(encoding="utf-8"))
        for record in original["files"]:
            data = (sample / "source" / record["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), record["sha256"])


if __name__ == "__main__":
    unittest.main()
