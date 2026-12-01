"""User-calibrated display-only rule; adapted from bloomin-mxm/simplify_knob_patterns.py. Raw chart geometry is preserved."""
EPS=1e-6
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
