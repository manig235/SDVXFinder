"""User-calibrated direction-and-rhythm representation, separate from geometry.

Uses calibrated quarter_beat timestamps, including variable-meter measures.
Original positions, paths, and extraction data are never overwritten.
"""
from pathlib import Path
import base64
import hashlib
import io
import json
from PIL import Image

ROOT = Path(__file__).parent
KNOWLEDGE = ROOT.parents[1] / "pattern-knowledge.json"
RULE_ID = "absorb-direction-compatible-knob-slams"
VIZ = Path(r"C:\Users\Manig\.codex\visualizations\2026\10\23\01a1697d-f509-7cd3-b1d9-cabfd81b02fa")
EPS = 1e-6


def active(interval, t):
    return interval["start"]["quarter_beat"] <= t < interval["end"]["quarter_beat"]


def direction_states(chart, low, high, knob, moves_override=None, slam_boundaries=None):
    moves = [e for e in (chart["knob_moves"] if moves_override is None else moves_override) if e["knob"] == knob
             and e["start"]["quarter_beat"] < high and e["end"]["quarter_beat"] > low]
    connections = [e for e in chart["knob_connections"] if e["knob"] == knob
                   and e["start"]["quarter_beat"] < high and e["end"]["quarter_beat"] > low]
    slams = ({e["quarter_beat"] for e in chart["slams"] if e["knob"] == knob and low <= e["quarter_beat"] < high}
             if slam_boundaries is None else set(slam_boundaries))
    boundaries = {low, high, *slams}
    for e in moves + connections:
        boundaries.update((max(low, e["start"]["quarter_beat"]), min(high, e["end"]["quarter_beat"])))
    boundaries = sorted(boundaries)
    result = []
    for a, b in zip(boundaries, boundaries[1:]):
        if b - a < EPS:
            continue
        mid = (a + b) / 2
        current = [e for e in moves if active(e, mid)]
        state = current[0]["direction"] if current else "connected" if any(active(e, mid) for e in connections) else "inactive"
        segment = {"start": round(a - low, 6), "end": round(b - low, 6), "state": state,
                   "move_ids": [e["id"] for e in current]}
        # Only retained counter-direction slams prevent merging in the final view.
        if result and result[-1]["state"] == state and a not in slams and abs(result[-1]["end"] - (a - low)) < EPS:
            result[-1]["end"] = segment["end"]
            result[-1]["move_ids"] = sorted(set(result[-1]["move_ids"] + segment["move_ids"]))
        else:
            result.append(segment)
    return result


def connected_between(chart, knob, a, b):
    if b - a < EPS:
        return True
    cursor = a
    intervals = sorted((e["start"]["quarter_beat"], e["end"]["quarter_beat"])
                       for e in chart["knob_connections"] if e["knob"] == knob)
    for start, end in intervals:
        if end < cursor - EPS:
            continue
        if start > cursor + EPS:
            return False
        cursor = max(cursor, end)
        if cursor >= b - EPS:
            return True
    return False


def classify_slam(chart, slam):
    """Use full-chart neighbors; a crop cannot change a slam's classification."""
    knob, t = slam["knob"], slam["quarter_beat"]
    others = [s["quarter_beat"] for s in chart["slams"] if s["knob"] == knob and s["id"] != slam["id"]]
    prev_limit = max((q for q in others if q < t - EPS), default=float("-inf"))
    next_limit = min((q for q in others if q > t + EPS), default=float("inf"))
    moves = [m for m in chart["knob_moves"] if m["knob"] == knob]
    before = [m for m in moves if m["start"]["quarter_beat"] < t - EPS
              and m["end"]["quarter_beat"] <= t + EPS and m["end"]["quarter_beat"] > prev_limit + EPS
              and connected_between(chart, knob, m["end"]["quarter_beat"], t)]
    after = [m for m in moves if m["end"]["quarter_beat"] > t + EPS
             and m["start"]["quarter_beat"] >= t - EPS and m["start"]["quarter_beat"] < next_limit - EPS
             and connected_between(chart, knob, t, m["start"]["quarter_beat"])]
    prev = max(before, key=lambda m: m["end"]["quarter_beat"], default=None)
    following = min(after, key=lambda m: m["start"]["quarter_beat"], default=None)
    pd, nd, sd = prev["direction"] if prev else None, following["direction"] if following else None, slam["direction"]
    if sd not in ("left", "right"):
        disposition = "unresolved"
    elif pd is not None and pd == nd and sd != pd:
        disposition = "retain_counter_slam"
    elif sd in (pd, nd):
        disposition = "absorb_into_diagonal"
    else:
        disposition = "short_diagonal"
    return {"disposition": disposition, "before_direction": pd, "after_direction": nd,
            "before_move_id": prev["id"] if prev else None, "after_move_id": following["id"] if following else None}


def display_moves(chart, classified):
    """Bridge only the small post-ribbon raster gap when absorbing a matching slam."""
    moves = [{**m, "start": dict(m["start"]), "end": dict(m["end"])} for m in chart["knob_moves"]]
    by_id = {m["id"]: m for m in moves}
    adjustments = []
    for s in classified:
        if s["disposition"] != "absorb_into_diagonal":
            continue
        t = s["quarter_beat"]
        for side, field in (("before", "end"), ("after", "start")):
            m = by_id.get(s[f"{side}_move_id"])
            if m and m["direction"] == s["direction"]:
                old = m[field]["quarter_beat"]
                # A ribbon is 6px high; allow 2px of boundary uncertainty.
                if EPS < abs(old - t) <= 8 / 48 + EPS:
                    m[field]["quarter_beat"] = t
                    adjustments.append({"move_id": m["id"], "endpoint": field, "source_time": old,
                                        "display_time": t, "slam_id": s["id"], "basis": "absorbed_ribbon_gap"})
    return moves, adjustments


