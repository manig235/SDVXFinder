"""Extract selected measure ranges from the supplied transparent chart layers.

This is a calibrated raster transcription helper, not a full chart parser.  It
keeps the raster traces and flags uncertain geometry so a reviewer can correct
the event JSON without losing the source evidence.
"""
from pathlib import Path
import json
import math
from PIL import Image

ROOT = Path(__file__).parent
SOURCE = ROOT / "source"
Y_ORIGIN = 972
PX_PER_BEAT = 48
PX_PER_MEASURE = 4 * PX_PER_BEAT
IMAGE_WIDTH = 4570
LANE_LEFT_OFFSET = 4
LANE_RIGHT_OFFSET = 50
RANGES = [(35, 40), (55, 60), (91, 100), (116, 120)]
# Left edges of the 55px chart columns.  The displayed centers are +27px.
COLUMNS = {35: 1320, 39: 1445, 55: 1945, 59: 2070,
           91: 3195, 95: 3320, 99: 3445, 116: 3945, 120: 4070}
BUTTON_LANES = {8: "BT-A", 18: "BT-B", 28: "BT-C", 38: "BT-D"}
FX_LANES = {8: "FX-L", 28: "FX-R"}


def rgba(name):
    return Image.open(SOURCE / name).convert("RGBA")


def components(im, box, threshold=128):
    """4-connected alpha components; bbox is [x0,y0,x1-exclusive,y1-exclusive]."""
    x0, y0, x1, y1 = box
    px = im.load()
    points = {(x, y) for y in range(y0, y1) for x in range(x0, x1)
              if px[x, y][3] > threshold}
    out = []
    while points:
        seed = points.pop()
        stack = [seed]
        comp = [seed]
        while stack:
            x, y = stack.pop()
            for q in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                if q in points:
                    points.remove(q)
                    stack.append(q)
                    comp.append(q)
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        out.append({"bbox": [min(xs), min(ys), max(xs)+1, max(ys)+1],
                    "pixels": len(comp)})
    return out


def time_at(event_y, anchor_measure):
    beats = (Y_ORIGIN - event_y) / PX_PER_BEAT
    measure = anchor_measure + math.floor((beats + 1e-8) / 4)
    offset = beats - 4 * math.floor((beats + 1e-8) / 4)
    if abs(offset) < 1e-8:
        offset = 0.0
    return {"measure": int(measure), "beat_offset": round(offset, 6)}


def owns_measure(anchor, measure, anchors):
    later = [a for a in anchors if a > anchor]
    return measure >= anchor and (not later or measure < min(later))


def assigned_anchor(measure, anchors):
    return max(a for a in anchors if a <= measure)


def extract_chips(buttons, holds_px, anchor, xcol, allowed, chip_idx):
    """Detect BT/FX marks by their raster color within calibrated lane bands.

    Connected components merge when a BT glyph is drawn over an FX glyph, so
    scan each lane's distinctive pixels row-by-row instead of relying on bbox
    width. Contiguous 3px marks are split on the renderer's 3px grid.
    """
    px = buttons.load()
    lanes = [
        ("BT-A", 8, 17, "bt"), ("BT-B", 18, 27, "bt"),
        ("BT-C", 28, 37, "bt"), ("BT-D", 38, 47, "bt"),
        ("FX-L", 8, 27, "fx"), ("FX-R", 28, 47, "fx"),
    ]
    out = []
    for lane, lo, hi, kind in lanes:
        active = []
        for y in range(12, 978):
            count = 0
            for x in range(xcol+lo, xcol+hi):
                r, g, b, a = px[x, y]
                if a <= 128:
                    continue
                if kind == "bt" and r > 170 and g > 190 and b > 190:
                    count += 1
                elif kind == "fx" and r > 230 and b < 55:
                    count += 1
            active.append(count >= (6 if kind == "bt" else 10))

        runs = []
        start = None
        for i, on in enumerate(active + [False]):
            if on and start is None:
                start = i
            elif not on and start is not None:
                runs.append((start+12, i-1+12))
                start = None

        for top_y, bottom_y in runs:
            height = bottom_y - top_y + 1
            # Adjacent sixteenth-grid button sprites touch in this raster; the
            # three-pixel renderer height makes the distinct event count clear.
            count = max(1, round(height / 3)) if height >= 5 else 1
            if count > 1 and abs(height - count*3) <= 1:
                chunks = [(top_y+i*3, min(bottom_y, top_y+(i+1)*3-1))
                          for i in range(count)]
            else:
                chunks = [(top_y, bottom_y)]
            for ctop, cbottom in chunks:
                event_y = cbottom + 1
                t = time_at(event_y, anchor)
                if t["measure"] not in allowed:
                    continue
                # A sustained body is represented by its hold record. Suppress
                # the matching colored head mark only if the same lane's body
                # continues for at least 12px from this endpoint.
                if kind == "bt":
                    body_rows = 0
                    for yy in range(event_y, min(978, event_y+16)):
                        n = sum(1 for xx in range(xcol+lo, xcol+hi)
                                if holds_px[xx, yy][3] > 128 and
                                holds_px[xx, yy][1] > 120 and
                                holds_px[xx, yy][2] > 140)
                        if n >= 5:
                            body_rows += 1
                    if body_rows >= 12:
                        continue
                else:
                    body_rows = 0
                    for yy in range(event_y, min(978, event_y+16)):
                        n = sum(1 for xx in range(xcol+lo, xcol+hi)
                                if holds_px[xx, yy][3] > 128 and
                                holds_px[xx, yy][0] > 230 and
                                holds_px[xx, yy][2] < 55)
                        if n >= 10:
                            body_rows += 1
                    if body_rows >= 12:
                        continue
                offgrid = abs(t["beat_offset"]*4 - round(t["beat_offset"]*4)) > 0.035
                out.append({"id": f"chip-{chip_idx:04d}", "kind": "chip", "lane": lane,
                            **t, "source_bbox": [xcol+lo, ctop, xcol+hi, cbottom+1],
                            "source_event_y": event_y,
                            "quality": {"grid": "off_grid" if offgrid else "sixteenth",
                                        "event_anchor_uncertainty_px": 1,
                                        "detection": "lane_color_row_scan"},
                            "review_status": "pending_user"})
                chip_idx += 1
    return out, chip_idx


