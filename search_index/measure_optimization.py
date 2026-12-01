"""Serial, same-snapshot before/after audit of the three Last Resort queries."""
import argparse
import json
import os
import platform
import sqlite3
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .index import connect, load_chart, stats
from .model import digest, explicit_chart
from .search import search

ROOT = Path(__file__).resolve().parent


def result_digest(value):
    # JSON numbers 0 and 0.0 carry the same source timing. Do not round any
    # non-integral value; compare every offset, state and evidence field.
    def normalized(x):
        if isinstance(x, dict):
            return {k: normalized(x[k]) for k in sorted(x)}
        if isinstance(x, list):
            return [normalized(v) for v in x]
        if type(x) is float and x.is_integer():
            return int(x)
        return x
    return digest(normalized(value))


def run(phase, repeats, resume=False):
    db_path = ROOT / "index.sqlite"
    output = ROOT / "optimization"
    output.mkdir(exist_ok=True)
    db = connect(db_path, readonly=True)
    try:
        db.execute("BEGIN")
        chart = load_chart(db, "1177-mxm")
        literal_path = ROOT / "queries/last-resort/r34-two-cycles.json"
        literal_record = json.loads(literal_path.read_text(encoding="utf-8"))
        recorded = literal_record["query"]
        # Reuse the exact submitted times. The original shell serialized the
        # long numeric argument with fewer digits than Python's literal 1/3.
        step = recorded["button_points"][1]["q"] - recorded["button_points"][0]["q"]
        explicit, explicit_end = explicit_chart("R34R34", step=step, bpm=252,
                                                duration=recorded["end"]["quarter_beat"])
        cases = [("r43-three-cycles", chart, 16, 19, False),
                 ("r43-two-cycles", chart, 16, 18, True),
                 ("r34-two-cycles", explicit, 0, explicit_end, False)]
        snapshot = [list(r) for r in db.execute("SELECT chart_key,sha256 FROM charts ORDER BY chart_key")]
        report = {"phase": phase, "measured_at_utc": datetime.now(timezone.utc).isoformat(),
                  "environment": {"python": sys.version, "platform": platform.platform(),
                                  "sqlite": sqlite3.sqlite_version,
                                  "processor": os.environ.get("PROCESSOR_IDENTIFIER"),
                                  "logical_cpus": os.cpu_count()},
                  "snapshot_sha256": digest(snapshot), "snapshot_stats": stats(db),
                  "db_bytes": db_path.stat().st_size, "repeats": repeats, "serial_queries": True,
                  "timing_scope": "search function including source decode and evidence; excludes query load and JSON serialization",
                  "os_cache_flushed": False, "cases": []}
        before_path = output / "before.json"
        phase_path = output / (phase + ".json")
        if resume and phase_path.exists():
            prior = json.loads(phase_path.read_text(encoding="utf-8"))
            if prior["snapshot_sha256"] != report["snapshot_sha256"] or prior["repeats"] != repeats:
                raise AssertionError("cannot resume measurements from a different snapshot or repeat count")
            report = prior
        before = json.loads(before_path.read_text(encoding="utf-8")) if phase == "after" else None
        if before and before["snapshot_sha256"] != report["snapshot_sha256"]:
            raise AssertionError("source catalog changed; cannot compare before and after")
        for name, query, start, end, mirror in cases:
            if any(x["name"] == name for x in report["cases"]):
                continue
            trials, result = [], None
            for _ in range(repeats):
                result = search(db, query, start, end, mirror=mirror, slower=True, beat_tolerance=1e-5, limit=0,
                                retrieval="legacy" if phase == "before" else "indexed")
                trials.append(result["metrics"])
            seconds = [x["elapsed_seconds"] for x in trials]
            case = {"name": name, "start": start, "end": end, "mirror": mirror,
                    "median_seconds": statistics.median(seconds), "min_seconds": min(seconds),
                    "max_seconds": max(seconds), "trials": trials, "results_sha256": result_digest(result["results"]),
                    "matches": result["metrics"]["matches_before_limit"]}
            # Also compare the complete previous JSON evidence, not just hit counts.
            previous = ROOT / "queries/last-resort" / (name + ".json")
            if previous.exists():
                expected = json.loads(previous.read_text(encoding="utf-8"))
                case["matches_saved_results_exactly"] = result["results"] == expected["results"]
                if not case["matches_saved_results_exactly"]:
                    raise AssertionError("saved result evidence changed: " + name)
            if before:
                old = next(x for x in before["cases"] if x["name"] == name)
                case["matches_baseline_exactly"] = old["results_sha256"] == case["results_sha256"]
                if not case["matches_baseline_exactly"]:
                    raise AssertionError("baseline result evidence changed: " + name)
                case["speedup"] = old["median_seconds"] / case["median_seconds"]
            report["cases"].append(case)
            (output / (phase + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({k: v for k, v in case.items() if k != "trials"}), flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--phase", choices=("before", "after"), required=True)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--resume", action="store_true")
    a = p.parse_args()
    run(a.phase, a.repeats, a.resume)