def main():
    source_file = ROOT / "full/chart-full.json"
    source_bytes = source_file.read_bytes()
    chart = json.loads(source_bytes)
    knowledge_bytes = KNOWLEDGE.read_bytes()
    knowledge = json.loads(knowledge_bytes)
    assert any(lesson["id"] == RULE_ID for lesson in knowledge["lessons"])
    classified = [{**s, **classify_slam(chart, s)} for s in chart["slams"]]
    rendering_moves, adjustments = display_moves(chart, classified)
    image = Image.open(ROOT / "source-composite.png")
    examples = []
    # Crops are visual evidence only; event times always come from the full time map.
    cases = [(93, 93, 3195, 588, 396, "왕복 + 역방향 직각 끼움", "사선 흐름을 합치고 역방향 끼움만 가로선으로 유지"),
             (2, 4, 195, 972, 396, "엇방향 단방향 돌림", "화면에서 교차해도 L·R 노브는 바뀌지 않음"),
             (55, 58, 1945, 972, 204, "독립 직각을 짧은 사선으로", "직각의 방향·시점은 짧은 사선에 보존")]
    measures = {m["measure"]: m for m in chart["measures"]}
    for first, last, xcol, bottom, top, label, subtitle in cases:
        low = measures[first]["quarter_beat_start"]
        high = measures[last]["quarter_beat_start"] + measures[last]["beats_per_measure"]
        local_slams = [s for s in classified if low <= s["quarter_beat"] < high]
        states = {k: direction_states(chart, low, high, k, rendering_moves,
                  [s["quarter_beat"] for s in local_slams if s["knob"] == k and s["disposition"] == "retain_counter_slam"])
                  for k in ("left", "right")}
        slams = [{"time": round(e["quarter_beat"] - low, 6), "knob": e["knob"],
                  "direction": e["direction"], "id": e["id"],
                  "source_extent": [e["from_position"], e["to_position"]],
                  **{key: e[key] for key in ("disposition", "before_direction", "after_direction", "before_move_id", "after_move_id")}}
                 for e in local_slams]
        moments = {0.0, high - low, *(e["time"] for e in slams)}
        for intervals in states.values():
            moments.update(t for s in intervals for t in (s["start"], s["end"]))
        buf = io.BytesIO()
        image.crop((xcol - 39, top, xcol + 87, bottom)).save(buf, format="PNG")
        examples.append({"first_measure": first, "last_measure": last, "duration_beats": high - low,
                         "label": label, "subtitle": subtitle, "states": states, "slams": slams,
                         "moments": sorted(moments), "source_image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
                         "measure_boundaries": [{"time": measures[m]["quarter_beat_start"] - low, "measure": m}
                                                for m in range(first, last + 1)]})
    result = {"status": "user_calibrated_simplification", "representation_version": 2,
              "source_review_status": chart["review_status"], "source_file": "full/chart-full.json",
              "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
              "knowledge_sha256": hashlib.sha256(knowledge_bytes).hexdigest(), "rule_id": RULE_ID,
              "purpose": "pattern grouping by direction and rhythm, not a claim of identical physical execution or difficulty",
              "preserved": ["logical L/R knob identity", "motion direction and duration", "source slam direction and exact event time",
                            "direction reversals", "connection versus inactivity", "simultaneity"],
              "retained_in_source": ["absolute position", "width", "curvature", "slope and speed variation", "BT/FX overlap", "raster uncertainty"],
              "display_adjustments": adjustments,
              "notes": ["Direction-compatible slams are absorbed; opposite slams between same-direction diagonals stay horizontal.",
                        "Standalone and terminal slams use short diagonal glyphs with no claimed musical duration.",
                        "The display uses full-chart neighbors, including motion outside the selected crop.",
                        "A connected interval does not assert that a hand must remain on that knob.",
                        "Absolute position 0..1 is a display coordinate, not a required physical rotation amount."],
              "examples": examples}
    if source_file.read_bytes() != source_bytes:
        raise RuntimeError("Source changed during simplification; rerun")
    if KNOWLEDGE.read_bytes() != knowledge_bytes:
        raise RuntimeError("Pattern knowledge changed during simplification; rerun")
    # Check the semantic compression against every source movement and slam.
    for e in examples:
        for segments in e["states"].values():
            assert segments[0]["start"] == 0 and abs(segments[-1]["end"] - e["duration_beats"]) < EPS
            assert all(abs(a["end"] - b["start"]) < EPS for a, b in zip(segments, segments[1:]))
        assert len({s["id"] for s in e["slams"]}) == len(e["slams"])
    (ROOT / "knob-simplification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    template = (ROOT / "knob-simplification-template.html").read_text(encoding="utf-8")
    target = VIZ / "bloomin-knob-simplification.html"
    target.write_text(template.replace("__KNOB_DATA__", json.dumps(result, ensure_ascii=False, separators=(",", ":"))), encoding="utf-8")
    assert target.stat().st_size < 1_000_000
    print(json.dumps({"visual": str(target), "examples": [{"measures": [e["first_measure"], e["last_measure"]],
                      "states": {k: len(v) for k, v in e["states"].items()},
                      "slam_display": {kind: sum(s["disposition"] == kind for s in e["slams"])
                                       for kind in ("retain_counter_slam", "absorb_into_diagonal", "short_diagonal")}}
                      for e in examples]}))


if __name__ == "__main__":
    main()
