"""Lossless onset columns used to reject candidates before decoding source charts.

These are necessary conditions only. End-only hold transitions, knob geometry and
the complete phrase are still checked against the original verified chart.
"""
import time
from collections import Counter
from pathlib import Path

from . import TOKENIZER_VERSION
from .model import EPS, LANES, mirror_lanes

FEATURE_VERSION = "1.0.0"
BITS = {lane: 1 << i for i, lane in enumerate(LANES)}
FIELDS = ("chips", "starts", "ends", "before", "after")
FEATURE_SCHEMA = """
CREATE TABLE IF NOT EXISTS feature_charts(
 chart_key TEXT PRIMARY KEY REFERENCES charts(chart_key) ON DELETE CASCADE,
 source_sha256 TEXT NOT NULL, tokenizer_version TEXT NOT NULL,
 feature_version TEXT NOT NULL, chart_end REAL NOT NULL, onset_count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS onset_features(
 chart_key TEXT NOT NULL REFERENCES feature_charts(chart_key) ON DELETE CASCADE,
 position INTEGER NOT NULL, q REAL NOT NULL, seconds REAL NOT NULL,
 chips INTEGER NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
 held_before INTEGER NOT NULL, held_after INTEGER NOT NULL,
 PRIMARY KEY(chart_key,position)) WITHOUT ROWID;
"""


def mask(lanes):
    value = 0
    for lane in lanes:
        value |= BITS[lane]
    return value


def feature_current(db, key, sha):
    row = db.execute("SELECT source_sha256,tokenizer_version,feature_version FROM feature_charts WHERE chart_key=?", (key,)).fetchone()
    return row is not None and tuple(row) == (sha, TOKENIZER_VERSION, FEATURE_VERSION)


def feature_status(db):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='feature_charts'").fetchone()
    total = db.execute("SELECT COUNT(*) FROM charts").fetchone()[0]
    ready = 0
    if exists:
        ready = db.execute("""SELECT COUNT(*) FROM charts c JOIN feature_charts f USING(chart_key)
            WHERE f.source_sha256=c.sha256 AND f.tokenizer_version=c.tokenizer_version
              AND f.tokenizer_version=? AND f.feature_version=?""", (TOKENIZER_VERSION, FEATURE_VERSION)).fetchone()[0]
    return {"version": FEATURE_VERSION, "ready_charts": ready, "total_charts": total,
            "complete": bool(exists) and ready == total}


def write_features(db, chart, sha):
    """Caller owns the transaction, including the original chart/postings update."""
    key = chart.key
    db.execute("DELETE FROM feature_charts WHERE chart_key=?", (key,))
    db.execute("INSERT INTO feature_charts VALUES(?,?,?,?,?,?)",
               (key, sha, TOKENIZER_VERSION, FEATURE_VERSION, chart.end, len(chart.onsets)))
    db.executemany("INSERT INTO onset_features VALUES(?,?,?,?,?,?,?,?,?)",
                   ((key, i, p["q"], p["seconds"], *(mask(p[k]) for k in FIELDS))
                    for i, p in enumerate(chart.onsets)))


def optimize(db_path, after_prepare=None):
    """Backfill from immutable, SHA-verified DB sources; never touches corpus files."""
    from .index import connect, load_chart, generation
    started = time.perf_counter()
    db = connect(db_path)
    report = {"updated": 0, "unchanged": 0, "skipped_changed": [], "onsets_written": 0,
              "feature_version": FEATURE_VERSION, "source": "verified_indexed_source_snapshot",
              "db_bytes_before": Path(db_path).stat().st_size}
    try:
        catalog = db.execute("SELECT chart_key,sha256,tokenizer_version FROM charts ORDER BY chart_key").fetchall()
        for row in catalog:
            key, sha, version = row
            if version != TOKENIZER_VERSION:
                raise ValueError("run update before optimize: tokenizer version differs for " + key)
            if feature_current(db, key, sha):
                report["unchanged"] += 1
                continue
            chart = load_chart(db, key)
            if after_prepare:
                after_prepare(key)
            db.execute("BEGIN IMMEDIATE")
            try:
                current = db.execute("SELECT sha256,tokenizer_version FROM charts WHERE chart_key=?", (key,)).fetchone()
                if current is None or tuple(current) != (sha, version):
                    db.rollback()
                    report["skipped_changed"].append(key)
                    continue
                write_features(db, chart, sha)
                db.commit()
            except BaseException:
                db.rollback()
                raise
            report["updated"] += 1
            report["onsets_written"] += len(chart.onsets)
        report["status"] = feature_status(db)
        report["source_generation"] = generation(db)
        db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        report["db_bytes_after"] = Path(db_path).stat().st_size
        report["elapsed_seconds"] = time.perf_counter() - started
        return report
    finally:
        db.close()


