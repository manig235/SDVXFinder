"""Independently reconcile displayed examples with source chart events and time."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3

from search_index.model import Chart

from tools.database_paths import database_path, sqlite_uri

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "pattern_taxonomy"


def main():
    report = json.loads((OUT / "report.json").read_text(encoding="utf-8"))
    counts = Counter()
    errors = []
    cache = {}

    def check(ok, label, ref):
        counts[label] += 1
        if not ok:
            errors.append({"check": label, "example": ref})

    with sqlite3.connect(sqlite_uri(database_path(OUT / "catalog.sqlite")), uri=True) as db:
        check(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "sqlite_integrity", "all")
        check(db.execute("SELECT COUNT(*) FROM patterns").fetchone()[0] == report["patterns_stored"], "pattern_count", "all")
        check(db.execute("SELECT COUNT(*) FROM charts").fetchone()[0] == report["charts_scanned"], "chart_count", "all")
        for cat in report["categories"]:
            check(len({r["songid"] for r in cat["examples"]}) == len(cat["examples"]), "distinct_songs_per_category", cat["id"])
            for r in cat["examples"]:
                ref = r["id"]
                key = r["chart_key"]
                if key not in cache:
                    raw = (ROOT / r["chart_path"]).read_bytes()
                    data = json.loads(raw.decode("utf-8-sig"))
                    status = json.loads((ROOT / "corpus/status" / (key + ".json")).read_text(encoding="utf-8-sig"))
                    cache[key] = Chart(data, key), hashlib.sha256(raw).hexdigest(), status
                chart, sha, status = cache[key]
                check(sha == r["chart_sha256"] == status["chart_sha256"] and status["status"] == "success", "source_success_sha", ref)
                check(chart.data["song"] == r["song"] and chart.data["difficulty"] == r["difficulty"], "song_difficulty", ref)
                a, b = r["start"]["quarter_beat"], r["last_event"]["quarter_beat"]
                points = [p for p in chart.points if a <= p["q"] <= b]
                check(len(points) == len(r["points"]), "point_count", ref)
                for p, saved in zip(points, r["points"]):
                    check(p["q"] == saved["q"] and p["seconds"] == saved["seconds"], "exact_source_times", ref)
                    for source, target in (("new", "new"), ("starts", "starts"), ("ends", "ends"), ("before", "held_before"), ("after", "held_after")):
                        short = "+".join(lane[-1] for lane in ("BT-A", "BT-B", "BT-C", "BT-D", "FX-L", "FX-R") if lane in p[source])
                        check(short == saved[target], "button_state", ref)
                    check(sorted(p["refs"]) == sorted(saved["source_event_refs"]), "source_refs", ref)
                onsets = [p for p in points if p["new"]]
                gaps = [(y["seconds"] - x["seconds"]) * 1000 for x, y in zip(onsets, onsets[1:])]
                check(gaps == r["gap_ms"], "actual_input_gaps", ref)
                active_in_interval = set()
                for p, following in zip(points, points[1:]):
                    if following["q"] > p["q"]:
                        active_in_interval.update(p["after"])
                check(sorted(active_in_interval) == sorted(r["held_lanes_observed"]), "positive_duration_held_context", ref)
                check(chart.locate(a)["measure"] == r["start"]["measure"], "measure_location", ref)
                fx_onsets=[p for p in onsets if any(l.startswith("FX-") for l in p["new"])]
                check(sum(sum(l.startswith("FX-") for l in p["new"]) for p in fx_onsets)==r["fx_integration"]["input_count"],"fx_physical_inputs",ref)
                check(len(fx_onsets)==r["fx_integration"]["onset_count"],"fx_onsets",ref)
                if r["sixteenth_equivalent_bpm"]:
                    check(abs(15000/max(r["focus_gap_ms"])-r["sixteenth_equivalent_bpm"]["min"])<1e-9,"sixteenth_equivalent_speed",ref)
                ctx=r["display_context"]
                ca,cb=ctx["start"]["quarter_beat"],ctx["end"]["quarter_beat"]
                expected_context=[p for p in chart.points if ca<=p["q"]<=cb]
                check([p["q"] for p in expected_context]==[p["q"] for p in ctx["points"]],"display_context_source_times",ref)
                if r["category"] == "boundary_offset":
                    e = r["evidence"]
                    boundary = next(p for p in points if p["q"] == e["boundary_quarter_beat"])
                    other = next(p for p in points if p["q"] == e["other_quarter_beat"])
                    check(abs((other["seconds"] - boundary["seconds"]) * 1000 - e["signed_offset_ms"]) < 1e-9, "signed_boundary_offset", ref)
                    targets=[h for h in r["holds"] if h["is_boundary_target"]]
                    check(bool(targets),"boundary_has_identified_long_note",ref)
                    check(all(max(ca,h["start_q"])<min(cb,h["end_q"]) for h in targets),"boundary_hold_body_visible",ref)
                    for h in targets:
                        original=next(x for x in chart.data["holds"] if x["id"]==h["id"])
                        check(original["start"]["quarter_beat"]==h["start_q"] and original["end"]["quarter_beat"]==h["end_q"],"hold_full_start_end_preserved",ref)
                if "speed_ratio_range" in r:
                    anchor = next(x for x in cat["examples"] if x["id"] == r["speed_reference_id"])
                    ratios = [q / c for q in anchor["focus_gap_ms"] for c in r["focus_gap_ms"]]
                    check(abs(min(ratios) - r["speed_ratio_range"][0]) < 1e-9 and abs(max(ratios) - r["speed_ratio_range"][1]) < 1e-9, "speed_ratio_all_gaps", ref)
    result = {"status": "passed" if not errors else "failed", "checks": dict(counts), "errors": errors, "unique_source_charts": len(cache), "scope": "Independent Chart reconstruction of displayed examples; this does not validate player-perceived similarity, fingering or difficulty."}
    (OUT / "audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
