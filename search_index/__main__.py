import argparse
import hashlib
import json
import sys
from pathlib import Path

from .index import connect, load_chart, stable_bytes, stats, update
from .model import Chart, explicit_chart
from .search import search
from .features import optimize, feature_status

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description="SDVX source-preserving local phrase index")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--db", type=Path, default=ROOT / "search_index/index.sqlite")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "update"):
        p = sub.add_parser(name)
        p.add_argument("--manifest", type=Path, help="default: root/corpus/manifest.json when present")
        p.add_argument("--samples-only", action="store_true")
        p.add_argument("--no-samples", action="store_true")
        p.add_argument("--report", type=Path)
    sub.add_parser("status")
    p = sub.add_parser("optimize", help="backfill search columns from already verified DB sources")
    p.add_argument("--report", type=Path)
    p = sub.add_parser("query")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--chart", help="indexed chart key (see status)")
    source.add_argument("--chart-json", type=Path, help="local query chart; never reanalyzes images")
    source.add_argument("--sequence", help="[beat:]A+B+L^ or compact 4R32L1")
    p.add_argument("--start", help="measure:quarter-beat-offset; default 1:0")
    p.add_argument("--end", help="exclusive measure:quarter-beat-offset")
    p.add_argument("--start-beat", type=float, help="absolute quarter beat; overrides --start")
    p.add_argument("--end-beat", type=float, help="absolute quarter beat; overrides --end")
    p.add_argument("--step", type=float, default=0.25)
    p.add_argument("--bpm", type=float, default=120)
    p.add_argument("--duration", type=float, help="explicit sequence duration in quarter beats")
    p.add_argument("--hold-mode", choices=("strict", "relaxed"), default="strict")
    p.add_argument("--mirror", action="store_true")
    p.add_argument("--slower", action="store_true")
    p.add_argument("--speed-min", type=float)
    p.add_argument("--speed-max", type=float)
    p.add_argument("--allow-same-song", action="store_true")
    p.add_argument("--include-self", action="store_true", help="diagnostic only: includes original and overlapping ranges")
    p.add_argument("--knob", choices=("any", "none", "same"), default="any")
    p.add_argument("--beat-tolerance", type=float, default=1e-8)
    p.add_argument("--limit", type=int, default=20, help="0 returns all matches")
    p.add_argument("--format", choices=("json", "text"), default="text")
    p.add_argument("--output", type=Path)
    p.add_argument("--retrieval", choices=("indexed", "legacy"), default="indexed", help="legacy is for before/after auditing")
    args = parser.parse_args()
    try:
        if args.command == "optimize":
            result = optimize(args.db)
            rendered = json.dumps(result, ensure_ascii=False, indent=2)
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(rendered + "\n", encoding="utf-8")
            print(rendered)
            return
        if args.command in ("build", "update"):
            result = update(args.db, args.root, manifest=None if args.samples_only else
                            (args.manifest or args.root / "corpus/manifest.json"), samples=not args.no_samples)
            rendered = json.dumps(result, ensure_ascii=False, indent=2)
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(rendered + "\n", encoding="utf-8")
            # Keep thousands of pending items out of routine console output; full ledger is in status/report.
            print(json.dumps({k: v for k, v in result.items() if k != "excluded"}, ensure_ascii=False, indent=2))
            return
        db = connect(args.db, readonly=True)
        try:
            db.execute("BEGIN")  # WAL snapshot includes query chart, postings and candidate sources.
            if args.command == "status":
                result = {**stats(db), "candidate_features": feature_status(db), "chart_catalog": [dict(r) for r in db.execute(
                    "SELECT chart_key,path,sha256,tokenizer_version,index_version,onsets FROM charts ORDER BY chart_key")],
                    "import_ledger": [dict(r) for r in db.execute("SELECT * FROM import_log ORDER BY chart_key")]}
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return
            if args.sequence is not None:
                chart, end = explicit_chart(args.sequence, args.step, args.bpm, args.duration)
            elif args.chart:
                chart = load_chart(db, args.chart)
                end = chart.end
            else:
                raw = stable_bytes(args.chart_json)
                chart = Chart(json.loads(raw.decode("utf-8-sig")), "query:" + str(args.chart_json.resolve()),
                              {"source_chart_sha256": hashlib.sha256(raw).hexdigest(),
                               "chart_path": str(args.chart_json.resolve()), "origin": "local_query_snapshot"})
                end = chart.end
            start = args.start_beat if args.start_beat is not None else chart.position(args.start or "1:0")
            end = args.end_beat if args.end_beat is not None else chart.position(args.end) if args.end else end
            result = search(db, chart, start, end, hold_mode=args.hold_mode, mirror=args.mirror,
                            slower=args.slower, speed_min=args.speed_min, speed_max=args.speed_max,
                            allow_same_song=args.allow_same_song, include_self=args.include_self,
                            knob=args.knob, beat_tolerance=args.beat_tolerance, limit=args.limit,
                            retrieval=args.retrieval)
            if args.format == "json":
                rendered = json.dumps(result, ensure_ascii=False, indent=2)
            else:
                lines = ["{}개 일치 / 후보 {}개 / {:.4f}초 / 색인 세대 {}".format(
                    result["metrics"]["matches_before_limit"], result["metrics"]["candidate_positions"],
                    result["metrics"]["elapsed_seconds"], result["metrics"]["generation"])]
                for r in result["results"]:
                    c, s = r["candidate"], r["speed"]
                    rate = "속도 판정 불가" if s["min_rate_ratio"] is None else "입력속도비 {:.3f}~{:.3f}".format(
                        s["min_rate_ratio"], s["max_rate_ratio"])
                    lines.append("{song} {difficulty} {sm}:{sb:g}–{em}:{eb:g} | {rate} | {kind}{mirror}{knob} | {review}".format(
                        song=c["song"], difficulty=c["difficulty"], sm=c["start"]["measure"], sb=c["start"]["beat_offset"],
                        em=c["end"]["measure"], eb=c["end"]["beat_offset"], rate=rate,
                        kind=r["structure"]["match_kind"], mirror=" / 거울" if r["mirrored"] else "",
                        knob=" / 추가 노브 있음" if r["knob_context"]["candidate_additional_knob_activity"] else "",
                        review=c["review_status"]))
                    gaps = s["candidate"]["new_input_intervals"]
                    if gaps:
                        shortest = min(x["seconds"] for x in gaps)
                        longest = max(x["seconds"] for x in gaps)
                        if shortest > 0:
                            low, high = "{:.1f}".format(15 / longest), "{:.1f}".format(15 / shortest)
                            bpm = low if low == high else low + "~" + high
                            lines.append("  BPM {}의 16분 간격으로 환산".format(bpm))
                        lines.append("  실제 입력 간격 {:.3f}~{:.3f} ms".format(
                            shortest * 1000, longest * 1000))
                    if r["structure"]["differences"]:
                        lines.append("  유지 조건 차이: " + json.dumps(r["structure"]["differences"], ensure_ascii=False))
                    lines.append("  {} | {} | {}".format(c["chart_key"], c["source_url"], c["source_chart_path"]))
                lines.append("마디 뒤 숫자는 0부터 세는 4분음표 오프셋. 느린 입력만으로 난도·연습 효과를 확정하지 않습니다.")
                rendered = "\n".join(lines)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered + "\n", encoding="utf-8")
            print(rendered)
        finally:
            db.close()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, "error: " + str(exc) + "\n")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