def extract_holds(holds_im, buttons_im, anchor, xcol, allowed, hold_idx):
    """Find sustained BT and FX bodies from their lane-specific hold colors."""
    px = holds_im.load()
    out = []
    lane_bands = [(8,17,"BT-A","bt"),(18,27,"BT-B","bt"),
                  (28,37,"BT-C","bt"),(38,47,"BT-D","bt"),
                  (8,27,"FX-L","fx"),(28,47,"FX-R","fx")]
    for lo, hi, lane, kind in lane_bands:
        active = []
        for y in range(12, 978):
            count = 0
            for x in range(xcol+lo, xcol+hi):
                r, g, b, a = px[x, y]
                if a <= 128:
                    continue
                if kind == "bt" and g > 120 and b > 140:
                    count += 1
                elif kind == "fx" and r > 230 and b < 55:
                    count += 1
            active.append(count >= (5 if kind == "bt" else 10))
        runs = []
        start = None
        for i, on in enumerate(active + [False]):
            if on and start is None:
                start = i
            elif not on and start is not None:
                if i-start >= 12:
                    runs.append((start+12, i-1+12))
                start = None
        for top_y, bottom_y in runs:
            start_t = time_at(bottom_y+1, anchor)
            end_t = time_at(top_y, anchor)
            if start_t["measure"] not in allowed and end_t["measure"] not in allowed:
                continue
            if start_t["measure"] not in allowed or end_t["measure"] not in allowed:
                ambiguity = "hold crosses requested range boundary"
            else:
                ambiguity = None
            out.append({"id": f"hold-{hold_idx:04d}", "lane": lane,
                        "start": start_t, "end": end_t,
                        "source_bbox": [xcol+lo, top_y, xcol+hi, bottom_y+1],
                        "extraction": "holds_layer_lane_color_band",
                        "quality": {"classification": "lane_color_and_band",
                                     "issue": "hold crosses requested range boundary" if ambiguity else None,
                                     "boundary_uncertainty_px": 1},
                        "review_status": "pending_user"})
            hold_idx += 1
    return out, hold_idx


def row_runs(px, y, xlo, xhi, threshold=80):
    xs = [x for x in range(max(0, xlo), min(IMAGE_WIDTH, xhi))
          if px[x, y][3] > threshold]
    runs = []
    for x in xs:
        if not runs or x > runs[-1][-1] + 1:
            runs.append([x])
        else:
            runs[-1].append(x)
    return [(r[0], r[-1]+1) for r in runs]


def position_for_x(x, xcol):
    return (x - (xcol + LANE_LEFT_OFFSET)) / (LANE_RIGHT_OFFSET-LANE_LEFT_OFFSET)


