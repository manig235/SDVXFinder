"""Make snapshot databases usable without writable WAL/SHM sidecar files."""

import sqlite3
import sys
from pathlib import Path

root = Path(sys.argv[1])
for relative in ("search_index/index.sqlite", "pattern_taxonomy/catalog.sqlite"):
    path = root / relative
    with sqlite3.connect(path) as db:
        before = db.execute("PRAGMA journal_mode").fetchone()[0]
        after = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if after != "delete":
            raise RuntimeError(f"Cannot prepare read-only database: {relative}")
        print(f"{relative}: {before} -> {after}")
