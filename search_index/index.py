"""Stable local import, atomic per-chart commits and a positional gram index."""
import hashlib
import json
import sqlite3
import time
import zlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from tools.database_paths import database_path, is_network_path, sqlite_uri

from . import INDEX_VERSION, TOKENIZER_VERSION
from .model import Chart, digest, dumps, gram
from .features import FEATURE_SCHEMA, feature_current, write_features

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS charts(
 chart_key TEXT PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT NOT NULL,
 import_fingerprint TEXT NOT NULL, identity_hash TEXT NOT NULL, song_identity TEXT NOT NULL,
 tokenizer_version TEXT NOT NULL, index_version TEXT NOT NULL,
 metadata TEXT NOT NULL, source BLOB NOT NULL, onsets INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS postings(
 signature TEXT NOT NULL, chart_key TEXT NOT NULL REFERENCES charts(chart_key) ON DELETE CASCADE,
 position INTEGER NOT NULL, PRIMARY KEY(signature,chart_key,position)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS postings_chart ON postings(chart_key);
CREATE TABLE IF NOT EXISTS import_log(chart_key TEXT PRIMARY KEY, state TEXT NOT NULL, detail TEXT NOT NULL);
"""


def stable_bytes(path):
    before = path.stat()
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size) or len(raw) != after.st_size:
        raise ValueError("file changed while being read: " + str(path))
    return raw


def read_json(path):
    return json.loads(stable_bytes(path).decode("utf-8-sig"))


def project_path(root, value):
    path = (root / value).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        raise ValueError("input path escapes project root: " + str(value))
    return path


def connect(path, readonly=False):
    path = database_path(path)
    if readonly:
        db = sqlite3.connect(sqlite_uri(path), uri=True, timeout=30)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(path), timeout=30)
        db.execute("PRAGMA journal_mode=" + ("DELETE" if is_network_path(path) else "WAL"))
        db.execute("PRAGMA synchronous=FULL")
        db.executescript(SCHEMA + FEATURE_SCHEMA)
        existing = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if existing and existing[0] != INDEX_VERSION:
            db.close()
            raise ValueError("incompatible DB schema; build into a new --db")
        db.execute("INSERT OR IGNORE INTO meta VALUES('schema',?)", (INDEX_VERSION,))
        db.execute("INSERT OR IGNORE INTO meta VALUES('generation','0')")
        db.commit()
    db.execute("PRAGMA foreign_keys=ON")
    db.row_factory = sqlite3.Row
    return db


def generation(db):
    return int(db.execute("SELECT value FROM meta WHERE key='generation'").fetchone()[0])


def bump(db):
    db.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")


def discover(root, manifest=None, samples=True):
    """Manifest is authoritative for listed paths, even if also found in samples."""
    root = Path(root).resolve()
    entries, listed, keys = [], set(), set()
    if manifest is not None and Path(manifest).exists():
        path = Path(manifest).resolve()
        for e in read_json(path)["charts"]:
            key = e["chart_key"]
            if key in keys:
                raise ValueError("duplicate manifest chart_key: " + key)
            if Path(key).name != key or "/" in key or "\\" in key:
                raise ValueError("unsafe manifest chart_key")
            keys.add(key)
            chart_path = project_path(root, e["chart_json"])
            listed.add(chart_path)
            entries.append({"key": key, "path": chart_path, "entry": e,
                            "status_path": path.parent / "status" / (key + ".json")})
    if samples:
        for path in sorted((root / "samples").glob("*/full/chart-full.json")):
            if path.resolve() not in listed:
                entries.append({"key": "sample:" + path.parent.parent.name, "path": path.resolve(),
                                "entry": {"chart_json": path.relative_to(root).as_posix()}, "status_path": None})
    return entries


def load_entry(root, item):
    """Return verified immutable bytes + metadata; recheck live status before commit."""
    status_path, entry = item["status_path"], item["entry"]
    if status_path and not status_path.exists():
        raise ValueError("status:missing")
    status_bytes = stable_bytes(status_path) if status_path else None
    status = json.loads(status_bytes.decode("utf-8-sig")) if status_bytes else None
    if status_bytes is not None and not isinstance(status, dict):
        raise ValueError("status must be a JSON object")
    if status is not None and status.get("status") != "success":
        raise ValueError("status:" + str(status.get("status", "missing")))
    raw = stable_bytes(item["path"])
    sha = hashlib.sha256(raw).hexdigest()
    if status is not None:
        if status.get("chart_sha256") != sha:
            raise ValueError("chart_sha256 mismatch or missing")
        if entry.get("chart_sha256", sha) != sha:
            raise ValueError("manifest chart_sha256 mismatch")
        if status.get("chart_json") and project_path(root, status["chart_json"]) != item["path"]:
            raise ValueError("status chart_json disagrees with manifest")
    validations = []
    if entry.get("validation_json"):
        validations.append(project_path(root, entry["validation_json"]))
    elif status_path is None:
        validations = [p for p in (item["path"].parent.parent / "validation.json",
                                   item["path"].parent / "validation-full.json") if p.exists()]
    validation_info = []
    for path in validations:
        vr = stable_bytes(path)
        vh = hashlib.sha256(vr).hexdigest()
        v = json.loads(vr.decode("utf-8-sig"))
        if not isinstance(v, dict):
            raise ValueError("validation must be a JSON object")
        if status and status.get("validation_sha256", vh) != vh:
            raise ValueError("validation_sha256 mismatch")
        if v.get("structural_errors") or v.get("errors"):
            raise ValueError("validation reports structural errors")
        if v.get("chip_count_matches_source") is False:
            raise ValueError("validation reports chip count mismatch")
        validation_info.append({"path": str(path.relative_to(root)), "sha256": vh,
                                "review_status": v.get("review_status", "unspecified")})
    if status_path is None and not validation_info:
        raise ValueError("sample has no saved structural validation")
    metadata = {"manifest_entry": entry, "status": status,
                "status_path": str(status_path.relative_to(root)) if status_path else None,
                "validation": validation_info, "chart_path": str(item["path"].relative_to(root)),
                "source_chart_sha256": sha, "origin": "manifest_success" if status else "samples_validated_snapshot"}
    if "songid" in entry:
        metadata["songid"] = entry["songid"]
    fingerprint = digest(metadata)
    return raw, sha, fingerprint, metadata, status_bytes


def update(db_path, root, manifest=None, samples=True, after_prepare=None):
    """after_prepare is an injectable interruption/race point for integration tests."""
    started = time.perf_counter()
    root = Path(root).resolve()
    entries = discover(root, manifest, samples)
    db = connect(db_path)
    report = {"started_at_utc": datetime.now(timezone.utc).isoformat(), "entries": len(entries),
              "updated": 0, "metadata_updated": 0, "features_updated": 0, "unchanged": 0, "deleted_or_excluded": 0, "excluded": [],
              "charts_read": 0, "source_bytes_read": 0, "tokenizer_version": TOKENIZER_VERSION,
              "index_version": INDEX_VERSION}
    try:
        desired = {item["key"] for item in entries}
        ledger = []
        with db:
            for row in db.execute("SELECT chart_key FROM charts").fetchall():
                if row[0] not in desired:
                    db.execute("DELETE FROM charts WHERE chart_key=?", (row[0],))
                    report["deleted_or_excluded"] += 1
                    bump(db)
        for item in entries:
            key = item["key"]
            try:
                raw, sha, fingerprint, metadata, status_bytes = load_entry(root, item)
                report["charts_read"] += 1
                report["source_bytes_read"] += len(raw)
                old = db.execute("SELECT sha256,import_fingerprint,tokenizer_version,index_version FROM charts WHERE chart_key=?", (key,)).fetchone()
                if old and (old["sha256"], old["tokenizer_version"], old["index_version"]) == (
                        sha, TOKENIZER_VERSION, INDEX_VERSION):
                    if old["import_fingerprint"] == fingerprint:
                        state = "unchanged"
                    else:
                        if hashlib.sha256(stable_bytes(item["path"])).hexdigest() != sha:
                            raise ValueError("chart changed before metadata commit")
                        if item["status_path"] and stable_bytes(item["status_path"]) != status_bytes:
                            raise ValueError("status changed before metadata commit")
                        with db:
                            db.execute("UPDATE charts SET path=?,import_fingerprint=?,metadata=? WHERE chart_key=?",
                                       (metadata["chart_path"], fingerprint, dumps(metadata), key))
                            bump(db)
                        state = "metadata_updated"
                    if not feature_current(db, key, sha):
                        chart = Chart(json.loads(raw.decode("utf-8-sig")), key, metadata)
                        if after_prepare:
                            after_prepare(key)
                        if hashlib.sha256(stable_bytes(item["path"])).hexdigest() != sha:
                            raise ValueError("chart changed before feature commit")
                        if item["status_path"] and stable_bytes(item["status_path"]) != status_bytes:
                            raise ValueError("status changed before feature commit")
                        with db:
                            write_features(db, chart, sha)
                        report["features_updated"] += 1
                else:
                    chart = Chart(json.loads(raw.decode("utf-8-sig")), key, metadata)
                    if after_prepare:
                        after_prepare(key)
                    # Do not publish bytes whose source/status changed during preparation.
                    if hashlib.sha256(stable_bytes(item["path"])).hexdigest() != sha:
                        raise ValueError("chart changed before commit")
                    if item["status_path"] and stable_bytes(item["status_path"]) != status_bytes:
                        raise ValueError("status changed before commit")
                    postings = [(gram(chart.onsets, i, n), key, i)
                                for i in range(len(chart.onsets)) for n in (1, 2, 3)
                                if i + n <= len(chart.onsets)]
                    with db:
                        db.execute("DELETE FROM charts WHERE chart_key=?", (key,))
                        db.execute("INSERT INTO charts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                   (key, metadata["chart_path"], sha, fingerprint, chart.identity_hash,
                                    chart.song_identity, TOKENIZER_VERSION, INDEX_VERSION,
                                    dumps(metadata), zlib.compress(raw), len(chart.onsets)))
                        db.executemany("INSERT INTO postings VALUES(?,?,?)", postings)
                        write_features(db, chart, sha)
                        bump(db)
                    state = "updated"
                report[state] += 1
                ledger.append((key, state, "verified"))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                detail = str(exc)
                report["excluded"].append({"chart_key": key, "reason": detail})
                if db.execute("SELECT 1 FROM charts WHERE chart_key=?", (key,)).fetchone():
                    with db:
                        deleted = db.execute("DELETE FROM charts WHERE chart_key=?", (key,)).rowcount
                        report["deleted_or_excluded"] += deleted
                        bump(db)
                ledger.append((key, "excluded", detail))
        report.update(stats(db))
        report["excluded_count"] = len(report["excluded"])
        report["excluded_reasons"] = dict(Counter(x["reason"] if x["reason"].startswith("status:") else
                                                 x["reason"].split(":")[0] for x in report["excluded"]))
        report["elapsed_seconds"] = time.perf_counter() - started
        with db:
            db.execute("DELETE FROM import_log")
            db.executemany("INSERT INTO import_log VALUES(?,?,?)", ledger)
            db.execute("INSERT OR REPLACE INTO meta VALUES('last_build',?)", (dumps(report),))
        db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        report["db_bytes"] = Path(db_path).stat().st_size
        report["elapsed_seconds"] = time.perf_counter() - started
        return report
    finally:
        db.close()


def stats(db):
    return {"generation": generation(db), "charts": db.execute("SELECT COUNT(*) FROM charts").fetchone()[0],
            "onsets": db.execute("SELECT COALESCE(SUM(onsets),0) FROM charts").fetchone()[0],
            "postings": db.execute("SELECT COUNT(*) FROM postings").fetchone()[0]}


def load_chart(db, key):
    row = db.execute("SELECT * FROM charts WHERE chart_key=?", (key,)).fetchone()
    if not row:
        raise ValueError("chart not indexed: " + key)
    return Chart(json.loads(zlib.decompress(row["source"]).decode("utf-8-sig")), key,
                 json.loads(row["metadata"]))
