"""Build an independent exploratory catalog from current verified corpus bytes.

python -m pattern_taxonomy.build
Original sources, metrics, difficulty predictions and search_index are read-only.
"""
import argparse
import bisect
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics
import sys
import time

from search_index.index import discover, load_entry, stable_bytes

from tools.database_paths import database_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "pattern_taxonomy"
EPS = 0.00002
LANES = ("BT-A", "BT-B", "BT-C", "BT-D", "FX-L", "FX-R")
BIT = {lane: 1 << i for i, lane in enumerate(LANES)}
SHORT = dict(zip(LANES, "ABCDLR"))
BT, FX = 15, 48


def enc(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@lru_cache(maxsize=1)
def user_feedback_annotations():
    path = OUT / "user-feedback.json"
    return json.loads(path.read_text(encoding="utf-8"))["annotations"] if path.exists() else []


def apply_user_feedback(record):
    annotations = [a for a in user_feedback_annotations() if a["pattern_id"] == record["id"]
                   and a["chart_key"] == record["chart_key"] and a["chart_sha256"] == record["chart_sha256"]]
    if annotations:
        record["user_feedback"] = annotations
        # Feedback on the classification never promotes the raster review state.
        record["primary"] = annotations[-1]["primary"]
        record["secondary_labels"] = annotations[-1]["secondary"]


def names(mask):
    return [lane for lane in LANES if mask & BIT[lane]]


def token(mask):
    return "+".join(SHORT[lane] for lane in names(mask))


def singleton(mask):
    return mask and mask & (mask - 1) == 0


def pair_index(mask):
    """Left edge of an adjacent BT pair; added FX is preserved separately."""
    return {3: 0, 6: 1, 12: 2}.get(mask & BT)


def trill_shape(a, b):
    if singleton(a) and singleton(b):
        pair = frozenset((a, b))
        if pair in (frozenset((BIT["FX-R"], BIT["BT-D"])), frozenset((BIT["FX-L"], BIT["BT-A"]))):
            return "상하트릴"
        if not (a | b) & FX:
            return "한손 BT 트릴" if (a | b) in (3, 12) else "양손 BT 트릴"
        if (a | b) == FX:
            return "양 FX 트릴"
        return "BT·FX 트릴(기타)"
    return "동시입력 조합 트릴"


def point_record(p):
    return {"q": p["q"], "seconds": p["seconds"], "new": token(p["new"]), "chips": token(p["chip"]),
            "starts": token(p["start"]), "ends": token(p["end"]), "held_before": token(p["before"]),
            "held_after": token(p["after"]), "source_event_refs": p["refs"]}


class Stream:
    def __init__(self, data):
        self.data = data
        points = {}
        self.events = {}
        for kind in ("chips", "holds"):
            for obj in data[kind]:
                ref = kind + ":" + obj["id"]
                self.events[ref] = obj
                actions = [(obj, "chip")] if kind == "chips" else [(obj["start"], "start"), (obj["end"], "end")]
                for point, action in actions:
                    q = point["quarter_beat"]
                    p = points.setdefault(q, {"q": q, "seconds": point["seconds_from_chart_start"],
                        "chip": 0, "start": 0, "end": 0, "refs": [],
                        "start_counts": Counter(), "end_counts": Counter()})
                    p[action] |= BIT[obj["lane"]]
                    if action in ("start", "end"):
                        p[action + "_counts"][obj["lane"]] += 1
                    p["refs"].append(ref)
        active = Counter()
        self.points = []
        for q, p in sorted(points.items()):
            p["before"] = sum(BIT[k] for k, count in active.items() if count > 0)
            active.subtract(p["end_counts"])
            active.update(p["start_counts"])
            p["after"] = sum(BIT[k] for k, count in active.items() if count > 0)
            p["new"] = p["chip"] | p["start"]
            self.points.append(p)
        self.qs = [p["q"] for p in self.points]
        self.onsets = [p for p in self.points if p["new"]]
        self.oqs = [p["q"] for p in self.onsets]
        self.measures = sorted(data["measures"], key=lambda x: x["quarter_beat_start"])
        self.mqs = [m["quarter_beat_start"] for m in self.measures]
        self.tempos = sorted(data["tempo_events"], key=lambda x: x["quarter_beat"])
        self.tqs = [t["quarter_beat"] for t in self.tempos]

    def locate(self, q):
        m = self.measures[max(0, bisect.bisect_right(self.mqs, q) - 1)]
        return {"measure": m["measure"], "beat_offset": q - m["quarter_beat_start"], "quarter_beat": q}

    def seconds(self, q):
        t = self.tempos[max(0, bisect.bisect_right(self.tqs, q) - 1)]
        return t["seconds_from_chart_start"] + (q - t["quarter_beat"]) * 60 / t["bpm"]

    def local_points(self, a, b):
        return self.points[bisect.bisect_left(self.qs, a):bisect.bisect_right(self.qs, b)]

    def uncertainty_beats(self, point, ref):
        obj = self.events[ref]
        quality = obj.get("quality", {})
        px = quality.get("boundary_uncertainty_px" if ref.startswith("holds:") else "event_anchor_uncertainty_px")
        m = self.measures[max(0, bisect.bisect_right(self.mqs, point["q"]) - 1)]
        ppb = m.get("pixels_per_beat")
        return px / ppb if px is not None and ppb else None


def uniform(points):
    gaps = [b["q"] - a["q"] for a, b in zip(points, points[1:])]
    return bool(gaps) and 0 < gaps[0] <= 1 + EPS and all(abs(g - gaps[0]) <= EPS for g in gaps)


def refine_fx_phrase_units(record):
    """A leading FX belongs to its full input phrase, not the next BT boundary."""
    period = record["evidence"].get("phrase_period_onsets")
    if not period:
        return
    ps = [p for p in record["points"] if p["new"]]
    fx = record["fx_integration"]
    units = []
    for i in range(0, len(ps), period):
        lo = ps[i]["q"]
        hi = ps[i + period]["q"] if i + period < len(ps) else record["last_event"]["quarter_beat"]
        last = i + period >= len(ps)
        inputs = [e for e in fx["events"] if lo <= e["q"] < hi or (last and e["q"] == hi)]
        units.append({"unit": len(units) + 1, "input_onsets": len(ps[i:i + period]),
                      "fx_inputs": sum(len(e["lanes"]) for e in inputs), "right_clipped": len(ps[i:i + period]) < period})
    fx.update(repeat_units=units, repeat_unit_basis="전체 입력 타점", repeat_period_onsets=period)


def detect(stream):
    """Yield (category, subtype, first_q, last_q, evidence). No source times merge."""
    ps = stream.onsets
    found = []

    def emit(category, subtype, seq, **evidence):
        found.append((category, subtype, seq[0]["q"], seq[-1]["q"], evidence))

    # Two globally consecutive input combinations, including compound chords.
    i = 0
    while i + 5 < len(ps):
        a, b = ps[i]["new"], ps[i + 1]["new"]
        seq = ps[i:i + 6]
        if a & b == 0 and uniform(seq) and all(p["new"] == (a if k % 2 == 0 else b) for k, p in enumerate(seq)):
            j = i + 6
            gap = ps[i + 1]["q"] - ps[i]["q"]
            while j < len(ps) and ps[j]["new"] == (a if (j - i) % 2 == 0 else b) and abs(ps[j]["q"] - ps[j - 1]["q"] - gap) <= EPS:
                j += 1
            emit("period_two", trill_shape(a, b), ps[i:j], period=2, combinations=[token(a), token(b)])
            i = j - 1
        else:
            i += 1

    # User-named FX 복합 동타: FX+BT chords interleaved with BT-only
    # inputs, with a changing BT combination. Four onsets cover the attached
    # 9TH5IN selection. A fixed two-combination trill keeps its existing tag.
    for i in range(len(ps) - 3):
        first = ps[i:i + 4]
        masks = [p["new"] for p in first]
        mixed = [bool(m & FX) for m in masks]
        fx_mask = next((m & FX for m in masks if m & FX), 0)
        if not uniform(first) or not fx_mask or not all(m & BT for m in masks):
            continue
        if not all(mixed[j] != mixed[j + 1] for j in range(3)):
            continue
        if any(m & FX not in (0, fx_mask) for m in masks):
            continue
        gap = first[1]["q"] - first[0]["q"]
        j = i + 4
        while j < len(ps):
            m = ps[j]["new"]
            expected_fx = fx_mask if mixed[(j - i) % 2] else 0
            if not m & BT or m & FX != expected_fx or abs(ps[j]["q"] - ps[j - 1]["q"] - gap) > EPS:
                break
            j += 1
        run = ps[i:j]
        bt_phases = [[p["new"] & BT for p in run[phase::2]] for phase in (0, 1)]
        if not any(len(set(phase)) > 1 for phase in bt_phases):
            continue
        emit("fx_compound_chord", "FX 복합 동타", run, fx_lanes=names(fx_mask),
             fx_input_count_per_chord=len(names(fx_mask)),
             input_families=["FX+BT" if p["new"] & FX else "BT" for p in run],
             bt_phase_sequences=[[token(m) for m in phase] for phase in bt_phases],
             interpretation="user-named structure; single-FX extension is a detector generalization of the double-FX references; no fingering or difficulty inference")

    # Overlapping adjacent chord pairs: AB/BC repeats are 겹트릴; AB/BC/CD
    # progression is 겹계단. A shared key is re-pressed, never inferred held.
    projected = [p for p in ps if p["new"] & BT]
    for i in range(len(projected) - 2):
        seq = projected[i:i + 16]
        if len(seq) >= 4:
            first = seq[:4]
            masks = [p["new"] & BT for p in first]
            indices = [pair_index(m) for m in masks]
            if all(k is not None for k in indices) and abs(indices[0] - indices[1]) == 1 and masks[0] == masks[2] and masks[1] == masks[3] and uniform(first):
                j = 4
                gap = first[1]["q"] - first[0]["q"]
                while j < len(seq) and seq[j]["new"] & BT == masks[j % 2] and abs(seq[j]["q"] - seq[j - 1]["q"] - gap) <= EPS:
                    j += 1
                emit("overlap_trill", "겹트릴", seq[:j], combinations=[token(masks[0]), token(masks[1])],
                     common_reinput_lanes=names(masks[0] & masks[1]), bt_projection=[token(p["new"] & BT) for p in seq[:j]])
        run = []
        for p in seq:
            lane = pair_index(p["new"])
            if lane is None:
                break
            if run:
                prev = pair_index(run[-1]["new"])
                gap = p["q"] - run[-1]["q"]
                if abs(lane - prev) != 1 or gap > 1 + EPS:
                    break
                if len(run) > 1 and (abs(gap - (run[1]["q"] - run[0]["q"])) > EPS or (lane - prev != prev - pair_index(run[-2]["new"]) and prev not in (0, 2))):
                    break
            run.append(p)
        if len(run) >= 3:
            indices = [pair_index(p["new"]) for p in run]
            signs = [v - u for u, v in zip(indices, indices[1:])]
            prefix = next((j + 1 for j in range(1, len(signs)) if signs[j] != signs[0]), len(run))
            if prefix >= 3:
                emit("overlap_staircase", "단방향 겹계단", run[:prefix], bt_projection=[token(p["new"] & BT) for p in run[:prefix]])
            if len(run) >= 5 and {0, 2}.issubset(indices) and any(x != signs[0] for x in signs):
                emit("overlap_staircase", "왕복 겹계단", run, bt_projection=[token(p["new"] & BT) for p in run])
        five = seq[:5]
        if len(five) == 5 and uniform(five):
            masks = [p["new"] & BT for p in five]
            moving, anchor, other = masks[:3]
            aidx, bidx = pair_index(moving), pair_index(other)
            if anchor not in (moving, other) and aidx is not None and bidx is not None and abs(aidx - bidx) == 1 and masks[0] == masks[4] and masks[1] == masks[3]:
                j = 5
                gap = five[1]["q"] - five[0]["q"]
                while j < len(seq) and seq[j]["new"] & BT == masks[j % 4] and abs(seq[j]["q"] - seq[j - 1]["q"] - gap) <= EPS:
                    j += 1
                emit("hand_moving_trill", "고정 입력 사이 조합 이동", seq[:j], fixed_input=token(anchor), moving_combinations=[token(moving), token(other)],
                     bt_projection=[token(p["new"] & BT) for p in seq[:j]], interpretation="user-named hand-moving trill reference shape; exact physical fingering not inferred")

    # Broader FX variation candidates use two interleaved repeated streams. They
    # remain candidate labels, rather than a definition of all hand-moving trills.
    for i in range(len(ps) - 7):
        seq = ps[i:i + 8]
        masks = [p["new"] for p in seq]
        if not uniform(seq) or not any(m & FX for m in masks) or not all(len(names(m)) == 2 for m in masks):
            continue
        phases = [masks[::2], masks[1::2]]
        repeats = sum(masks[j] == masks[j + 2] for j in range(6))
        if all(2 <= len(set(p)) <= 3 for p in phases) and repeats >= 3 and all(x != y for x, y in zip(masks, masks[1:])):
            emit("hand_moving_trill", "FX 혼합 변형 후보", seq, phase_streams=[[token(m) for m in p] for p in phases], same_phase_repeats=repeats,
                 interpretation="assistant structural candidate using user late-section FX clue; exact reference location pending review")

    for i in range(len(ps) - 11):
        seq = ps[i:i + 12]
        masks = [p["new"] for p in seq]
        if not uniform(seq) or not masks[0] & FX or masks[0] & BT or any(masks[j] != masks[j % 6] for j in range(6, 12)):
            continue
        x, anchor, z = masks[1:4]
        xi, zi = pair_index(x), pair_index(z)
        if xi is not None and zi is not None and abs(xi - zi) == 1 and anchor & BT and not anchor & FX and anchor not in (x, z) and masks[2] == masks[4] and masks[1] == masks[5]:
            emit("hand_moving_trill", "FX가 낀 반복구절", seq, fixed_input=token(anchor), moving_combinations=[token(x), token(z)],
                 phrase_unit=[token(m) for m in masks[:6]], phrase_period_onsets=6,
                 interpretation="full repeated input phrase including FX; measured variant of user hand-moving-trill reference")

    # BT singleton stairs retain intervening FX as context.
    for i in range(len(projected) - 3):
        seq = projected[i:i + 16]
        run = []
        for p in seq:
            mask = p["new"] & BT
            if not singleton(mask):
                break
            lane = mask.bit_length() - 1
            if run:
                prev = (run[-1]["new"] & BT).bit_length() - 1
                gap = p["q"] - run[-1]["q"]
                if abs(lane - prev) != 1 or gap > 1 + EPS:
                    break
                if len(run) > 1 and abs(gap - (run[1]["q"] - run[0]["q"])) > EPS:
                    break
                if len(run) > 1:
                    earlier = (run[-2]["new"] & BT).bit_length() - 1
                    if lane - prev != prev - earlier and prev not in (0, 3):
                        break
            run.append(p)
        if len(run) < 4:
            continue
        indices = [(p["new"] & BT).bit_length() - 1 for p in run]
        signs = [b - a for a, b in zip(indices, indices[1:])]
        turns = sum(a != b for a, b in zip(signs, signs[1:]))
        if turns and len(run) >= 7 and {0, 3}.issubset(indices):
            emit("staircase", "왕복계단", run, bt_projection=["ABCD"[n] for n in indices], turns=turns, projection="BT new inputs; FX remains in full evidence")
        prefix_length = next((j + 1 for j in range(1, len(signs)) if signs[j] != signs[0]), len(run))
        if prefix_length >= 4:
            emit("staircase", "단방향 계단", run[:prefix_length], bt_projection=["ABCD"[n] for n in indices[:prefix_length]], turns=0, projection="BT new inputs; FX remains in full evidence")

    for i in range(len(ps) - 5):
        seven = ps[i:i + 7]
        if len(seven) == 7 and uniform(seven) and all(singleton(p["new"]) and p["new"] & BT for p in seven):
            even, odd = [p["new"] for p in seven[::2]], [p["new"] for p in seven[1::2]]
            if len(set(even)) == 1 and len(set(odd)) >= 3 and even[0] not in odd:
                emit("anchor_variable", "고정 축＋사이 입력 변화", seven, anchor=token(even[0]), moving=[token(x) for x in odd])

        # Smallest period must be 3 or 4; ABAB is already period_two.
        for k in (3, 4):
            seq = ps[i:i + 2 * k]
            if len(seq) < 2 * k:
                continue
            masks = [p["new"] for p in seq]
            gaps = [b["q"] - a["q"] for a, b in zip(seq, seq[1:])]
            if max(gaps) > 1 + EPS:
                continue
            if all(masks[j] == masks[j % k] for j in range(len(masks))) and not any(all(masks[j] == masks[j % d] for j in range(len(masks))) for d in range(1, k)) and all(abs(gaps[j] - gaps[j % k]) <= EPS for j in range(k, len(gaps))):
                emit("motif", "동일 묶음 반복", seq, period=k, motif=[token(x) for x in masks[:k]])
        six = ps[i:i + 6]
        if uniform(six) and all(singleton(p["new"]) and p["new"] & BT for p in six):
            lanes = [p["new"].bit_length() - 1 for p in six]
            delta = lanes[3] - lanes[0]
            if abs(delta) == 1 and all(lanes[j + 3] - lanes[j] == delta for j in range(3)) and len(set(lanes[:3])) == 3:
                emit("motif", "묶음 이동", six, period=3, lane_shift=delta, motif=[token(p["new"]) for p in six[:3]])

        # The changing side is required: fixed two-combination trills stay distinct.
        seq = ps[i:i + 6]
        if uniform(seq):
            kinds = ["BT" if p["new"] & BT and not p["new"] & FX else "FX" if p["new"] & FX and not p["new"] & BT else "mixed" for p in seq]
            if "mixed" not in kinds and all(kinds[j] != kinds[j + 1] for j in range(5)) and (len({p["new"] for p in seq[::2]}) > 1 or len({p["new"] for p in seq[1::2]}) > 1):
                emit("bt_fx_weave", "BT·FX 순차 혼합", seq, input_families=kinds)

    for i in range(len(ps) - 3):
        seq = ps[i:i + 4]
        masks = [p["new"] for p in seq]
        if uniform(seq) and all(not singleton(x) for x in masks) and all(a != b for a, b in zip(masks, masks[1:])):
            common = masks[0] & masks[1] & masks[2] & masks[3]
            if common:
                emit("chord_relation", "공통 버튼 반복", seq, common_reinput_lanes=names(common), adjacent_intersections=[names(a & b) for a, b in zip(masks, masks[1:])])
            elif all(a & b == 0 for a, b in zip(masks, masks[1:])):
                emit("chord_relation", "조합 전체 전환", seq, adjacent_intersections=[[], [], []])

    # Exact fixed-state stretches, including releases occurring between onsets.
    group, state = [], None
    for p in stream.points + [{"new": 0, "before": 0, "after": 0}]:
        if p["before"] != p["after"] or not p["after"] or p["after"] != state or (group and p.get("q", group[-1]["q"]) - group[-1]["q"] > 1 + EPS):
            if len(group) >= 6:
                emit("hold_state", "고정 유지 위 입력", group[:24], fixed_held_lanes=names(state))
            group = []
            state = p["after"] if p["before"] == p["after"] and p["after"] else None
        if state is not None and p["new"]:
            group.append(p)

    for i in range(0, len(ps) - 7):
        seq = ps[i:i + 8]
        if max(b["q"] - a["q"] for a, b in zip(seq, seq[1:])) > 1 + EPS:
            continue
        local = stream.local_points(seq[0]["q"], seq[-1]["q"])
        transitions = [p for p in local if p["before"] != p["after"]]
        starts, ends = 0, 0
        for p in transitions:
            starts |= p["start"]
            ends |= p["end"]
        if len(transitions) >= 3 and len(names(starts)) >= 2 and len(names(ends)) >= 2 and len({p["after"] for p in transitions}) >= 3:
            emit("hold_state", "유지 대상 전환", seq, transition_count=len(transitions), started_lanes=names(starts), ended_lanes=names(ends))

    offsets = []
    for boundary in (p for p in stream.points if p["start"] or p["end"]):
        idx = bisect.bisect_left(stream.oqs, boundary["q"])
        nearby = [j for j in (idx - 1, idx, idx + 1) if 0 <= j < len(ps) and ps[j]["q"] != boundary["q"]]
        if not nearby:
            continue
        nearest = min(nearby, key=lambda j: abs(ps[j]["q"] - boundary["q"]))
        other = ps[nearest]
        local_onsets = ps[max(0, nearest - 2):nearest + 3]
        other_gaps = [b["q"] - a["q"] for a, b in zip(local_onsets, local_onsets[1:])]
        if not other_gaps:
            continue
        reference = statistics.median(other_gaps)
        delta = other["q"] - boundary["q"]
        bref = [r for r in boundary["refs"] if r.startswith("holds:")]
        b_unc = [stream.uncertainty_beats(boundary, r) for r in bref]
        o_unc = [stream.uncertainty_beats(other, r) for r in other["refs"] if r.startswith(("chips:", "holds:"))]
        bound = max(b_unc) + max(o_unc) if b_unc and o_unc and all(x is not None for x in b_unc + o_unc) else None
        e = {"boundary_quarter_beat": boundary["q"], "other_quarter_beat": other["q"],
             "boundary_starts": names(boundary["start"]), "boundary_ends": names(boundary["end"]),
             "other_new": names(other["new"]), "signed_offset_beats": delta,
             "signed_offset_ms": (other["seconds"] - boundary["seconds"]) * 1000,
             "local_median_onset_gap_beats": reference, "relative_offset": abs(delta) / reference,
             "local_onset_gaps_beats": other_gaps,
             "local_onset_quarter_beats": [p["q"] for p in local_onsets],
             "source_uncertainty_sum_beats": bound,
             "separation_exceeds_reported_uncertainty": bound is not None and abs(delta) > bound + EPS,
             "interpretation": "continuous observed timing relation; no small-offset difficulty threshold"}
        offsets.append((e["relative_offset"], abs(delta), min(boundary["q"], other["q"]), max(boundary["q"], other["q"]), e))
    # This is explicit per-chart example sampling, not a count of all offset pairs.
    seen = set()
    for _, _, a, b, e in sorted(offsets, key=lambda r: (not r[4]["separation_exceeds_reported_uncertainty"], r[0], r[1])):
        if (a, b) in seen:
            continue
        found.append(("boundary_offset", "홀드 경계 시차 관측", a, b, e))
        seen.add((a, b))
        if len(seen) == 4:
            break

    # Keep maximal overlapping demonstrations for a structural subtype. Fixed-size
    # windows remain local observations; do not merge them into unverified phrases.
    result = []
    by_type = defaultdict(list)
    for row in found:
        by_type[row[:2]].append(row)
    for key, rows in by_type.items():
        rows.sort(key=lambda r: (r[2], -(r[3] - r[2])))
        for row in rows:
            if result and result[-1][:2] == key and row[2] >= result[-1][2] and row[3] <= result[-1][3] + EPS:
                continue
            if key[0] != "boundary_offset" and any(r[:2] == key and max(r[2], row[2]) < min(r[3], row[3]) - EPS for r in result[-4:]):
                continue
            result.append(row)
    return sorted(result, key=lambda r: (r[2], r[0], r[1]))


def describe(stream, row, entry, sha):
    cat, subtype, a, b, evidence = row
    local = stream.local_points(a, b)
    onsets = [p for p in local if p["new"]]
    mask = 0
    held = 0
    for p in local:
        mask |= p["new"]
    # A hold ending exactly at the first input, or starting only at the final
    # input, does not constrain the positive-duration interval of this pattern.
    for p, following in zip(local, local[1:]):
        if following["q"] > p["q"]:
            held |= p["after"]
    gaps = [(y["seconds"] - x["seconds"]) * 1000 for x, y in zip(onsets, onsets[1:])]
    qgaps = [y["q"] - x["q"] for x, y in zip(onsets, onsets[1:])]
    per_lane = {}
    for lane in LANES:
        seq = [p for p in onsets if p["new"] & BIT[lane]]
        intervals = [(y["seconds"] - x["seconds"]) * 1000 for x, y in zip(seq, seq[1:])]
        if intervals:
            per_lane[lane] = {"min_ms": min(intervals), "max_ms": max(intervals)}
    knobs = []
    for kind in ("knob_connections", "knob_moves", "knob_paths"):
        for obj in stream.data[kind]:
            start, end = (obj["points"][0], obj["points"][-1]) if kind == "knob_paths" else (obj["start"], obj["end"])
            if start["quarter_beat"] < b and end["quarter_beat"] > a:
                knobs.append(obj["knob"])
    for s in stream.data["slams"]:
        if a <= s["quarter_beat"] <= b:
            knobs.append(s["knob"])
    # An FX from a different phrase never enters this local union.
    combined = mask | held
    if cat == "period_two" and subtype == "상하트릴":
        primary = "BT·FX 복합" if not held else "롱잡·BT·FX 복합"
    elif cat == "period_two" and not held and not knobs:
        primary = "단순 트릴"
    elif held and combined & BT and combined & FX:
        primary = "롱잡·BT·FX 복합"
    elif held:
        primary = "롱잡·노브 복합" if knobs else "롱잡"
    elif combined & BT and combined & FX:
        primary = "BT·FX 복합"
    elif knobs:
        primary = "노브·버튼 복합"
    elif cat in ("chord_relation", "overlap_trill", "overlap_staircase", "hand_moving_trill"):
        primary = {"overlap_trill": "겹트릴", "overlap_staircase": "겹계단", "hand_moving_trill": "손이동 트릴"}.get(cat, "동시치기")
    else:
        primary = "BT 입력" if combined & BT else "FX 입력"
    if cat == "period_two" and primary in ("BT 입력", "FX 입력"):
        primary = "트릴"
    seq = [point_record(p) for p in local]
    bt_points = [p for p in onsets if p["new"] & BT]
    focus = bt_points if cat in ("staircase", "overlap_staircase", "overlap_trill", "hand_moving_trill") else onsets
    focus_ms = [(v["seconds"] - u["seconds"]) * 1000 for u, v in zip(focus, focus[1:])]
    focus_beats = [v["q"] - u["q"] for u, v in zip(focus, focus[1:])]
    fx_points = [p for p in onsets if p["new"] & FX]
    fx_hold_spans = []
    for h in stream.data["holds"]:
        x, y = max(a, h["start"]["quarter_beat"]), min(b, h["end"]["quarter_beat"])
        if h["lane"].startswith("FX-") and x < y:
            fx_hold_spans.append({"lane": h["lane"], "start_q": x, "end_q": y})
    bt_masks = [p["new"] & BT for p in bt_points]
    period = next((n for n in range(2, len(bt_masks) // 2 + 1) if all(m == bt_masks[j % n] for j, m in enumerate(bt_masks))), None)
    units = []
    if period:
        bt_qs = [p["q"] for p in bt_points]
        for unit, start_idx in enumerate(range(0, len(bt_points), period)):
            lo = bt_qs[start_idx]
            hi = bt_qs[start_idx + period] if start_idx + period < len(bt_points) else b
            is_last = start_idx + period >= len(bt_points)
            inside = [p for p in fx_points if lo <= p["q"] < hi or (is_last and p["q"] == b)]
            units.append({"unit": unit + 1, "bt_onsets": len(bt_points[start_idx:start_idx + period]), "fx_inputs": sum(len(names(p["new"] & FX)) for p in inside), "right_clipped": start_idx + period >= len(bt_points)})
    fx = {"input_count": sum(len(names(p["new"] & FX)) for p in fx_points), "onset_count": len(fx_points),
          "chip_count": sum(len(names(p["chip"] & FX)) for p in fx_points), "hold_start_count": sum(len(names(p["start"] & FX)) for p in fx_points),
          "with_bt_onsets": sum(bool(p["new"] & BT) for p in fx_points), "between_bt_onsets": sum(not p["new"] & BT for p in fx_points),
          "bt_onset_count": len(bt_points), "held_spans": fx_hold_spans,
          "events": [{"q": p["q"], "lanes": names(p["new"] & FX), "with_bt": bool(p["new"] & BT)} for p in fx_points],
          "bt_repeat_period_onsets": period, "repeat_units": units,
          "classification": "FX 입력＋유지" if fx_points and fx_hold_spans else "FX 입력 포함" if fx_points else "FX 유지만" if fx_hold_spans else "FX 없음"}
    hand_context = None
    if cat == "period_two":
        left, right = mask & (3 | BIT["FX-L"]), mask & (12 | BIT["FX-R"])
        side = "왼손형" if left and not right else "오른손형" if right and not left else "양손형"
        hand_context = {"mode": side, "basis": "user_approved_default_layout", "mapping": "A·B·FX-L 왼손 / C·D·FX-R 오른손 가정", "actual_fingering_confirmed": False,
                        "knob_context_present": bool(knobs), "vertical_pair": subtype == "상하트릴",
                        "vertical_label_provenance": "explicit_user_reference_FX-R_D" if mask == (BIT["FX-R"] | BIT["BT-D"]) else "mirror_extension_of_user_reference" if subtype == "상하트릴" else None}
    sig = hashlib.sha256(enc([entry["chart_key"], cat, subtype, a, b, sha]).encode("utf-8")).hexdigest()[:20]
    step = focus_beats[0] if focus_beats and all(abs(x - focus_beats[0]) <= EPS for x in focus_beats) else None
    notation = None
    if step and cat != "boundary_offset":
        f = Fraction(4 / step).limit_denominator(192)
        notation = (str(f.numerator) + "분") if f.denominator == 1 else (str(Fraction(step).limit_denominator(192)) + "박 간격")
    result = {"id": sig, "category": cat, "subtype": subtype, "primary": primary,
        "chart_key": entry["chart_key"], "songid": entry.get("songid"), "song": stream.data["song"],
        "difficulty": stream.data["difficulty"], "source_level": entry.get("level"),
        "source_url": stream.data["source_url"], "chart_path": entry["chart_json"], "chart_sha256": sha,
        "review_status": stream.data.get("review_status", "pending_user"), "classification_status": "assistant_variant_candidate_pending_user_review" if subtype == "FX 혼합 변형 후보" else "assistant_rule_match_pending_user_review",
        "start": stream.locate(a), "last_event": stream.locate(b), "end_semantics": "last observed event inclusive; not an inferred whole-phrase boundary",
        "duration_seconds": stream.seconds(b) - stream.seconds(a), "onset_count": len(onsets),
        "sequence": " → ".join(token(p["new"]) for p in onsets), "points": seq,
        "gap_beats": qgaps, "gap_ms": gaps, "gap_ms_min": min(gaps) if gaps else None, "gap_ms_max": max(gaps) if gaps else None,
        "uniform_step_beats": step, "rhythm_label": notation, "same_lane_reinput": per_lane,
        "focus_gap_ms": focus_ms, "focus_gap_beats": focus_beats,
        "focus_speed_basis": "BT 진행" if focus is bt_points else "새 입력",
        "sixteenth_equivalent_bpm": {"min": 15000 / max(focus_ms), "max": 15000 / min(focus_ms)} if focus_ms else None,
        "fx_integration": fx, "hand_context": hand_context,
        "held_lanes_observed": names(held), "knob_context": sorted(set(knobs)), "evidence": evidence}
    refine_fx_phrase_units(result)
    apply_user_feedback(result)
    return result


SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE charts(chart_key TEXT PRIMARY KEY,song TEXT,difficulty TEXT,sha256 TEXT,path TEXT,metadata TEXT);
CREATE TABLE patterns(id TEXT PRIMARY KEY,category TEXT,subtype TEXT,chart_key TEXT,start_q REAL,last_q REAL,primary_label TEXT,onsets INTEGER,min_gap_ms REAL,max_gap_ms REAL,evidence TEXT);
CREATE INDEX pattern_category ON patterns(category,subtype,min_gap_ms);
CREATE INDEX pattern_chart ON patterns(chart_key,start_q);
"""


def choose_examples(db):
    categories = json.loads((OUT / "taxonomy.json").read_text(encoding="utf-8"))["categories"]
    selections = []
    already = set()
    known_songs = {"1889", "1103", "2229", "1260", "0636", "1361", "2085", "0381", "1043", "1364", "1389", "1663", "2060", "2157", "2316"}
    for cat in categories:
        rows = [json.loads(r[0]) for r in db.execute("SELECT evidence FROM patterns WHERE category=?", (cat["id"],))]
        # Representative selection is transparent: simple context, clear repeated
        # evidence, distinct songs, then an input-speed neighbor. Never difficulty.
        def score(r):
            unfamiliar = str(r.get("songid", "")).lstrip("0") not in {s.lstrip("0") for s in known_songs}
            context = len(r["knob_context"]) * 2 + bool(r["held_lanes_observed"])
            if cat["id"] == "hold_state":
                context = len(r["knob_context"])
            if cat["id"] == "boundary_offset":
                return (not r["evidence"]["separation_exceeds_reported_uncertainty"], abs(r["evidence"]["signed_offset_ms"]), r["evidence"]["relative_offset"], context, unfamiliar, r["chart_key"], r["start"]["quarter_beat"])
            # Give clear examples of the proposed structure, rather than arbitrary
            # longest/densest windows. Existing discussions only get a tie break.
            useful = 6 <= r["onset_count"] <= 16
            preferred_lanes = 0
            if r["subtype"] == "상하트릴":
                preferred_lanes = not all(x in r["sequence"] for x in ("D", "R"))
            elif r["subtype"] == "한손 BT 트릴":
                preferred_lanes = not all(x in r["sequence"] for x in ("C", "D"))
            return (preferred_lanes, not useful, context, not unfamiliar, -min(r["onset_count"], 16), r["chart_key"], r["start"]["quarter_beat"])
        rows.sort(key=score)
        picked = []
        references = []
        if cat.get("user_reference"):
            references.append({**cat["user_reference"], "role": "사용자 기준 구간"})
        if cat["id"] == "hand_moving_trill":
            references += [{"chart_key": "1362-mxm", "measure": 92, "subtype": "FX가 낀 반복구절", "role": "후반·FX 단서로 찾은 변형 후보"},
                           {"chart_key": "1462-mxm", "measure": 88, "subtype": "FX 혼합 변형 후보", "role": "후반·FX 단서로 찾은 변형 후보"}]
        for ref in references:
            pool = [r for r in rows if r["chart_key"] == ref["chart_key"] and r["start"]["measure"] == ref["measure"] and (not ref.get("subtype") or r["subtype"] == ref["subtype"])]
            if pool:
                picked.append(dict(min(pool, key=score), example_role=ref["role"]))
        # Include both subtypes wherever the taxonomy declares them.
        subtypes = cat.get("subtypes", [])
        if cat["id"] == "staircase":
            subtypes = ["왕복계단", "단방향 계단"]
        for subtype in subtypes:
            if any(r["subtype"] == subtype for r in picked) or (cat["id"] == "hand_moving_trill" and len(picked) >= 3):
                continue
            pool = [r for r in rows if r["subtype"] == subtype and r["songid"] not in {x["songid"] for x in picked}]
            if pool:
                if cat["id"] == "period_two" and subtype == "한손 BT 트릴" and picked:
                    right_hand = [r for r in pool if r["hand_context"]["mode"] == "오른손형" and not r["knob_context"] and not r["held_lanes_observed"]]
                    if right_hand:
                        target = statistics.median(picked[0]["focus_gap_ms"])
                        pool.sort(key=lambda r: (r not in right_hand, abs(statistics.median(r["focus_gap_ms"]) / target - 1), score(r)))
                        picked.append(pool[0])
                    else:
                        picked.append(min(pool, key=lambda r: (r["songid"] in already, score(r))))
                else:
                    picked.append(min(pool, key=lambda r: (r["songid"] in already, score(r))))
        if not picked and rows:
            picked = [min(rows, key=lambda r: (r["songid"] in already, score(r)))]
        anchor = picked[0] if picked else None
        speed_neighbor = None
        if anchor and anchor["uniform_step_beats"] is not None:
            pool = []
            for r in rows:
                if r["songid"] in {x["songid"] for x in picked} or r["subtype"] != anchor["subtype"] or r["uniform_step_beats"] is None:
                    continue
                # Every interval participates, including local tempo changes.
                if cat["id"] == "staircase" and r["fx_integration"]["classification"] != anchor["fx_integration"]["classification"]:
                    continue
                lo, hi = min(anchor["focus_gap_ms"]) / max(r["focus_gap_ms"]), max(anchor["focus_gap_ms"]) / min(r["focus_gap_ms"])
                if lo >= 0.8 and hi <= 1.25:
                    pool.append((max(abs(lo - 1), abs(hi - 1)), r["songid"] in already, score(r), r, lo, hi))
            if pool:
                _, _, _, speed_neighbor, lo, hi = min(pool, key=lambda x: x[:3])
                speed_neighbor = dict(speed_neighbor, speed_reference_id=anchor["id"], speed_ratio_range=[lo, hi], speed_comparison_scope="same structural subtype, uniform beat spacing; all observed real gaps bound the ratio; not exact lane/hold equivalence")
                picked.append(speed_neighbor)
        if cat["id"] == "staircase":
            for fx_kind in ("FX 없음", "FX 입력 포함", "FX 유지만", "FX 입력＋유지"):
                pool = [r for r in rows if r["subtype"] == "왕복계단" and r["fx_integration"]["classification"] == fx_kind and r["songid"] not in {x["songid"] for x in picked}]
                if pool and not any(r["fx_integration"]["classification"] == fx_kind for r in picked):
                    picked.append(min(pool, key=score))
        max_examples = 6 if cat["id"] in ("period_two", "staircase") else 3
        for r in rows:
            if len(picked) >= max_examples:
                break
            if r["songid"] not in {x["songid"] for x in picked}:
                picked.append(r)
        picked = picked[:max_examples]
        already.update(r["songid"] for r in picked)
        selections.append({**cat, "catalog_windows": len(rows), "charts": len({r["chart_key"] for r in rows}), "examples": picked})
    return selections


def enrich_examples(selections):
    cache = {}
    for cat in selections:
        for r in cat["examples"]:
            apply_user_feedback(r)
            if r["chart_path"] not in cache:
                raw = stable_bytes(ROOT / r["chart_path"])
                if hashlib.sha256(raw).hexdigest() != r["chart_sha256"]:
                    raise ValueError("selected source changed: " + r["chart_key"])
                cache[r["chart_path"]] = json.loads(raw.decode("utf-8-sig"))
            data = cache[r["chart_path"]]
            a, b = r["start"]["quarter_beat"], r["last_event"]["quarter_beat"]
            stream = Stream(data)
            ca, cb = a, b
            targets = []
            if r["category"] == "boundary_offset":
                e = r["evidence"]
                boundary = e["boundary_quarter_beat"]
                targets = [h for h in data["holds"] if h["start"]["quarter_beat"] == boundary or h["end"]["quarter_beat"] == boundary]
                ca, cb = max(0, a - 1), min(stream.mqs[-1] + stream.measures[-1]["beats_per_measure"], b + 1)
                for h in targets:
                    if h["start"]["quarter_beat"] >= a - 4:
                        ca = min(ca, h["start"]["quarter_beat"] - .25)
                    if h["end"]["quarter_beat"] <= b + 4:
                        cb = max(cb, h["end"]["quarter_beat"] + .25)
                ca = max(0, ca)
            r["display_context"] = {"start": stream.locate(ca), "end": stream.locate(cb), "points": [point_record(p) for p in stream.local_points(ca, cb)],
                                    "meaning": "display-only context; detected interval and exact source times remain unchanged"}
            r["holds"] = [{"lane": h["lane"], "start_q": h["start"]["quarter_beat"], "end_q": h["end"]["quarter_beat"],
                "start": stream.locate(h["start"]["quarter_beat"]), "end": stream.locate(h["end"]["quarter_beat"]),
                "id": h["id"], "is_boundary_target": h in targets} for h in data["holds"] if h["start"]["quarter_beat"] <= cb and h["end"]["quarter_beat"] >= ca]
            if r["category"] == "boundary_offset":
                e = r["evidence"]
                r["boundary_display"] = {"boundary": stream.locate(e["boundary_quarter_beat"]), "other": stream.locate(e["other_quarter_beat"]),
                    "boundary_description": " · ".join(filter(None, ["·".join(e["boundary_starts"]) + " 롱 시작" if e["boundary_starts"] else "", "·".join(e["boundary_ends"]) + " 롱 종료" if e["boundary_ends"] else ""])),
                    "other_description": "·".join(e["other_new"]) + " 새 입력"}
            r["source_issues"] = data.get("issues", [])
            r["tempo_context"] = [{"quarter_beat": t["quarter_beat"], "bpm": t["bpm"]} for i, t in enumerate(data["tempo_events"]) if t["quarter_beat"] <= b and (i == len(data["tempo_events"]) - 1 or data["tempo_events"][i + 1]["quarter_beat"] > a)]


def position(r):
    a, b = r["start"], r["last_event"]
    return f'{a["measure"]}:{a["beat_offset"]:g}–{b["measure"]}:{b["beat_offset"]:g}'


def write_review(report):
    template = (OUT / "review-template.html").read_text(encoding="utf-8")
    payload = enc(report).replace("<", "\\u003c").replace("&", "\\u0026")
    script = (OUT / "review.js").read_text(encoding="utf-8")
    (OUT / "report.html").write_text(template.replace("__REPORT_DATA__", payload).replace("__REVIEW_SCRIPT__", script), encoding="utf-8")
    lines = ["# 패턴 분류 실험 " + report["taxonomy"]["version"], "", f'{report["created_at_kst"][:10]} · {report["charts_scanned"]:,}채보 · {report["patterns_stored"]:,}개 구간 태그', "", "사용자가 명명한 겹트릴·겹계단·상하트릴·손이동 트릴·FX 복합 동타를 반영했다. 기준 구간과 후반·FX 단서로 찾은 변형 후보를 구별한다. 체감 유사도·난도·실제 운지는 미검증이며 분류 태그는 중복될 수 있다.", "", "구간의 마지막 표기는 마지막 관측 입력/경계이며 포함한다. 마디 뒤 숫자는 0부터 세는 4분음표 박 오프셋이다.", ""]
    for cat in report["categories"]:
        lines.extend([f'## {cat["label"]}', "", cat["definition"], "", f'{cat["charts"]:,}채보 / {cat["catalog_windows"]:,}개 저장 구간', "", "| 곡·난도 | 구간 | 세부 분류 | 진행 속도 | BT·FX 입력 | 배열 |", "|---|---|---|---|---|---|"])
        for r in cat["examples"]:
            gaps = f'{r["gap_ms_min"]:.2f}–{r["gap_ms_max"]:.2f} ms' if r["gap_ms_min"] is not None else "별도 시차 관측"
            speed = r["sixteenth_equivalent_bpm"]
            if speed:
                gaps = f'BPM {speed["min"]:.1f}–{speed["max"]:.1f}의 16분 간격 환산 / ' + gaps
            fx = r["fx_integration"]
            inputs = f'BT {fx["bt_onset_count"]}타점 / FX {fx["input_count"]}입력·{fx["onset_count"]}타점'
            lines.append(f'| [{r["song"]} {r["difficulty"]}]({r["source_url"]}) | {position(r)} | {r["subtype"]} | {gaps} | {inputs} | {r["sequence"]} |')
        lines.append("")
        for r in cat["examples"]:
            for feedback in r.get("user_feedback", []):
                lines.extend([f'사용자 피드백 · **{r["song"]} {r["difficulty"]} {position(r)}**: {feedback["message"]}', ""])
    lines.extend(["## 범위와 한계", "", *["- " + x for x in report["limitations"]], "", "재현: `python -m pattern_taxonomy.build`", ""])
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit-charts", type=int)
    parser.add_argument("--review-only", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    started = time.perf_counter()
    taxonomy = json.loads((OUT / "taxonomy.json").read_text(encoding="utf-8"))
    if args.review_only:
        report = json.loads((OUT / "report.json").read_text(encoding="utf-8"))
        write_review(report)
        return
    path = database_path(OUT / "catalog.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    workpath = path.with_name("catalog.build.sqlite")
    if workpath.exists():
        workpath.unlink()
    db = sqlite3.connect(str(workpath))
    db.executescript(SCHEMA)
    manifest_path = ROOT / "corpus/manifest.json"
    before_manifest = stable_bytes(manifest_path)
    entries = discover(ROOT, manifest_path, samples=False)
    if args.limit_charts:
        entries = entries[:args.limit_charts]
    counts, exclusions, statuses = Counter(), [], Counter()
    for n, item in enumerate(entries, 1):
        try:
            raw, sha, _, metadata, status_bytes = load_entry(ROOT, item)
            data = json.loads(raw.decode("utf-8-sig"))
            stream = Stream(data)
            detected = detect(stream)
            records = [describe(stream, row, item["entry"], sha) for row in detected]
            moving = [row for row in detected if row[0] == "hand_moving_trill" and row[1] != "FX 혼합 변형 후보"]
            for record in records:
                if record["category"] == "motif" and any(row[2] <= record["start"]["quarter_beat"] and row[3] >= record["last_event"]["quarter_beat"] for row in moving):
                    record["related_structure_tags"] = ["손이동 트릴"]
                    if record["primary"] in ("BT 입력", "동시치기"):
                        record["primary"] = "손이동 트릴"
            # Retain only an immutable chart snapshot consistent with its success marker.
            if stable_bytes(item["status_path"]) != status_bytes or hashlib.sha256(stable_bytes(item["path"])).hexdigest() != sha:
                raise ValueError("source/status changed during analysis")
            with db:
                db.execute("INSERT INTO charts VALUES(?,?,?,?,?,?)", (item["key"], data["song"], data["difficulty"], sha, item["entry"]["chart_json"], enc(metadata)))
                db.executemany("INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?,?,?,?)", ((r["id"], r["category"], r["subtype"], r["chart_key"], r["start"]["quarter_beat"], r["last_event"]["quarter_beat"], r["primary"], r["onset_count"], r["gap_ms_min"], r["gap_ms_max"], enc(r)) for r in records))
            counts.update(r["category"] for r in records)
            statuses[data.get("review_status", "pending_user")] += 1
        except (OSError, ValueError, KeyError, TypeError) as exc:
            exclusions.append({"chart_key": item["key"], "reason": str(exc)})
        if n % 100 == 0 or n == len(entries):
            print(enc({"processed": n, "total": len(entries), "patterns": sum(counts.values()), "excluded": len(exclusions), "seconds": round(time.perf_counter() - started, 2)}), flush=True)
    selections = choose_examples(db)
    enrich_examples(selections)
    report = {"schema_version": "0.2.0", "created_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(),
        "taxonomy": taxonomy, "manifest_sha256": hashlib.sha256(before_manifest).hexdigest(),
        "manifest_changed_during_run": stable_bytes(manifest_path) != before_manifest,
        "charts_selected": len(entries), "charts_scanned": db.execute("SELECT COUNT(*) FROM charts").fetchone()[0],
        "patterns_stored": sum(counts.values()), "category_counts": dict(counts), "excluded": exclusions,
        "review_status_counts": dict(statuses), "categories": selections,
        "elapsed_seconds": time.perf_counter() - started,
        "limitations": ["구조 태그와 대표 구간 선정은 assistant 제안이며 사용자 검토 전이다. 난도 점수나 특정 운지를 추정하지 않는다.",
            "사전 분류 후보는 현재 manifest의 성공 상태·원본 SHA·저장 검증 자료를 확인한 채보만 사용한다.",
            "검출 조건과 최소 길이는 실험적이다. 미검출은 해당 패턴 부재를 뜻하지 않는다. 한 구간에 여러 태그가 붙을 수 있다.",
            "범위는 검출된 국소 창이며 음악적 구절 전체나 최적 연습 경계를 확정한 것이 아니다.",
            "BT 계단은 BT 입력 투영으로 찾지만 사이 FX와 홀드·노브를 전체 근거에 유지한다. 다른 구절의 FX로 복합이라 분류하지 않는다.",
            "시차 관측은 채보별 상대 시차가 작은 4개를 보관한다. 작은 시차의 체감 임계값·가중치는 없으며 원본 불확실성을 별도 표시한다.",
            "속도비 예시는 동일 구조 세부 태그와 균등 박 간격을 기준으로 한다. 정확한 레인·홀드 상태 일치나 동일 체감 난도를 뜻하지 않는다.",
            "게임 스크롤·배속은 알 수 없다. 이 도식의 간격과 원본 이미지 pixels per beat는 실제 화면상 판독 난도 수치가 아니다.",
            "원본 자동 전사는 사람 검토 전이다. 홀드 끝은 래스터 경계이며 실제 해제 동작을 관측한 값이 아니다.",
            "사용자 기준 구간을 우선 보여주고 후반·FX 단서로 찾은 변형 후보는 별도 표시한다. 나머지 예시는 문맥·길이·곡 중복 회피로 선정하며 난점 예측 검증으로 보지 않는다.",
            "한손형·양손형은 사용자가 동의한 기본 배치의 분류이며 실제 운지나 강제 손 배치를 확정하지 않는다. 상하트릴과 수평 BT 트릴은 별도 검색 scope로 구별한다.",
            "속도는 실제 입력 간격에서 BPM의 16분 간격 환산값으로 표시한다. 원래 BPM·리듬·ms를 보존하며 평균으로 변속과 불균등 간격을 감추지 않는다."]}
    with db:
        db.execute("INSERT INTO meta VALUES('taxonomy',?)", (enc(taxonomy),))
        db.execute("INSERT INTO meta VALUES('summary',?)", (enc({k: v for k, v in report.items() if k not in ("taxonomy", "categories")}),))
    integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    db.close()
    if integrity != "ok":
        raise ValueError("new catalog failed integrity check")
    workpath.replace(path)
    report["sqlite_integrity"] = integrity
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_review(report)
    print(enc({"charts": report["charts_scanned"], "patterns": report["patterns_stored"], "integrity": integrity, "seconds": round(report["elapsed_seconds"], 2)}))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