def extract_knob_measure(im, icon_im, knob, anchor, xcol, measure):
    """Extract a narrow center trace and broad horizontal slam candidates."""
    px = im.load()
    y_bottom = Y_ORIGIN - (measure-anchor)*PX_PER_MEASURE
    y_top = y_bottom - PX_PER_MEASURE + 1
    rows = []
    narrow = []
    wide = []
    for y in range(y_top, y_bottom):
        runs = row_runs(px, y, xcol-24, xcol+82, 80)
        # Keep full row evidence, including broad slam geometry and lane overhangs.
        local = [[a, b] for a, b in runs if b > xcol-12 and a < xcol+70]
        if local:
            rows.append({"pixel_y": y, "runs_x": local})
        candidates = [(a, b) for a, b in runs if b-a >= 6 and b-a <= 14]
        # Renderer normally gives one ~9px trace. Ignore border guides only when
        # another candidate is closer to the preceding trace.
        if candidates:
            candidates.sort(key=lambda r: (abs((r[0]+r[1])/2 - (xcol+27)), r[1]-r[0]))
            a, b = candidates[0]
            narrow.append({"pixel_y": y, "x0": a, "x1": b,
                           "pixel_x": round((a+b-1)/2, 3),
                           "position": round(position_for_x((a+b-1)/2, xcol), 6)})
        for a, b in runs:
            if b-a >= 18 and b > xcol+8 and a < xcol+47:
                wide.append({"pixel_y": y, "x0": a, "x1": b})

    # Merge slam ribbons spanning adjacent rows. Their event time is the lower
    # edge + 1 (same convention as chip anchors).
    slam_rows = sorted(wide, key=lambda r:r["pixel_y"])
    slam_groups = []
    for row in slam_rows:
        if not slam_groups or row["pixel_y"] > slam_groups[-1][-1]["pixel_y"] + 2:
            slam_groups.append([row])
        else:
            slam_groups[-1].append(row)
    slams = []
    excluded_y = set()
    for group in slam_groups:
        ys = [r["pixel_y"] for r in group]
        x0 = min(r["x0"] for r in group)
        x1 = max(r["x1"] for r in group)
        # Discard isolated wide rail pieces that do not span the interior.
        if x1-x0 < 18:
            continue
        y0, y1 = min(ys), max(ys)
        excluded_y.update(range(y0-2, y1+3))
        before = [p for p in narrow if p["pixel_y"] > y1+1]
        after = [p for p in narrow if p["pixel_y"] < y0-1]
        p_from = before[0]["position"] if before else position_for_x(x1-4, xcol)
        p_to = after[-1]["position"] if after else position_for_x(x0+4, xcol)
        if before and after:
            p_from, p_to = before[0]["position"], after[-1]["position"]
        direction = "right" if p_to > p_from else "left" if p_to < p_from else "unknown"
        t = time_at(y1+1, anchor)
        if t["measure"] != measure:
            continue
        slams.append({"id": f"slam-{knob}-{len(slams)+1:03d}", "knob": knob,
                      **t, "from_position": round(p_from, 5),
                      "to_position": round(p_to, 5), "direction": direction,
                      "source_bbox": [x0, y0, x1, y1+1],
                      "extraction": "broad_horizontal_laser_ribbon_with_neighbor_trace",
                      "quality": {"endpoint_basis": "neighboring_trace" if before and after else "ribbon_extent_inferred",
                                  "time_uncertainty_px": 1},
                      "review_status": "pending_user"})

    usable = [p for p in narrow if p["pixel_y"] not in excluded_y]
    # Keep curved/reversing geometry as sampled points; split only across clear
    # breaks or large jumps so a slam is never drawn as an ordinary line.
    groups = []
    for p in usable:
        if not groups:
            groups.append([p]); continue
        prev = groups[-1][-1]
        if p["pixel_y"]-prev["pixel_y"] > 12 or abs(p["position"]-prev["position"]) > .34:
            groups.append([p])
        else:
            groups[-1].append(p)
    paths = []
    for g in groups:
        if len(g) < 2:
            continue
        points = []
        for p in sorted(g, key=lambda z:z["pixel_y"], reverse=True):
            t = time_at(p["pixel_y"]+1, anchor)
            if t["measure"] == measure:
                points.append({**t, "position": p["position"]})
        if len(points) < 2:
            continue
        a, b = points[0]["position"], points[-1]["position"]
        direction = "right" if b > a+.005 else "left" if b < a-.005 else "stationary"
        paths.append({"id": f"path-{knob}-{measure}-{len(paths)+1:02d}",
                      "knob": knob, "shape": "polyline", "direction": direction,
                      "points": points,
                      "source_pixel_bounds": {"x_min": min(p["x0"] for p in g),
                                              "y_min": min(p["pixel_y"] for p in g),
                                              "x_max_exclusive": max(p["x1"] for p in g),
                                              "y_max_exclusive": max(p["pixel_y"] for p in g)+1},
                      "quality": {"observed_rows": len(g),
                                  "position_uncertainty_px": 2,
                                  "shape_basis": "row_midpoint_polyline"},
                      "review_status": "pending_user"})
    trace = {"measure": measure, "knob": knob, "source_column_left_x": xcol,
             "position_reference_x": [xcol+LANE_LEFT_OFFSET, xcol+LANE_RIGHT_OFFSET],
             "rows": rows, "center_trace": narrow,
             "broad_ribbon_rows": wide}
    return paths, slams, trace


