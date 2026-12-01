"""Describe observable patterns and audit the raster transcription, without editing it.

Run: python samples/bloomin-mxm/analyze_patterns.py
The color scans are an independent raster reference, not a human-approved chart.
Times use quarter-note beats; no BPM or fingering is inferred.
"""
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
import base64
import hashlib
import io
import json
from PIL import Image

ROOT = Path(__file__).parent
KNOWLEDGE = ROOT.parents[1] / "pattern-knowledge.json"
VIZ = Path(r"C:\Users\Manig\.codex\visualizations\2026\10\23\01a1697d-f509-7cd3-b1d9-cabfd81b02fa")
# Explicit column ownership, independent of the component extractor.
COLUMNS = [(35, 39, 1320), (39, 43, 1445), (55, 59, 1945),
           (59, 62, 2070), (91, 95, 3195), (95, 99, 3320),
           (99, 104, 3445), (116, 120, 3945), (120, 124, 4070)]
LANES = [("BT-A", 12), ("BT-B", 22), ("BT-C", 32), ("BT-D", 42),
         ("FX-L", 17), ("FX-R", 37)]


def absolute(p):
    return round(p["measure"] * 4 + p["beat_offset"], 6)


def stamp(t):
    return {"measure": int(t // 4), "beat_offset": round(t % 4, 6)}


def key(c):
    return (c["measure"], round(c["beat_offset"], 6), c["lane"])


def runs(rows):
    out = []
    for y in rows:
        if not out or y > out[-1][-1] + 1:
            out.append([y])
        else:
            out[-1].append(y)
    return out


def matches(rgba, lane):
    red, green, blue, alpha = rgba
    orange = red > 200 and blue < 40
    return alpha > 128 and (orange if lane.startswith("FX") else blue > 80 and not orange)


def scan_chips(image, first, last):
    px = image.load()
    found = {}
    for anchor, end, xcol in COLUMNS:
        if last < anchor or first >= end:
            continue
        for lane, offset in LANES:
            rows = [y for y in range(978) if matches(px[xcol + offset, y], lane)]
            for run in runs(rows):
                event_y = run[-1] + 1
                t = anchor * 4 + (972 - event_y) / 48
                p = stamp(t)
                if not (anchor <= p["measure"] < end and first <= p["measure"] <= last):
                    continue
                c = {**p, "lane": lane, "source_event_y": event_y,
                     "source_column_left_x": xcol, "source_scan_x": xcol + offset,
                     "scan_run_height_px": len(run), "basis": "lane_center_color_scan"}
                found[key(c)] = c
    return sorted(found.values(), key=key)


def scan_holds(image, first, last):
    """Separate visible BT/FX colors, clip column margins, then join continuations."""
    px = image.load()
    pieces = []
    for anchor, end, xcol in COLUMNS:
        if last < anchor or first >= end:
            continue
        bottom = 972 - (max(first, anchor) - anchor) * 192
        top = max(12, 972 - (min(last + 1, end) - anchor) * 192)
        for lane, offset in LANES:
            rows = [y for y in range(top, bottom) if matches(px[xcol + offset, y], lane)]
            for run in runs(rows):
                if len(run) < 12:
                    continue
                start = anchor * 4 + (972 - run[-1] - 1) / 48
                finish = anchor * 4 + (972 - run[0]) / 48
                pieces.append({"lane": lane, "start": stamp(start), "end": stamp(finish),
                               "source_scan": [xcol + offset, run[0], run[-1] + 1]})
    merged = []
    for h in sorted(pieces, key=lambda h: (h["lane"], absolute(h["start"]))):
        if merged and merged[-1]["lane"] == h["lane"] and abs(absolute(merged[-1]["end"]) - absolute(h["start"])) < 1e-5:
            merged[-1]["end"] = h["end"]
            merged[-1]["source_pieces"].append(h["source_scan"])
        else:
            merged.append({"lane": h["lane"], "start": h["start"], "end": h["end"],
                           "source_pieces": [h["source_scan"]]})
    return sorted(merged, key=lambda h: (absolute(h["start"]), h["lane"]))


def fraction(n):
    return str(Fraction(n).limit_denominator(48))


def paths_in_measure(paths, measure):
    low, high = measure * 4, (measure + 1) * 4
    result = []
    for path in paths:
        points = []
        for a, b in zip(path["points"], path["points"][1:]):
            ta, tb = absolute(a), absolute(b)
            if tb <= low or ta >= high or tb <= ta:
                continue
            for t in (max(ta, low), min(tb, high)):
                position = a["position"] + (b["position"] - a["position"]) * (t - ta) / (tb - ta)
                if not points or t > absolute(points[-1]) + 1e-7:
                    points.append({**stamp(t), "position": round(position, 6)})
        if len(points) > 1:
            result.append({**path, "points": points})
    return result


def features(chips):
    grouped = defaultdict(list)
    for c in chips:
        grouped[absolute(c)].append(c["lane"])
    times = sorted(grouped)
    gaps = Counter(fraction(b - a) for a, b in zip(times, times[1:]))
    trills, stairs = [], []
    # Chords and FX interrupt BT-only motifs. Never remove them before detection.
    singles = [(t, lanes[0] if len(lanes) == 1 and lanes[0].startswith("BT") else None)
               for t, lanes in sorted(grouped.items())]
    i = 0
    while i + 2 < len(singles):
        t0, l0 = singles[i]; t1, l1 = singles[i + 1]
        if l0 is None or l1 is None or l0 == l1:
            i += 1; continue
        dt = t1 - t0
        j = i + 2
        while j < len(singles) and singles[j][1] == (l0 if (j - i) % 2 == 0 else l1) and abs(singles[j][0] - singles[j - 1][0] - dt) < 1e-5:
            j += 1
        if j - i >= 6:
            trills.append({"lanes": [l0, l1], "count": j - i, "interval_beats": fraction(dt),
                           "start": stamp(t0), "end": stamp(singles[j - 1][0])})
            i = j - 1
        else:
            i += 1
    for i in range(len(singles) - 3):
        seq = singles[i:i + 4]
        if any(lane is None for _, lane in seq):
            continue
        indices = ["ABCD".index(lane[-1]) for _, lane in seq]
        steps = [b - a for a, b in zip(indices, indices[1:])]
        dt = seq[1][0] - seq[0][0]
        if steps in ([1, 1, 1], [-1, -1, -1]) and all(abs(seq[j][0] - seq[j - 1][0] - dt) < 1e-5 for j in (2, 3)):
            stairs.append({"lanes": [lane for _, lane in seq], "start": stamp(seq[0][0]),
                           "end": stamp(seq[-1][0]), "interval_beats": fraction(dt)})
    return {"chips": len(chips), "onsets": len(times), "lane_counts": dict(Counter(c["lane"] for c in chips)),
            "chord_onsets": sum(len(x) > 1 for x in grouped.values()),
            "max_chord_size": max(map(len, grouped.values()), default=0),
            "onset_interval_histogram_beats": dict(gaps), "trills": trills, "four_key_stairs": stairs}


def calibrated_classifications(chips, lessons, song, difficulty):
    """Apply explicit examples and exact button-sequence matches, not a difficulty score."""
    by_measure = defaultdict(list)
    for c in sorted(chips, key=key):
        by_measure[c["measure"]].append((c["beat_offset"], c["lane"]))
    result = {}
    for lesson in lessons:
        for example in lesson["examples"]:
            if (example["sample_dir"] != ROOT.name or example["song"] != song
                    or example["difficulty"] != difficulty):
                continue
            ref = example["measure"]
            signature = by_measure.get(ref)
            if not signature:
                continue
            for measure, sequence in by_measure.items():
                if measure != ref and not example.get("propagate_to_identical_button_sequences", False):
                    continue
                if sequence != signature:
                    continue
                result[measure] = {**lesson["classification"], "rule_id": lesson["id"],
                                   "basis": "explicit_user_feedback" if measure == ref else "identical_button_sequence_to_user_example",
                                   "reference_measure": ref, "knowledge_source": KNOWLEDGE.name,
                                   "difficulty_observation": lesson["observation"]}
    return result


def main():
    source_file = ROOT / "ranges-reviewed.json"
    if not source_file.exists():
        source_file = ROOT / "ranges-extracted.json"
    source_bytes = source_file.read_bytes()
    data = json.loads(source_bytes)
    knowledge_bytes = KNOWLEDGE.read_bytes()
    knowledge = json.loads(knowledge_bytes)
    lessons = knowledge["lessons"]
    buttons = Image.open(ROOT / "source/buttons_normal.png").convert("RGBA")
    holds = Image.open(ROOT / "source/holds_normal.png").convert("RGBA")
    output = {"schema_version": "0.2", "source_file": source_file.name,
              "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
              "knowledge_file": KNOWLEDGE.name, "knowledge_sha256": hashlib.sha256(knowledge_bytes).hexdigest(),
              "terminology": knowledge.get("terminology", {}),
              "review_status": "raster_audited_pending_human_review",
              "basis": "observable_raster_features_with_user_calibrated_pattern_labels", "ranges": [],
              "interpretation_notes": [
                  "Path counts are raster fragments, not the number of physical knob movements.",
                  "Refined knob_moves separate monotone movement from stationary connections; inspect polylines for geometry.",
                  "Slam counts are horizontal-ribbon candidates; inferred endpoints and decorative tails need review.",
                  "off_grid means off the sixteenth grid; valid 1/3 and 1/6 beat rhythms also receive that label.",
                  "Color scans recover visible overlapping glyphs but cannot prove chart content hidden by opaque pixels.",
                  "The analysis leaves the original extraction scripts and JSON unchanged.",
                  "Primary gameplay labels may come from explicit user experience; secondary shape features remain separately measurable."
              ],
              "definitions": {"beat": "quarter note, using existing 4-beat measure calibration",
                              "trill": "at least 6 equally spaced single BT onsets alternating exactly 2 lanes",
                              "four_key_stairs": "4 equally spaced single BT onsets A-B-C-D or D-C-B-A",
                              "counts": "chip inputs; simultaneous inputs counted separately; holds and laser ticks excluded"}}
    example_measures = [35, 37, 39, 55, 57, 58, 59, 91, 93, 96, 98, 117, 118, 119, 120]
    examples = []
    composite = Image.open(ROOT / "source-composite.png")
    for r in data["ranges"]:
        first, last = r["start_measure"], r["end_measure"]
        scanned = scan_chips(buttons, first, last)
        classifications = calibrated_classifications(scanned, lessons, data["song"], data["difficulty"])
        actual = {key(c) for c in r["chips"]}
        reference = {key(c) for c in scanned}
        reference_holds = scan_holds(holds, first, last)
        hold_key = lambda h: (h["lane"], absolute(h["start"]), absolute(h["end"]))
        actual_hold_keys = {hold_key(h) for h in r["holds"]}
        reference_hold_keys = {hold_key(h) for h in reference_holds}
        signatures = defaultdict(list)
        for m in range(first, last + 1):
            signature = tuple((c["beat_offset"], c["lane"]) for c in scanned if c["measure"] == m)
            if signature:
                signatures[signature].append(m)
        summary = {"start_measure": first, "end_measure": last,
                   "primary_pattern_classes": sorted({c["primary"] for c in classifications.values()}),
                   "exported": {**features(r["chips"]), "holds": len(r["holds"]),
                                "path_connections": len(r["knob_paths"]), "knob_moves": len(r.get("knob_moves", [])),
                                "slam_candidates": len(r["slams"])},
                   "raster_reference": features(scanned),
                   "missing_chips": [c for c in scanned if key(c) not in actual],
                   "extra_chips": sorted(actual - reference),
                   "duplicate_chips": len(r["chips"]) - len(actual),
                   "reference_hold_intervals": reference_holds,
                   "hold_interval_disagreements": {
                       "exported_only": [h for h in r["holds"] if hold_key(h) not in reference_hold_keys],
                       "reference_only": [h for h in reference_holds if hold_key(h) not in actual_hold_keys]},
                   "identical_button_measures": [ms for ms in signatures.values() if len(ms) > 1],
                   "slam_direction_evidence": dict(Counter(s["quality"].get("direction_evidence", s["quality"].get("endpoint_basis", "unknown")) for s in r["slams"])),
                   "off_sixteenth_chip_count": sum(c.get("quality", {}).get("grid") == "off_grid" for c in r["chips"]),
                   "per_measure": []}
        for m in range(first, last + 1):
            cs = [c for c in scanned if c["measure"] == m]
            paths = paths_in_measure(r["knob_paths"], m)
            ps = [v["position"] for p in paths for v in p["points"]]
            summary["per_measure"].append({"measure": m, **features(cs),
                                          "classification": classifications.get(m),
                                          "knob_position_extent": [min(ps), max(ps)] if ps else None})
            if m not in example_measures:
                continue
            anchor, _, xcol = next(c for c in COLUMNS if c[0] <= m < c[1])
            bottom = 972 - (m - anchor) * 192
            buf = io.BytesIO()
            composite.crop((xcol - 39, bottom - 192, xcol + 87, bottom)).save(buf, format="PNG")
            compact_paths = []
            for p in paths:
                # Display-only sampling: analysis always uses the full source polyline.
                points = p["points"]
                kept = points[::3]
                if kept[-1] != points[-1]:
                    kept.append(points[-1])
                compact_paths.append({"knob": p["knob"], "points": kept})
            examples.append({"measure": m, "features": features(cs), "classification": classifications.get(m), "chips": cs,
                             "exported_chips": [c for c in r["chips"] if c["measure"] == m],
                             "holds": [h for h in reference_holds if absolute(h["start"]) < (m + 1) * 4 and absolute(h["end"]) > m * 4],
                             "paths": compact_paths, "slams": [s for s in r["slams"] if s["measure"] == m],
                             "source_image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()})
        output["ranges"].append(summary)
    # Keep source data intact and make this analysis reproducible against its exact snapshot.
    if source_file.read_bytes() != source_bytes:
        raise RuntimeError("Source changed during analysis; rerun against the latest snapshot")
    if KNOWLEDGE.read_bytes() != knowledge_bytes:
        raise RuntimeError("Pattern knowledge changed during analysis; rerun against the latest snapshot")
    (ROOT / "pattern-features.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    template = (ROOT / "pattern-analysis-template.html").read_text(encoding="utf-8")
    payload = {"ranges": output["ranges"], "examples": examples}
    target = VIZ / "bloomin-pattern-analysis.html"
    target.write_text(template.replace("__PATTERN_DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":"))), encoding="utf-8")
    assert target.stat().st_size < 1_000_000
    print(json.dumps({"analysis": str(ROOT / "pattern-features.json"), "visual": str(target),
                      "ranges": [{"range": [r["start_measure"], r["end_measure"]],
                                  "chips_exported": r["exported"]["chips"], "chips_scanned": r["raster_reference"]["chips"],
                                  "missing": len(r["missing_chips"]), "reference_holds": len(r["reference_hold_intervals"])}
                                 for r in output["ranges"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
