"""Reproducible sample-only timing and exhaustive-candidate recall audit.

Run: python -m search_index.benchmark --repeats 5
All output and temporary DBs stay under search_index/.
"""
import argparse
import hashlib
import json
import os
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from .index import connect, load_chart, stats, update
from .model import dumps
from .search import search

ROOT = Path(__file__).resolve().parent.parent


def summarize(values):
    ordered = sorted(values)
    return {"n": len(values), "min": min(values), "median": statistics.median(values),
            "p95_nearest_rank": ordered[max(0, int(len(values) * 0.95 + 0.999999) - 1)], "max": max(values)}


def identities(result):
    return sorted((x["candidate"]["chart_key"], x["candidate"]["start"]["quarter_beat"],
                   x["candidate"]["end"]["quarter_beat"], x["mirrored"])
                  for x in result["results"])


def benchmark(output, repeats=5, build_repeats=3):
    if repeats < 1 or build_repeats < 1:
        raise ValueError("repeat counts must be positive")
    output.mkdir(parents=True, exist_ok=True)
    builds, incremental = [], []
    snapshot = []
    # Each cold build starts with a new database; OS filesystem cache is not flushed.
    with tempfile.TemporaryDirectory(dir=output) as temp:
        for i in range(build_repeats):
            path = Path(temp) / ("build-" + str(i) + ".sqlite")
            r = update(path, ROOT, samples=True)
            trial = {k: r[k] for k in ("elapsed_seconds", "charts", "onsets", "postings", "db_bytes",
                                      "source_bytes_read", "charts_read", "updated")}
            snapshot_db = connect(path, readonly=True)
            try:
                input_keys = [list(row) for row in snapshot_db.execute("SELECT chart_key,sha256 FROM charts ORDER BY chart_key")]
                trial["input_snapshot_sha256"] = hashlib.sha256(dumps(input_keys).encode("utf-8")).hexdigest()
            finally:
                snapshot_db.close()
            builds.append(trial)
        if len({b["input_snapshot_sha256"] for b in builds}) != 1:
            raise ValueError("samples changed between build trials; rerun benchmark on stable input")
        db_path = Path(temp) / ("build-" + str(build_repeats - 1) + ".sqlite")
        for _ in range(build_repeats):
            r = update(db_path, ROOT, samples=True)
            incremental.append({k: r[k] for k in ("elapsed_seconds", "updated", "unchanged", "charts_read")})
        db = connect(db_path, readonly=True)
        try:
            db.execute("BEGIN")
            snapshot = [dict(r) for r in db.execute("SELECT chart_key,path,sha256,onsets FROM charts ORDER BY chart_key")]
            snapshot_stats = stats(db)
            cases = []
            selections = [("sample:dyscontrolled-galaxy-mxm", 16), ("sample:bloomin-mxm", 55),
                          ("sample:bi-mxm", 20), ("sample:everlasting-message-ult", 25)]
            for key, measure in selections:
                chart = load_chart(db, key)
                onset_idx = next(i for i, p in enumerate(chart.onsets)
                                 if p["q"] >= chart.position(str(measure)))
                for length in (4, 8, 16):
                    start = chart.onsets[onset_idx]["q"]
                    last = chart.onsets[onset_idx + length - 1]["q"]
                    following = chart.onsets[onset_idx + length]["q"]
                    # End halfway to next onset, independent of measure boundaries.
                    end = (last + following) / 2
                    cases.append((chart, start, end, length))
            audits = []
            for chart, start, end, length in cases:
                options = {"allow_same_song": True, "mirror": True, "limit": 0}
                indexed = search(db, chart, start, end, **options)
                exhaustive = search(db, chart, start, end, exhaustive=True, **options)
                a, b = identities(indexed), identities(exhaustive)
                missing = sorted(set(b) - set(a))
                extra = sorted(set(a) - set(b))
                trials = [search(db, chart, start, end, **options)["metrics"] for _ in range(repeats)]
                record = {"chart_key": chart.key, "start": start, "end": end, "onset_length": length,
                          "indexed_matches": len(a), "exhaustive_matches": len(b), "missing": missing,
                          "extra": extra, "match_locations": b,
                          "recall": 1 if not b else (len(b) - len(missing)) / len(b),
                          "indexed_metrics": indexed["metrics"], "exhaustive_metrics": exhaustive["metrics"],
                          "query_seconds": summarize([x["elapsed_seconds"] for x in trials])}
                audits.append(record)
                print(dumps({k: record[k] for k in ("chart_key", "onset_length", "indexed_matches", "recall", "query_seconds")}), flush=True)
                if missing or extra:
                    raise AssertionError("candidate retrieval differs from exhaustive enumeration")
            report = {"measured_at_utc": datetime.now(timezone.utc).isoformat(),
                      "scope": "existing samples only; no 1886/2000-chart performance claim",
                      "environment": {"python": sys.version, "sqlite": sqlite3.sqlite_version,
                                      "platform": platform.platform(), "processor": os.environ.get("PROCESSOR_IDENTIFIER"),
                                      "logical_cpus": os.cpu_count(), "clock": "time.perf_counter"},
                      "method": {"fresh_db_build_repeats": build_repeats, "unchanged_update_repeats": build_repeats,
                                 "warm_query_repeats_per_case": repeats, "query_cases": len(cases),
                                 "os_cache_flushed": False, "cli_startup_and_json_serialization_timed": False,
                                 "candidate_decode_and_evidence_construction_timed": True,
                                 "oracle": "all onset positions; same precise predicate, no inverted-index filtering",
                                 "query_options": options},
                      "snapshot": snapshot, "snapshot_stats": snapshot_stats,
                      "build_trials": builds, "build_seconds": summarize([x["elapsed_seconds"] for x in builds]),
                      "incremental_trials": incremental,
                      "incremental_seconds": summarize([x["elapsed_seconds"] for x in incremental]),
                      "audits": audits, "all_oracle_results_equal": True,
                      "query_trial_medians_seconds": summarize([x["query_seconds"]["median"] for x in audits])}
        finally:
            db.close()
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Existing-sample retrieval benchmark", "", "Generated by `python -m search_index.benchmark`.", "",
             "- Snapshot: {} charts, {} onsets, {} postings; {} source bytes read.".format(
                 snapshot_stats["charts"], snapshot_stats["onsets"], snapshot_stats["postings"], builds[-1]["source_bytes_read"]),
             "- Fresh database build median: {:.4f} s ({} runs); DB: {} bytes.".format(
                 report["build_seconds"]["median"], build_repeats, builds[-1]["db_bytes"]),
             "- Unchanged update median: {:.4f} s ({} runs).".format(report["incremental_seconds"]["median"], build_repeats),
             "- Median across query-case medians: {:.4f} s; case medians range {:.4f}–{:.4f} s ({} runs/case).".format(
                 report["query_trial_medians_seconds"]["median"], report["query_trial_medians_seconds"]["min"],
                 report["query_trial_medians_seconds"]["max"], repeats),
             "- All {} indexed/exhaustive result sets equal; no missing or extra results under the specified predicate.".format(len(audits)),
             "- Exact sequence retrieval only. No lane insertion/deletion similarity or validated difficulty prediction.",
             "- Windows/CPU/Python/SQLite, hashes, per-case counts, raw measurements and method are in report.json.",
             "- Fresh DB does not mean cold OS cache. CLI startup/JSON serialization excluded; chart decoding/evidence included.",
             "- Exhaustive oracle independently enumerates candidates, shares the precise comparison predicate.", "",
             "| Query | Onsets | Candidates | Precise comparisons | Matches | Median ms | Exhaustive positions |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for a in audits:
        m = a["indexed_metrics"]
        lines.append("| {} @ {} | {} | {} | {} | {} | {:.2f} | {} |".format(
            a["chart_key"], a["start"], a["onset_length"], m["candidate_positions"], m["phrases_compared"],
            a["indexed_matches"], a["query_seconds"]["median"] * 1000,
            a["exhaustive_metrics"]["candidate_positions"]))
    (output / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(dumps({"build_seconds": report["build_seconds"], "query_seconds": report["query_trial_medians_seconds"],
                 "all_oracle_results_equal": True}), flush=True)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "search_index/benchmarks")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--build-repeats", type=int, default=3)
    args = parser.parse_args()
    benchmark(args.output, args.repeats, args.build_repeats)