def main():
    buttons = rgba("buttons_normal.png")
    holds_im = rgba("holds_normal.png")
    holds_px = holds_im.load()
    laser = {k: rgba(f"laser_{k}_normal.png") for k in ("left", "right")}
    icons = {k: rgba(f"laser_{k}_icon_normal.png") for k in ("left", "right")}
    output_ranges = []
    all_traces = {"schema_version": "0.1", "rows_per_measure": PX_PER_MEASURE,
                  "time_direction": "bottom_to_top", "measures": []}
    chip_idx = hold_idx = 1
    anchors = sorted(COLUMNS)
    for range_start, range_end in RANGES:
        allowed = set(range(range_start, range_end+1))
        item = {"start_measure": range_start, "end_measure": range_end,
                "chips": [], "holds": [], "knob_paths": [], "slams": [], "issues": []}
        target_anchors = sorted({assigned_anchor(m, anchors) for m in allowed})
        for anchor in target_anchors:
            xcol = COLUMNS[anchor]
            ownership = {m for m in allowed if assigned_anchor(m, anchors) == anchor}
            chips, chip_idx = extract_chips(buttons, holds_px, anchor, xcol, ownership, chip_idx)
            item["chips"].extend(chips)
            holds, hold_idx = extract_holds(holds_im, buttons, anchor, xcol, ownership, hold_idx)
            item["holds"].extend(holds)
            for measure in sorted(ownership):
                for knob in ("left", "right"):
                    paths, slams, trace = extract_knob_measure(
                        laser[knob], icons[knob], knob, anchor, xcol, measure)
                    item["knob_paths"].extend(paths)
                    item["slams"].extend(slams)
                    all_traces["measures"].append(trace)
        item["chips"].sort(key=lambda e:(e["measure"],e["beat_offset"],e["lane"]))
        item["holds"].sort(key=lambda e:(e["start"]["measure"],e["start"]["beat_offset"],e["lane"]))
        item["slams"].sort(key=lambda e:(e["measure"],e["beat_offset"],e["knob"]))
        item["knob_paths"].sort(key=lambda e:(e["knob"],e["points"][0]["measure"],e["points"][0]["beat_offset"]))
        if any(s["quality"]["endpoint_basis"] != "neighboring_trace" for s in item["slams"]):
            item["issues"].append("Some slam endpoints are inferred from ribbon extent because one neighboring motion trace is absent.")
        if item["holds"]:
            item["issues"].append("Hold lane labels are inferred from the source x-band; review FX/BT assignments against the source crop.")
        if range_start <= 93 <= range_end:
            item["issues"].append("Measure 93 has knob ribbons extending beyond the calibrated lane edges; positions are intentionally not clamped.")
        output_ranges.append(item)

    result = {"schema_version": "0.3", "song": "Bl∞min'", "artist": "MisoilePunch♪ -Forever-",
              "difficulty": "MXM", "source_url": "https://sdvxindex.com/s/1889/5/",
              "source_layer_base": "https://sdvxindexasset.com/img/1889_bloomin_misoilepunch/1889_bloomin_misoilepunch_5m_xl_columns/",
              "review_status": "pending_user",
              "calibration": {"method": "manual_column_and_grid_calibration",
                              "measure_start_y": Y_ORIGIN,
                              "pixels_per_quarter": PX_PER_BEAT,
                              "pixels_per_measure": PX_PER_MEASURE,
                              "position_reference": "left_x=xcol+4,right_x=xcol+50; extrapolated outside 0..1",
                              "column_left_edges": {str(k):v for k,v in COLUMNS.items()},
                              "source_boundary_uncertainty_px": 1},
              "ranges": output_ranges,
              "notes": ["Time runs bottom to top.",
                        "Knob identity is taken from separate left/right raster layers.",
                        "Knob paths preserve sampled geometry as polylines; no pattern or fingering classification is applied.",
                        "Broad horizontal laser ribbons are slam candidates; inspect their source bounds and endpoint quality.",
                        "Decorative post-slam tails and chart-end continuations can be ambiguous in the raster layers." ]}
    (ROOT / "ranges-extracted.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "ranges-traces.json").write_text(json.dumps(all_traces, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({"ranges": [{"range": [r["start_measure"],r["end_measure"]],
                                  "chips": len(r["chips"]), "holds": len(r["holds"]),
                                  "knob_paths": len(r["knob_paths"]), "slams": len(r["slams"])}
                                 for r in output_ranges],
                      "trace_measures": len(all_traces["measures"]), "review": "pending_user"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
