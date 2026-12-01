"""Structural practice retrieval over existing, SHA-matched taxonomy windows.

This is an explicit heuristic, not a difficulty model or exact sequence matcher.
Source times, classifications and the exact-search engine remain unchanged.
"""
import bisect
import copy
import json
import math
import time

from pattern_taxonomy.build import Stream, describe, detect, EPS
from tools.database_paths import sqlite_uri

from .chart_preview import preview
from .index import load_chart
from .search import evidence


def attach(db, path):
    if not path.exists():
        raise ValueError("분류 카탈로그가 없습니다. python -m pattern_taxonomy.build를 먼저 실행해주세요.")
    db.execute("ATTACH DATABASE ? AS taxonomy", (sqlite_uri(path),))


def counts(text):
    lanes = text.split("+") if text else []
    return (sum(x in "ABCD" for x in lanes), sum(x in ("L", "R") for x in lanes))


def hold_shape(record):
    ps = record["points"]
    # Positive-duration held states; a boundary after the last event is not guessed.
    states = [p["held_after"] for p, following in zip(ps, ps[1:]) if following["q"] > p["q"]]
    active = [s for s in states if s]
    mode = "none" if not active else "fixed" if len(set(states)) == 1 else "changing"
    transitions = [p for p in ps if p["starts"] or p["ends"]]
    ordered = [(counts(p["starts"]), counts(p["ends"]), counts(p["held_after"])) for p in transitions]
    cycle = ordered
    for size in range(1, len(ordered)+1):
        if all(value == ordered[i % size] for i, value in enumerate(ordered)):
            cycle = ordered[:size]
            break
    step = (record.get("focus_gap_beats") or [1])[0]
    gaps = [(b["q"]-a["q"])/step for a, b in zip(transitions, transitions[1:])]
    relations = []
    for p in ps:
        new = set(filter(None, p["new"].split("+")))
        held = set(filter(None, p["held_before"].split("+")))
        if new:
            relations.append(counts("+".join(sorted(new & held))))
    return {"mode": mode, "initial_counts": counts(ps[0]["held_before"]) if ps else (0, 0),
            "held_counts": sorted(set(counts(s) for s in states)),
            "boundary_kinds": sorted(set((counts(p["starts"]), counts(p["ends"])) for p in transitions)),
            "transition_cycle": cycle, "boundary_interval_cycle": motif(gaps),
            "new_input_on_held_lanes": sorted(set(relations))}


def holds_match(a, b):
    left, right = hold_shape(a), hold_shape(b)
    lg, rg = left.pop("boundary_interval_cycle"), right.pop("boundary_interval_cycle")
    return left == right and len(lg) == len(rg) and all(abs(x-y) <= EPS for x, y in zip(lg, rg))


def motif(gaps):
    for size in range(1, len(gaps) + 1):
        if all(abs(v - gaps[i % size]) <= EPS for i, v in enumerate(gaps)):
            return gaps[:size]
    return []


def rhythm_match(a, b, mode):
    qa, cb = a.get("focus_gap_beats", []), b.get("focus_gap_beats", [])
    if not qa or not cb:
        return False
    if mode == "relative":
        qa, cb = [x / qa[0] for x in qa], [x / cb[0] for x in cb]
    qa, cb = motif(qa), motif(cb)
    return len(qa) == len(cb) and all(abs(x-y) <= EPS for x, y in zip(qa, cb))


def fx_shape(r):
    f = r["fx_integration"]
    shape = (f["input_count"] > 0, f["with_bt_onsets"] > 0, f["between_bt_onsets"] > 0, bool(f["held_spans"]))
    if r["category"] == "fx_compound_chord":
        # Preserve single versus double FX and actual FX sides for this family.
        shape += (tuple(r["evidence"]["fx_lanes"]),)
    return shape


