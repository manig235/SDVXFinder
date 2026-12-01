"""Build a compact OCI upload bundle from the current search app and DB snapshots."""

from __future__ import annotations

import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path


import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.database_paths import database_path, sqlite_uri

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "deploy" / "oci" / "dist" / "sdvx-helper-oci.tar.gz"
PYTHON_FILES = (
    "search_index/__init__.py",
    "tools/database_paths.py",
    "search_index/index.py",
    "search_index/model.py",
    "search_index/features.py",
    "search_index/search.py",
    "search_index/chart_preview.py",
    "search_index/pattern_browser.py",
    "search_index/similar.py",
    "search_index/web.py",
    "search_index/catalog.py",
    "pattern_taxonomy/__init__.py",
    "pattern_taxonomy/build.py",
)


def sqlite_snapshot(source: Path, destination: Path) -> None:
    src = sqlite3.connect(sqlite_uri(source), uri=True)
    try:
        dst = sqlite3.connect(destination)
        try:
            src.backup(dst)
            # A read-only service cannot create WAL/SHM sidecars beside the DB.
            dst.execute("PRAGMA journal_mode=DELETE")
        finally:
            dst.close()
    finally:
        src.close()


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    copied_sources = {}

    def tracked_copy(source, destination):
        source = Path(source)
        stat = source.stat()
        copied_sources[source] = (stat.st_size, stat.st_mtime_ns)
        return shutil.copy2(source, destination)

    with tempfile.TemporaryDirectory(prefix="sdvx-helper-oci-") as temp_name:
        stage = Path(temp_name) / "sdvx-helper"
        stage.mkdir()

        for relative in PYTHON_FILES:
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            tracked_copy(ROOT / relative, target)

        shutil.copytree(ROOT / "search_index" / "web_assets", stage / "search_index" / "web_assets", copy_function=tracked_copy)
        if (ROOT / "pattern_taxonomy" / "web_assets").exists():
            shutil.copytree(ROOT / "pattern_taxonomy" / "web_assets", stage / "pattern_taxonomy" / "web_assets", dirs_exist_ok=True, copy_function=tracked_copy)
        tracked_copy(ROOT / "pattern_taxonomy" / "taxonomy.json", stage / "pattern_taxonomy" / "taxonomy.json")
        tracked_copy(ROOT / "pattern_taxonomy" / "user-feedback.json", stage / "pattern_taxonomy" / "user-feedback.json")
        (stage / "tools").mkdir(parents=True, exist_ok=True)
        tracked_copy(ROOT / "tools" / "json-chart-renderer.js", stage / "tools" / "json-chart-renderer.js")
        (stage / "corpus").mkdir(parents=True, exist_ok=True)
        tracked_copy(ROOT / "corpus" / "build-summary-all.json", stage / "corpus" / "build-summary-all.json")
        sqlite_snapshot(database_path(ROOT / "search_index" / "index.sqlite"), stage / "search_index" / "index.sqlite")
        # Use the frozen DB and matching metadata to prepare the fast first page.
        import json
        import sys
        sys.path.insert(0, str(ROOT))
        from search_index.catalog import build_catalog
        from search_index.index import connect
        db = connect(stage / "search_index/index.sqlite", readonly=True)
        try:
            cache = build_catalog(db, stage / "search_index/web_assets/song-meta.json", stage / "corpus/build-summary-all.json")
            (stage / "search_index/catalog-cache.json").write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        finally:
            db.close()
        sqlite_snapshot(database_path(ROOT / "pattern_taxonomy" / "catalog.sqlite"), stage / "pattern_taxonomy" / "catalog.sqlite")
        shutil.copytree(ROOT / "deploy" / "oci", stage / "deploy" / "oci", ignore=shutil.ignore_patterns("dist", "__pycache__"), dirs_exist_ok=True, copy_function=tracked_copy)

        changed = [str(path.relative_to(ROOT)) for path, signature in copied_sources.items()
                   if (path.stat().st_size, path.stat().st_mtime_ns) != signature]
        if changed:
            raise RuntimeError("Source changed during packaging; rebuild: " + ", ".join(changed))

        with tarfile.open(OUTPUT, mode="w:gz", compresslevel=1) as bundle:
            bundle.add(stage, arcname="sdvx-helper")

    print("Created:", OUTPUT)
    print("Bytes:", OUTPUT.stat().st_size)


if __name__ == "__main__":
    main()
