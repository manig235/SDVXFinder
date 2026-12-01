"""Move primary SQLite databases to shared storage after verified copies.

Stop database builders and local web servers before running this command.
The copy phase retains originals; --remove-originals verifies them again.
"""
import argparse
from contextlib import closing
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.database_paths import DATABASES, ROOT, sqlite_uri, is_network_path


def sha256(path):
    digest = hashlib.sha256()
    if is_network_path(path):
        # Keep a few SMB reads in flight instead of paying a network round trip
        # for each serial read. Consume blocks in order and bound memory use.
        size, block_size = path.stat().st_size, 8 * 1024 * 1024

        def read_block(offset):
            length = min(block_size, size - offset)
            with path.open("rb") as stream:
                stream.seek(offset)
                block = stream.read(length)
            if len(block) != length:
                raise ValueError("Database size changed: " + str(path))
            return block

        offsets = iter(range(0, size, block_size))
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending = deque(pool.submit(read_block, offset)
                            for offset in [next(offsets, None) for _ in range(4)]
                            if offset is not None)
            while pending:
                digest.update(pending.popleft().result())
                offset = next(offsets, None)
                if offset is not None:
                    pending.append(pool.submit(read_block, offset))
        return digest.hexdigest()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--remove-originals", action="store_true")
    args = parser.parse_args()
    destination = args.destination.resolve()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Choose a storage directory outside the project")
    config = ROOT / "database-paths.local.json"
    if args.remove_originals:
        saved = json.loads(config.read_text(encoding="utf-8"))
        if Path(saved["database_root"]).resolve() != destination:
            raise ValueError("Destination differs from the configured storage")
        # Verify the entire set before removing any original.
        for row in saved["databases"]:
            for path in (ROOT / row["path"], destination / row["path"]):
                if path.exists() and sha256(path) != row["sha256"]:
                    raise ValueError("Database changed since migration: " + str(path))
            if not (destination / row["path"]).is_file():
                raise FileNotFoundError(row["path"])
        for row in saved["databases"]:
            source = ROOT / row["path"]
            if source.exists():
                before = source.stat()
                with closing(sqlite3.connect(source, timeout=1)) as db:
                    db.execute("BEGIN EXCLUSIVE")
                after = source.stat()
                wal = source.with_name(source.name + "-wal")
                if ((before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                        or (wal.exists() and wal.stat().st_size)):
                    raise ValueError("Original changed: " + str(source))
                source.unlink()
            print("Removed verified original:", row["path"], flush=True)
        return
    if config.exists():
        raise FileExistsError("Storage is already configured: " + str(config))
    records = []
    for relative in DATABASES:
        source, target = ROOT / relative, destination / relative
        if not source.is_file():
            raise FileNotFoundError(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".copying")
        if temporary.exists() and target.exists():
            raise FileExistsError(temporary)
        print("Copying:", relative, source.stat().st_size, "bytes", flush=True)
        with closing(sqlite3.connect(source, timeout=1)) as db:
            checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint and checkpoint[0]:
                raise RuntimeError("Database is busy: " + str(source))
            if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                raise RuntimeError("Cannot disable WAL for shared storage")
            db.execute("BEGIN EXCLUSIVE")
        # Close SQLite before byte copying. Its Windows lock byte lies inside
        # files larger than 1 GiB and blocks ordinary file reads at that offset.
        before = source.stat()
        if not target.exists() and not temporary.exists():
            shutil.copyfile(source, temporary)
        candidate = target if target.exists() else temporary
        source_hash = sha256(source)
        after = source.stat()
        wal = source.with_name(source.name + "-wal")
        if ((before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                or (wal.exists() and wal.stat().st_size)):
            raise ValueError("Source changed while copying: " + relative)
        if sha256(candidate) != source_hash:
            raise ValueError("Copy checksum mismatch: " + relative)
        # The SHA proves the two files are byte-identical. Scan those same bytes
        # locally: page-by-page integrity scans over SMB incur huge latency.
        with closing(sqlite3.connect(sqlite_uri(source), uri=True)) as copy:
            check = copy.execute("PRAGMA quick_check").fetchall()
            if check != [("ok",)]:
                raise ValueError((relative, check))
        if candidate == temporary:
            temporary.replace(target)
        records.append({"path": relative, "bytes": target.stat().st_size,
                        "sha256": source_hash, "quick_check": "ok"})
        print("Verified:", relative, source_hash, flush=True)
    pending = config.with_suffix(".json.tmp")
    pending.write_text(json.dumps({"database_root": str(destination), "databases": records},
                                  ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(config)
    print("Configured:", config, "(originals retained until verification)", flush=True)


if __name__ == "__main__":
    main()