def descriptor(chart, start, end, category="", subtype=""):
    phrase = chart.phrase(start, end)
    stream = Stream(chart.data)
    local = copy.copy(stream)
    local.onsets = [p for p in stream.onsets if start <= p["q"] < end]
    local.oqs = [p["q"] for p in local.onsets]
    local.points = [p for p in stream.points if start <= p["q"] < end]
    local.qs = [p["q"] for p in local.points]
    rows = [r for r in detect(local) if r[0] != "boundary_offset"]
    if not rows:
        return phrase, [], None
    # Prefer meaningful shape over the additional hold-state/motif axes, and longer coverage.
    preferred = {"fx_compound_chord": -1, "staircase": 0, "period_two": 0, "overlap_trill": 0,
                 "overlap_staircase": 0, "hand_moving_trill": 0}
    rows.sort(key=lambda r: (preferred.get(r[0], 1), -(r[3]-r[2]), r[2], r[0]))
    distinct = {}
    for row in rows:
        distinct.setdefault((row[0], row[1]), row)
    rows = list(distinct.values())
    entry = {"chart_key": chart.key, "chart_json": chart.metadata.get("chart_path", "indexed snapshot")}
    # Explicit query fixtures may not contain a source URL; no provenance is invented.
    if "source_url" not in stream.data:
        stream.data = {**stream.data, "source_url": ""}
        local.data = stream.data
    records = [describe(local, row, entry, chart.metadata.get("source_chart_sha256")) for row in rows]
    chosen = next((r for r in records if (not category or r["category"] == category) and
                   (not subtype or r["subtype"] == subtype)), None)
    return phrase, records, chosen


def public_descriptor(r):
    return {k: r.get(k) for k in ("id", "category", "subtype", "primary", "sequence", "start", "last_event",
        "rhythm_label", "focus_speed_basis", "focus_gap_beats", "focus_gap_ms", "sixteenth_equivalent_bpm", "fx_integration") } | {"hold_shape": hold_shape(r)}


def speed_range(q, c):
    # Compare every observed interval within the same rhythmic phase. The extrema
    # conservatively retain tempo changes/repetitions, rather than averaging them.
    cycle = len(motif(q["focus_gap_beats"]))
    if not cycle:
        return None
    ratios = []
    for phase in range(cycle):
        a = q["focus_gap_ms"][phase::cycle]
        b = c["focus_gap_ms"][phase::cycle]
        if not a or not b or min(a+b) <= 0:
            return None
        ratios.extend((min(a)/max(b), max(a)/min(b)))
    return {"min": min(ratios), "max": max(ratios), "basis": q.get("focus_speed_basis", "새 입력")}


