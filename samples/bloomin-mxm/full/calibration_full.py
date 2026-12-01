"""Reproducible grid/label calibration for the complete supplied raster chart.

Pixel time is derived from the printed quarter grid, rather than assuming 4/4
or a constant image scale. y_start/y_end are boundary coordinates, not sprite
row indices. Increasing chart time decreases image y. Endpoints can occur in
two columns; column ownership selects the later column for onsets.
"""
from pathlib import Path
import json
import math
from PIL import Image

HERE = Path(__file__).parent
ROOT = HERE.parent
SOURCE = ROOT / "source"
CALIBRATION_PATH = HERE / "calibration-full.json"


def _glyphs(px, box, color):
    x0, y0, x1, y1 = box
    used = [any(px[x, y][:3] == color and px[x, y][3] > 128
                for y in range(y0, y1)) for x in range(x0, x1)]
    result = []
    start = None
    for i, on in enumerate(used + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            result.append(tuple(tuple(int(px[x, y][:3] == color and px[x, y][3] > 128)
                                      for x in range(x0+start, x0+i))
                                for y in range(y0, y1)))
            start = None
    return result


def _digit_templates(text_px):
    gray = (175, 175, 175)
    # Individual, visually checked printed measure numbers.
    examples = {1: (70, 972), 2: (195, 972), 3: (195, 780),
                4: (195, 588), 5: (195, 396), 6: (320, 780),
                7: (320, 588), 8: (320, 396), 9: (320, 204)}
    templates = {}
    for digit, (xcol, y) in examples.items():
        glyphs = _glyphs(text_px, (xcol-30, y-7, xcol-1, y), gray)
        assert len(glyphs) == 1, (digit, glyphs)
        templates[glyphs[0]] = str(digit)
    zero = _glyphs(text_px, (445-30, 780-7, 445-1, 780), gray)
    assert len(zero) == 2
    assert templates[zero[0]] == "1"
    templates[zero[1]] = "0"
    return templates


def _decode(px, box, color, templates):
    glyphs = _glyphs(px, box, color)
    def decode_run(run):
        if not run or not run[0]:
            return ""
        matches=[]
        for glyph,digit in templates.items():
            w=len(glyph[0])
            if len(run[0]) >= w and all(tuple(row[:w])==grow for row,grow in zip(run,glyph)):
                rest=tuple(tuple(row[w:]) for row in run)
                while rest[0] and not any(row[0] for row in rest):
                    rest=tuple(tuple(row[1:]) for row in rest)
                suffix=decode_run(rest)
                if "?" not in suffix:
                    matches.append(digit+suffix)
        return matches[0] if len(set(matches))==1 else "?"
    return "".join(decode_run(glyph) for glyph in glyphs)


def _time_at_total(cal, total):
    # Exact boundaries belong to the following measure.
    for measure in cal["measures"]:
        if measure["absolute_beat_start"]-1e-8 <= total < measure["absolute_beat_end"]-1e-8:
            return {"measure": measure["measure"],
                    "beat_offset": round(total-measure["absolute_beat_start"], 8),
                    "absolute_beat": round(total, 8)}
    final = cal["measures"][-1]
    if abs(total-final["absolute_beat_end"]) < 1e-6:
        return {"measure": final["measure"]+1, "beat_offset": 0.0,
                "absolute_beat": round(total, 8)}
    raise ValueError(f"Time outside calibrated chart: {total}")


def load_calibration(path=None):
    return json.loads(Path(path or CALIBRATION_PATH).read_text(encoding="utf-8"))


def global_beat(cal, point):
    """Canonical quarter-note time, with m1 beat0 == 0; accepts a point dict."""
    measure = point["measure"]
    offset = point.get("beat_offset", 0.0)
    m = next((m for m in cal["measures"] if m["measure"] == measure), None)
    if m is None:
        raise ValueError(f"Unknown measure {measure}")
    if offset < -1e-8 or offset > m["beats_per_measure"]+1e-8:
        raise ValueError(f"Offset outside m{measure}: {offset}")
    return m["absolute_beat_start"]+offset


def point_from_global_beat(cal, beat):
    return _time_at_total(cal, float(beat))


def bpm_at(cal, point):
    at = global_beat(cal, point)
    known=[e for e in cal["tempo_events"] if e["absolute_beat"] <= at+1e-8]
    if not known:
        raise ValueError("No initial BPM")
    return known[-1]["bpm"]


def seconds_from_chart_start(cal, point):
    """Integrate printed BPM changes; audio offset and stops are unconfirmed."""
    end = global_beat(cal, point)
    seconds=0.0
    events=cal["tempo_events"]
    for i,event in enumerate(events):
        start=event["absolute_beat"]
        if start >= end:
            break
        stop=min(end, events[i+1]["absolute_beat"] if i+1<len(events) else end)
        seconds+=(stop-start)*60/event["bpm"]
    return seconds


def pixel_to_time(cal, column_id, y):
    column = cal["columns"][int(column_id)]
    segments = [s for s in cal["measure_segments"] if s["column_id"] == int(column_id)]
    for seg in segments:
        if seg["y_end"]-1e-7 <= y <= seg["y_start"]+1e-7:
            total = seg["absolute_beat_start"] + (seg["y_start"]-y)/seg["pixels_per_beat"]
            return _time_at_total(cal, total)
    # Renderer extends 12px before a printed bottom boundary for heads/tails.
    if 0 <= y-column["y_bottom"] <= 6 and segments:
        seg = segments[0]
        return _time_at_total(cal, seg["absolute_beat_start"]-(y-column["y_bottom"])/seg["pixels_per_beat"])
    raise ValueError(f"Pixel outside calibrated map: column {column_id}, y {y}")


def time_to_pixel(cal, measure, beat_offset=0.0, column_id=None):
    m = next((m for m in cal["measures"] if m["measure"] == measure), None)
    if m is None:
        raise ValueError(f"Unknown measure {measure}")
    total = m["absolute_beat_start"]+beat_offset
    candidates = [s for s in cal["measure_segments"]
                  if s["absolute_beat_start"]-1e-8 <= total <= s["absolute_beat_end"]+1e-8
                  and (column_id is None or s["column_id"] == column_id)]
    if not candidates:
        raise ValueError(f"No rendered pixel for m{measure}+{beat_offset}")
    # Prefer the column owning an onset at its lower boundary.
    seg = max(candidates, key=lambda s: (s["column_id"], s["absolute_beat_start"]))
    return {"column_id": seg["column_id"], "xcol": seg["xcol"],
            "y": round(seg["y_start"]-(total-seg["absolute_beat_start"])*seg["pixels_per_beat"], 8)}


def build():
    lane = Image.open(SOURCE / "lane.png").convert("RGBA")
    text = Image.open(SOURCE / "text_normal.png").convert("RGBA")
    lp, tp = lane.load(), text.load()
    templates = _digit_templates(tp)
    cols = []
    anchors_all = {}
    for ci in range(36):
        xcol = 70 + ci*125
        rows = [y for y in range(978) if lp[xcol+20, y] == (125,125,125,255)]
        anchors = []
        for y in sorted(rows, reverse=True):
            label = _decode(tp, (xcol-30,y-7,xcol-1,y), (175,175,175), templates)
            assert label and "?" not in label, (ci, y, label)
            measure = int(label)
            anchors.append({"measure": measure, "y": y,
                            "source_label_bbox": [xcol-30,y-7,xcol-1,y]})
            anchors_all.setdefault(measure, []).append((ci,y))
        assert all(b["measure"]==a["measure"]+1 for a,b in zip(anchors,anchors[1:])), anchors
        grid = [y for y in range(978)
                if lp[xcol+20,y] in ((125,125,125,255),(34,34,34,255))]
        top = next(y for y in range(978) if lp[xcol+20,y][3] > 128)
        cols.append({"id":ci,"column_id":ci,"column_index":ci,
                     "xcol":xcol,"lane_x":xcol,"lane_right":xcol+55,
                     "start_measure":anchors[0]["measure"],
                     "printed_last_measure":anchors[-1]["measure"],
                     "anchors":anchors,"grid_rows":sorted(grid,reverse=True),
                     "lane_image_top":top,"y_bottom":972})
    measure_records = {}
    provisional = []
    for col in cols:
        for a,b in zip(col["anchors"],col["anchors"][1:]):
            nodes = sorted([y for y in col["grid_rows"] if b["y"] <= y <= a["y"]],reverse=True)
            count = len(nodes)-1
            intervals = [u-v for u,v in zip(nodes,nodes[1:])]
            assert len(set(intervals))==1, (col["id"], a, intervals)
            record = {"measure":a["measure"], "beats_per_measure":count,
                      "pixels_per_beat":intervals[0], "grid_rows":nodes,
                      "source_column_id":col["id"],
                      "source_evidence":"printed measure labels plus each horizontal quarter-beat grid line"}
            if a["measure"] in measure_records:
                assert measure_records[a["measure"]]["beats_per_measure"]==count
            measure_records[a["measure"]] = record
            provisional.append({"measure":a["measure"],"beat_start":0.0,"beat_end":float(count),
                                "column_id":col["id"],"xcol":col["xcol"],
                                "y_start":a["y"],"y_end":b["y"],"pixels_per_beat":intervals[0]})
    # Last printed bar is only partially drawn. Preserve its observed quarter.
    last = cols[-1]
    assert last["anchors"][-1] == {"measure":135,"y":396,"source_label_bbox":[4415,389,4444,396]}
    measure_records[135] = {"measure":135,"beats_per_measure":4,
                           "pixels_per_beat":48,"grid_rows":[396,348],
                           "source_column_id":35,
                           "source_evidence":"one quarter beat rendered above m135; full meter unknown; 4/4 assumed for empty tail only",
                           "uncertainty":"partially_rendered_empty_tail_meter_unconfirmed"}
    provisional.append({"measure":135,"beat_start":0.0,"beat_end":1.25,
                        "column_id":35,"xcol":4445,"y_start":396,"y_end":336,"pixels_per_beat":48,
                        "partial_empty_tail":True})
    beat=0.0
    measures=[]
    for number in range(1,136):
        m=measure_records[number]
        m["absolute_beat_start"]=beat
        m["global_beat_start"]=beat
        beat+=m["beats_per_measure"]
        m["absolute_beat_end"]=beat
        m["global_beat_end"]=beat
        m["meter_status"]="image_inferred_pending_human_review"
        measures.append(m)
    for s in provisional:
        m=measures[s["measure"]-1]
        s["absolute_beat_start"]=m["absolute_beat_start"]+s["beat_start"]
        s["absolute_beat_end"]=m["absolute_beat_start"]+s["beat_end"]
    cal={"schema_version":"1.0","chart":"Bl∞min' MXM20",
         "source_image_size":[4570,978],"columns":cols,"measures":measures,
         "measure_segments":provisional,"tempo_events":[],
         "review_status":"pending_user", "quarter_grid_interpretation":"Each 34-gray beat line counts one quarter note; unusual meter is retained.",
         "chart_end":{"measure":135,"beat_offset":1.25,"meaning":"rendered lane end; song/audio/chart timing end not proven"},
         "uncertainties":["Last empty measure 135 is partially rendered; its full time signature is unconfirmed.",
                          "Image pixels per beat are measured from grid; they are not inferred from BPM.",
                          "Meters count printed quarter grid lines and are image-inferred, not official chart-file metadata.",
                          "Audio offset and stops are not encoded in this raster transcription."]}
    for i,col in enumerate(cols):
        start=col["start_measure"]
        end=cols[i+1]["start_measure"] if i+1<len(cols) else 135
        col["end_measure_exclusive"]=end
        col["owned_start"]={"measure":start,"beat_offset":0.0}
        col["owned_end"]={"measure":end,"beat_offset":1.25 if i==35 else 0.0}
        col["y_top"]=time_to_pixel(cal,end,1.25 if i==35 else 0.0,column_id=i)["y"]
    # Color-coded tempo labels are isolated from gray measure numbers.
    tempo_colors=[(102,255,0),(125,195,255),(245,169,184)]
    for col in cols:
        for color in tempo_colors:
            ys=[y for y in range(978) if any(tp[x,y][:3]==color and tp[x,y][3]>128
                                            for x in range(col["xcol"]+55,min(col["xcol"]+100,4570)))]
            if not ys:
                continue
            runs=[]
            for y in ys:
                if runs and y==runs[-1][-1]+1:
                    runs[-1].append(y)
                else:runs.append([y])
            for run in runs:
                y=run[-1]+1
                value=_decode(tp,(col["xcol"]+55,y-7,col["xcol"]+100,y),color,templates)
                assert value and "?" not in value, (col["id"],y,value)
                at=pixel_to_time(cal,col["id"],y)
                cal["tempo_events"].append({**at,"bpm":int(value),
                    "source_column_id":col["id"],"source_y":y,
                    "source_label_bbox":[col["xcol"]+55,y-7,col["xcol"]+100,y],
                    "evidence":"exact glyph match of printed color-coded BPM label"})
    cal["tempo_events"].sort(key=lambda e:e["absolute_beat"])
    # Repeated BPM labels at a column seam are one event.
    unique={ (e["absolute_beat"],e["bpm"]):e for e in cal["tempo_events"] }
    cal["tempo_events"]=list(unique.values())
    cal["chart_end"]["absolute_beat"]=global_beat(cal,cal["chart_end"])
    cal["chart_end"]["seconds_from_chart_start"]=seconds_from_chart_start(cal,cal["chart_end"])
    # There are no note/knob pixels in the final (m132+) chart column.
    raw_end_evidence=[]
    for name in ("buttons_normal","holds_normal","laser_left_normal","laser_left_icon_normal",
                 "laser_right_normal","laser_right_icon_normal"):
        alpha=Image.open(SOURCE/(name+".png")).convert("RGBA").getchannel("A")
        candidates=[]
        for ci in range(36):
            xcol=70+ci*125
            # Normal note lane fits here; extended knobs remain inside ±40px margin.
            box=(xcol-40,0,xcol+95,978)
            bbox=alpha.crop(box).getbbox()
            if bbox:
                candidates.append((ci,bbox))
        ci,bbox=candidates[-1] if candidates else (None,None)
        raw_end_evidence.append({"layer":name+".png","last_nonempty_column_id":ci,
                                 "earliest_y_in_last_column":bbox[1] if bbox else None,
                                 "final_column_35_is_empty":alpha.crop((4405,0,4540,978)).getbbox() is None})
    cal["last_observed_action"]={"measure":131,"beat_offset":3.5,
        "absolute_beat":global_beat(cal,{"measure":131,"beat_offset":3.5}),
        "source_column_id":34,"source_boundary_y":180,
        "interpretation":"last BT-D chip bottom+1=180; pink knob ends at the same node, with a 3px graphic cap above it",
        "quality":"image_inferred_pending_human_review",
        "knob_endpoint_uncertainty_px":3,"knob_endpoint_uncertainty_beats":0.0625,
        "raw_layer_end_evidence":raw_end_evidence}
    # Verify canonical time versus every segment endpoint and every printed beat line.
    roundtrips=0
    error=0.0
    for s in cal["measure_segments"]:
        steps=int((s["beat_end"]-s["beat_start"])*4)
        for step in range(steps+1):
            b=s["beat_start"]+step/4
            y=s["y_start"]-(b-s["beat_start"])*s["pixels_per_beat"]
            point=pixel_to_time(cal,s["column_id"],y)
            observed=global_beat(cal,point)
            expected=s["absolute_beat_start"]+step/4
            error=max(error,abs(observed-expected))
            roundtrips+=1
    assert error < 1e-7, error
    cal["validation"]={"printed_measure_labels_exactly_decoded":sum(len(c["anchors"]) for c in cols),
        "consecutive_measure_numbers_verified":True,"tempo_labels_exactly_decoded":len(cal["tempo_events"]),
        "beat_point_roundtrips":roundtrips,"maximum_absolute_beat_roundtrip_error":error,
        "every_complete_measure_has_regular_quarter_spacing":True,
        "all_note_and_knob_layers_empty_in_column_35":all(e["final_column_35_is_empty"] for e in raw_end_evidence)}
    HERE.mkdir(parents=True,exist_ok=True)
    CALIBRATION_PATH.write_text(json.dumps(cal,ensure_ascii=False,indent=2),encoding="utf-8")
    return cal


if __name__=="__main__":
    cal=build()
    print("columns",len(cal["columns"]),"measures",len(cal["measures"]))
    print("non4",[(m["measure"],m["beats_per_measure"],m["pixels_per_beat"]) for m in cal["measures"] if m["beats_per_measure"]!=4])
    print("tempo",cal["tempo_events"])
