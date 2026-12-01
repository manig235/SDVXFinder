"""Trace two diagonal knob paths in a manually calibrated chart image window.

Uses separate, unmodified source knob layers. Fits straight lines only, refuses
multi-run rows or nonlinear paths, and preserves a per-pixel trace for review.
The timing grid and plot bounds are manually calibrated, not OCR results.
"""
from pathlib import Path
from statistics import linear_regression
import base64
import json
import math
from PIL import Image

ROOT = Path(__file__).parent
VIZ = Path(r"C:\Users\Manig\.codex\visualizations\2026\10\23\01a1694a-00ec-7e13-abd0-9aa228e8f042")
CROP = (180, 396, 265, 978)
Y_START, PX_PER_BEAT, BEATS = 972, 48, 12
X_LEFT, X_RIGHT = 199, 245


def trace_layer(knob):
    im = Image.open(ROOT / "source" / f"laser_{knob}_normal.png").convert("RGBA")
    px = im.load()
    trace = []
    for y in range(971, 395, -1):
        xs = [x for x in range(185,260) if px[x,y][3] > 80]
        if not xs:
            continue
        if any(b-a != 1 for a,b in zip(xs,xs[1:])):
            raise ValueError(f"Multiple paths on {knob} at row {y}; needs manual review")
        trace.append({"pixel_y":y, "pixel_x":(min(xs)+max(xs))/2,
                      "pixel_width":len(xs)})
    if not trace:
        raise ValueError("No trace found")
    if any(a["pixel_y"]-b["pixel_y"] != 1 for a,b in zip(trace,trace[1:])):
        raise ValueError("Disconnected paths; this sample expects a single connected path")
    slope, intercept = linear_regression([t["pixel_y"]+.5 for t in trace], [t["pixel_x"] for t in trace])
    errors = [t["pixel_x"]-(slope*(t["pixel_y"]+.5)+intercept) for t in trace]
    max_error = max(abs(e) for e in errors)
    if max_error > 1.0:
        raise ValueError("Not a reliable straight-line fit; retain trace and review as curved/segmented")
    y0,y1=trace[0]["pixel_y"]+1,trace[-1]["pixel_y"]
    b0,b1=(Y_START-y0)/PX_PER_BEAT,(Y_START-y1)/PX_PER_BEAT
    x0,x1=slope*y0+intercept,slope*y1+intercept
    def normalized(x):
        value=(x-X_LEFT)/(X_RIGHT-X_LEFT)
        if abs(x-X_LEFT)<=.6:return 0
        if abs(x-X_RIGHT)<=.6:return 1
        return round(value,5)
    move={"id":f"move-{knob}-01", "kind":"move", "shape":"straight",
          "knob":knob, "direction":"right" if x1>x0 else "left",
          "start_relative_beat":b0, "end_relative_beat":b1,
          "start":{"measure":2+int(b0//4),"beat_offset":b0%4},
          "end":{"measure":2+int(b1//4),"beat_offset":b1%4},
          "control_points":[{"relative_beat":b0,"position":normalized(x0)},
                            {"relative_beat":b1,"position":normalized(x1)}],
          "extraction":"alpha_row_midpoint_and_least_squares_with_manual_grid",
          "source_pixel_bounds":{"start_y":y0,"end_y":y1,"fit_start_x":round(x0,4),"fit_end_x":round(x1,4)},
          "fit":{"rows":len(trace),"max_residual_px":round(max_error,4),
                 "rmse_px":round(math.sqrt(sum(e*e for e in errors)/len(errors)),4)},
          "review_status":"pending_user"}
    return move, trace


moves, traces = [],{}
for knob in ("left","right"):
    move,trace=trace_layer(knob)
    moves.append(move)
    traces[knob]=trace

# Check no button/hold content was silently dropped from the selected window.
for layer in ("buttons_normal","holds_normal"):
    assert Image.open(ROOT / "source" / f"{layer}.png").crop((185,396,260,972)).getbbox() is None

sample={
 "schema_version":"0.2", "song":"Bl∞min'", "difficulty":"MXM",
 "source_url":"https://sdvxindex.com/s/1889/5/",
 "source_layer_base":"https://sdvxindexasset.com/img/1889_bloomin_misoilepunch/1889_bloomin_misoilepunch_5m_xl_columns/",
 "sample":{"measures":[2,3,4],"duration_beats":BEATS,"beat_unit":"quarter_note",
           "beats_per_measure":4,"tempo_bpm":234,"audio_offset_seconds":None},
 "review_status":"pending_user", "patterns":None, "fingering":None,
 "calibration":{"method":"manual_visual_geometry", "crop":list(CROP),
                "measure2_start_y":Y_START,"pixels_per_quarter":PX_PER_BEAT,
                "position_left_x":X_LEFT,"position_right_x":X_RIGHT,
                "source_boundary_uncertainty_px":1},
 "chips":[],"holds":[],"knob_events":[],"knob_moves":moves,
 "knob_connections":[{"id":f"connection-{m['knob']}-01", "knob":m["knob"],
                      "start_relative_beat":m["start_relative_beat"],
                      "end_relative_beat":m["end_relative_beat"],
                      "entry":"observed_start_at_chart_column_boundary",
                      "exit":"visible_end", "review_status":"pending_user"} for m in moves],
 "notes":["Knob identity comes from separate left/right source layers, not from position.",
          "Time runs bottom to top. The crossing is not a direction reversal.",
          "Rows after the visible endpoint contain no knob pixels, not a stationary continuation.",
          "Stationary movement events are not stored. Connection intervals preserve activity.",
          "This checks straight diagonals only; curved and reversing paths are not validated."]
}

assert len(moves)==2
assert {m["direction"] for m in moves}=={"left","right"}
assert all(m["start_relative_beat"]==0 and m["end_relative_beat"]==10 for m in moves)
# Reconstruction must agree with observed centers, including the crossing rows.
max_normalized_fit_error=0
for move in moves:
    for point in traces[move["knob"]]:
        beat=(Y_START-(point["pixel_y"]+.5))/PX_PER_BEAT
        t=(beat-move["start_relative_beat"])/(move["end_relative_beat"]-move["start_relative_beat"])
        pos=move["control_points"][0]["position"]*(1-t)+move["control_points"][1]["position"]*t
        err=abs(X_LEFT+pos*(X_RIGHT-X_LEFT)-point["pixel_x"])
        max_normalized_fit_error=max(max_normalized_fit_error,err)
assert max_normalized_fit_error<=.6
sample["verification"]={"reconstruction_max_center_error_px":round(max_normalized_fit_error,4),
                        "method":"all observed raster rows vs reconstructed segment",
                        "human_review":"pending"}
(ROOT / "sample-002-004.json").write_text(json.dumps(sample,ensure_ascii=False,indent=2),encoding="utf-8")
(ROOT / "trace-002-004.json").write_text(json.dumps(traces,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
Image.open(ROOT / "source-composite.png").crop(CROP).save(ROOT / "source-002-004.png")
image_data=base64.b64encode((ROOT / "source-002-004.png").read_bytes()).decode()
template=(ROOT / "diagonal-review-template.html").read_text(encoding="utf-8")
fragment=template.replace("__SAMPLE_JSON__",json.dumps(sample,ensure_ascii=False)).replace("__SOURCE_IMAGE__",image_data)
(VIZ / "bloomin-diagonal-sample.html").write_text(fragment,encoding="utf-8")
print(json.dumps({"moves":moves,"reconstruction_max_center_error_px":round(max_normalized_fit_error,4)},ensure_ascii=False))