def similar(db, path, body):
    started = time.perf_counter()
    chart = load_chart(db, str(body.get("chart_key", "")))
    if body.get("sha") and body["sha"] != chart.metadata.get("source_chart_sha256"):
        raise ValueError("저장 당시와 원본 SHA가 다릅니다. 구절을 다시 확인해주세요.")
    start, end = chart.position(str(body.get("start", "1:0"))), chart.position(str(body.get("end", "2:0")))
    rhythm, hold = body.get("rhythm", "same"), body.get("hold", "same")
    if rhythm not in ("same", "relative") or hold not in ("same", "any"):
        raise ValueError("알 수 없는 리듬·유지 조건입니다.")
    for name in ("allow_same_song", "extra_knobs"):
        if name in body and not isinstance(body[name], bool):
            raise ValueError(name + " must be boolean")
    minimum, maximum, target = (float(body.get(k, default)) for k, default in
                                (("speed_min", .5), ("speed_max", 1.25), ("target_rate", .85)))
    if not all(math.isfinite(x) and x > 0 for x in (minimum, maximum, target)) or minimum > maximum:
        raise ValueError("입력 속도 범위를 확인해주세요.")
    limit = int(body.get("limit", 12))
    if not 1 <= limit <= 30:
        raise ValueError("결과 수는 1~30개여야 합니다.")
    phrase, records, query = descriptor(chart, start, end, body.get("category", ""), body.get("subtype", ""))
    base = {"query": evidence(chart, phrase), "query_preview": preview(chart, start, end),
            "descriptors": [public_descriptor(r) for r in records], "selected_descriptor": public_descriptor(query) if query else None,
            "options": {"rhythm": rhythm, "hold": hold, "speed_min": minimum, "speed_max": maximum,
                        "target_rate": target, "allow_same_song": body.get("allow_same_song", False)},
            "match_kind": "structural_practice_candidate_not_exact_sequence",
            "limitations": "같은 세부분류·리듬과 유지 형태의 실험적 후보이며 난도·운지·연습 효과는 확정하지 않습니다."}
    if not query:
        return {**base, "results": [], "total": 0, "message": "선택 범위에서 지원하는 세부분류를 검출하지 못했습니다. 구절을 늘리거나 패턴명 탐색을 사용하세요."}
    attach(db, path)
    sql = """SELECT p.evidence,c.song_identity,c.identity_hash FROM taxonomy.patterns p
        JOIN taxonomy.charts t ON t.chart_key=p.chart_key
        JOIN main.charts c ON c.chart_key=p.chart_key AND c.sha256=t.sha256
        WHERE p.category=? AND p.subtype=?"""
    args = [query["category"], query["subtype"]]
    if not body.get("allow_same_song", False):
        sql += " AND c.song_identity!=? AND c.identity_hash!=?"
        args.extend((chart.song_identity, chart.identity_hash))
    pool, checked = [], 0
    qfx = fx_shape(query)
    for row in db.execute(sql, args):
        r = json.loads(row["evidence"])
        checked += 1
        a, b = r["start"]["quarter_beat"], r["last_event"]["quarter_beat"]
        if row["identity_hash"] == chart.identity_hash and a < end and b >= start:
            continue
        if not rhythm_match(query, r, rhythm) or (hold == "same" and not holds_match(query, r)) or fx_shape(r) != qfx:
            continue
        rate = speed_range(query, r)
        if not rate or rate["min"] < minimum or rate["max"] > maximum:
            continue
        if not body.get("extra_knobs", True) and r.get("knob_context") and not query.get("knob_context"):
            continue
        r["rate"] = rate
        r["rank"] = (max(abs(rate["min"]-target), abs(rate["max"]-target)),
                     abs(r["onset_count"]-query["onset_count"]), r["chart_key"], a)
        pool.append(r)
    pool.sort(key=lambda r: r["rank"])
    selected, spans = [], {}
    for r in pool:
        a, b = r["start"]["quarter_beat"], r["last_event"]["quarter_beat"]
        if any(a <= hi and b >= lo for lo, hi in spans.get(r["chart_key"], [])):
            continue
        spans.setdefault(r["chart_key"], []).append((a, b))
        selected.append(r)
    results = []
    for r in selected[:limit]:
        candidate = load_chart(db, r["chart_key"])
        last = r["last_event"]["quarter_beat"]
        i = bisect.bisect_right(candidate.onset_qs, last)
        stop = candidate.onset_qs[i] if i < len(candidate.onset_qs) else candidate.end
        cp = candidate.phrase(r["start"]["quarter_beat"], stop)
        results.append({"pattern_id": r["id"], "candidate": evidence(candidate, cp), "descriptor": public_descriptor(r),
            "input_rate_range": r["rate"], "array_identical": query["sequence"] == r["sequence"],
            "hold_shape_match": holds_match(query, r),
            "reasons": ["같은 세부분류: " + query["subtype"], "원래 박 간격의 리듬 일치" if rhythm == "same" else "상대 리듬 일치 · 원래 음표 간격은 다를 수 있음",
                        "유지 형태 일치" if holds_match(query, r) else "유지 형태 차이 허용", "FX 새 입력·동시/사이 입력·유지 유무 일치"],
            "caveat": "배열·반복 길이·정확한 홀드 경계·FX 개수·노브 경로는 다를 수 있습니다."})
    return {**base, "results": results, "total": len(selected), "catalog_windows_checked": checked,
            "elapsed_seconds": time.perf_counter()-started, "provenance": "existing taxonomy rules and SHA-matched indexed snapshots"}