def filter_candidates(db, candidates, query, *, hold_mode, tolerance, slower, speed_min, speed_max):
    """Read only a few onset rows per position. No time quantization or averages."""
    qo = query["onsets"]
    n = len(qo)
    query_masks = {flip: [tuple(mask(mirror_lanes(p[k]) if flip else p[k]) for k in FIELDS)
                         for p in qo] for flip in (False, True)}
    query_gaps = [b["seconds"] - a["seconds"] for a, b in zip(qo, qo[1:])]
    chart_ends = {r[0]: r[1] for r in db.execute("SELECT chart_key,chart_end FROM feature_charts")}
    kept, rejected, rows_read = set(), Counter(), 0
    for key, pos, flipped in sorted(candidates):
        if n == 1 and (slower or speed_min is not None or speed_max is not None):
            rejected["speed_insufficient_intervals"] += 1
            continue
        rows = db.execute("""SELECT position,q,seconds,chips,starts,ends,held_before,held_after
            FROM onset_features WHERE chart_key=? AND position BETWEEN ? AND ? ORDER BY position""",
                          (key, pos - 1, pos + n)).fetchall()
        rows_read += len(rows)
        by_position = {r[0]: r for r in rows}
        if any(i not in by_position for i in range(pos, pos + n)):
            rejected["range"] += 1
            continue
        points = [by_position[i] for i in range(pos, pos + n)]
        first = points[0][1]
        scale = (points[1][1] - first) / (qo[1]["q"] - qo[0]["q"]) if n > 1 else 1.0
        a = first - (qo[0]["q"] - query["start"]) * scale
        b = a + (query["end"] - query["start"]) * scale
        previous, following = by_position.get(pos - 1), by_position.get(pos + n)
        if (a < 0 or b > chart_ends[key] + EPS or points[-1][1] >= b or first < a or
                (previous is not None and previous[1] >= a) or
                (following is not None and following[1] < b)):
            rejected["range"] += 1
            continue
        if any(abs((p[1] - a) / scale - (q["q"] - query["start"])) > tolerance
               for p, q in zip(points, qo)):
            rejected["rhythm"] += 1
            continue
        if hold_mode == "strict" and any(tuple(p)[3:] != masks
                                         for p, masks in zip(points, query_masks[flipped])):
            rejected["hold_state"] += 1
            continue
        gaps = [v[2] - u[2] for u, v in zip(points, points[1:])]
        # Precision errors remain the precise comparator's responsibility. Never
        # silently discard a candidate on a division the original would reject.
        if any(q <= 0 or c <= 0 for q, c in zip(query_gaps, gaps)):
            kept.add((key, pos, flipped))
            continue
        ratios = [q / c for q, c in zip(query_gaps, gaps)]
        if slower and (not ratios or not (max(ratios) <= 1 + EPS and min(ratios) < 1 - EPS)):
            rejected["speed"] += 1
            continue
        if speed_min is not None and (not ratios or min(ratios) < speed_min):
            rejected["speed"] += 1
            continue
        if speed_max is not None and (not ratios or max(ratios) > speed_max):
            rejected["speed"] += 1
            continue
        kept.add((key, pos, flipped))
    return kept, {"feature_rows_read": rows_read, "feature_rejections": dict(rejected)}
