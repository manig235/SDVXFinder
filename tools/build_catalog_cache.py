"""Prebuild the small library cache before deploying an index or restarting."""
import argparse
import json
from pathlib import Path

from search_index.catalog import build_catalog
from search_index.index import connect

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.root
    db = connect(root / "search_index/index.sqlite", readonly=True)
    try:
        db.execute("BEGIN")
        result = build_catalog(db, root / "search_index/web_assets/song-meta.json", root / "corpus/build-summary-all.json")
    finally:
        db.close()
    target = root / "search_index/catalog-cache.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(target)
    print(json.dumps({"charts": result["catalog"]["indexed"], "generation": result["catalog"]["generation"],
                      "bytes": target.stat().st_size}))


if __name__ == "__main__":
    main()
