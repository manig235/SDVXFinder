"""Small, calibrated image-to-event proof of concept; not a general chart parser.

Only chip notes are detected automatically. Measure calibration and the single
slam are visually transcribed. All resulting events await user review.
"""
from pathlib import Path
import base64
import json
from PIL import Image

ROOT = Path(__file__).parent
VIZ = Path(r"C:\Users\Manig\.codex\visualizations\2026\10\23\01a1694a-00ec-7e13-abd0-9aa228e8f042")
SOURCE_URL = "https://sdvxindex.com/s/1889/5/"
CROP = (308, 396, 382, 784)
image = Image.open(ROOT / "source/buttons_normal.png").convert("RGBA")
px = image.load()
points = {(x,y) for y in range(393,784) for x in range(320,378) if px[x,y][3] > 128}
components = []
while points:
    seed = points.pop()
    stack, component = [seed], [seed]
    while stack:
        x,y = stack.pop()
        for neighbor in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
            if neighbor in points:
                points.remove(neighbor)
                stack.append(neighbor)
                component.append(neighbor)
    xs,ys = zip(*component)
    components.append((min(xs),min(ys),max(xs),max(ys)))

notes = []
for x0,y0,x1,y1 in components:
    # The renderer positions chip rectangles immediately above the event line.
    event_y = y1 + 1
    if not 396 < event_y <= 780:
        continue
    width, height = x1-x0+1, y1-y0+1
    if height != 3:
        raise ValueError(f"Unexpected glyph: {(x0,y0,x1,y1)}")
    if width == 9 and x0 in (328,338,348,358):
        lane = "BT-" + "ABCD"[(x0-328)//10]
    elif width == 19 and x0 in (328,348):
        lane = "FX-L" if x0 == 328 else "FX-R"
    else:
        raise ValueError(f"Unrecognized glyph: {(x0,y0,x1,y1)}")
    step = (780-event_y)/12
    if step != int(step):
        raise ValueError("Chip does not align to the proposed sixteenth grid")
    step = int(step)
    notes.append({"id":f"chip-{step+1:02}", "kind":"chip", "lane":lane,
                  "measure":6+step//16, "beat_offset":(step%16)/4,
                  "relative_beat":step/4, "step":step,
                  "source_bbox":[x0,y0,x1+1,y1+1], "source_event_y":event_y,
                  "extraction":"alpha_component_with_manual_calibration",
                  "review_status":"pending_user"})
notes.sort(key=lambda n:n["step"])

sample = {
  "schema_version":"0.1", "song":"Bl∞min'", "artist":"MisoilePunch♪ -Forever-",
  "difficulty":"MXM", "requested_level":20, "source_url":SOURCE_URL,
  "source_layer_base":"https://sdvxindexasset.com/img/1889_bloomin_misoilepunch/1889_bloomin_misoilepunch_5m_xl_columns/",
  "sample":{"measures":[6,7],"beat_unit":"quarter_note","beats_per_measure":4,
            "meter_status":"image_inference_pending_user", "tempo_bpm":234,
            "tempo_basis":"234 label at measure 1; no visible tempo change before sample",
            "duration_beats":8, "audio_offset_seconds":None},
  "review_status":"pending_user", "patterns":None, "fingering":None,
  "calibration":{"method":"manual_image_geometry", "measure6_start_y":780,
                 "pixels_per_quarter":48, "chip_event_anchor":"bottom_plus_one",
                 "crop":list(CROP)},
  "chips":notes, "holds":[],
  "knob_events":[{"id":"knob-01", "kind":"slam", "knob":"left",
                  "direction":"right", "measure":7, "beat_offset":0,
                  "relative_beat":4, "source_bbox":[317,573,378,591],
                  "extraction":"manual_visual_transcription", "review_status":"pending_user",
                  "connection":"isolated_slam_as_visible; no sustained motion inferred from decorative tail"}],
  "knob_moves":[],
  "notes":["No pattern or fingering classification has been performed.",
           "A decorative tail on a slam is not interpreted as a timed move.",
           "Source bar 8 event is outside this sample.",
           "Only this fixed layout and sample have been calibrated."]
}

# Integrity checks catch missing/duplicated grid positions and unsupported glyphs.
assert len(notes)==32 and [n["step"] for n in notes] == list(range(32))
assert sum(n["lane"].startswith("BT") for n in notes)==31
assert [n["step"] for n in notes if n["lane"].startswith("FX")] == [16]
for layer in ("holds_normal", "laser_right_normal"):
    assert Image.open(ROOT / "source" / f"{layer}.png").crop((310,396,382,780)).getbbox() is None
(ROOT / "sample-006-007.json").write_text(json.dumps(sample,ensure_ascii=False,indent=2),encoding="utf-8")
Image.open(ROOT / "source-composite.png").crop(CROP).save(ROOT / "source-006-007.png")
source_image = base64.b64encode((ROOT / "source-006-007.png").read_bytes()).decode()
template = (ROOT / "review-template.html").read_text(encoding="utf-8")
fragment = template.replace("__SAMPLE_JSON__",json.dumps(sample,ensure_ascii=False)).replace("__SOURCE_IMAGE__",source_image)
(VIZ / "bloomin-first-sample.html").write_text(fragment,encoding="utf-8")
print(json.dumps({"chips":len(notes),"bt":31,"fx":1,"slams":1,"review":"pending_user",
                  "measure6":[n["lane"] for n in notes[:16]],"measure7":[n["lane"] for n in notes[16:]]},ensure_ascii=False))
