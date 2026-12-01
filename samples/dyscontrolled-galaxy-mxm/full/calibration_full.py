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
    examples = {1:(70,972),2:(70,780),3:(195,780),4:(195,588),5:(195,396),6:(195,204),7:(320,780),8:(320,588),9:(320,396)}
    templates = {}
    for digit, (xcol, y) in examples.items():
        glyphs = _glyphs(text_px, (xcol-30, y-7, xcol-1, y), gray)
        assert len(glyphs) == 1, (digit, glyphs)
        templates[glyphs[0]] = str(digit)
    zero = _glyphs(text_px, (320-30, 204-7, 320-1, 204), gray)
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
    lane = Image.open(SOURCE / 'lane.png').convert('RGBA')
    text = Image.open(SOURCE / 'text_normal.png').convert('RGBA')
    lp,tp=lane.load(),text.load()
    templates=_digit_templates(tp)
    cols=[];measure_records={};provisional=[]
    count=(lane.width-70)//125
    for ci in range(count):
        xcol=70+ci*125
        rows=[y for y in range(lane.height) if lp[xcol+20,y]==(125,125,125,255)]
        anchors=[]
        for y in sorted(rows,reverse=True):
            label=_decode(tp,(xcol-30,y-7,xcol-1,y),(175,175,175),templates)
            assert label and '?' not in label,(ci,y,label)
            anchors.append({'measure':int(label),'y':y,'source_label_bbox':[xcol-30,y-7,xcol-1,y]})
        assert all(b['measure']==a['measure']+1 for a,b in zip(anchors,anchors[1:])),anchors
        grid=sorted([y for y in range(lane.height) if lp[xcol+20,y] in ((125,125,125,255),(34,34,34,255))],reverse=True)
        top=next(y for y in range(lane.height) if lp[xcol+20,y][3]>128)
        col={'id':ci,'column_id':ci,'column_index':ci,'xcol':xcol,'lane_x':xcol,'lane_right':xcol+55,'start_measure':anchors[0]['measure'],'printed_last_measure':anchors[-1]['measure'],'anchors':anchors,'grid_rows':grid,'lane_image_top':top,'y_bottom':972}
        cols.append(col)
        for a,b in zip(anchors,anchors[1:]):
            nodes=[y for y in grid if b['y']<=y<=a['y']]
            intervals=[u-v for u,v in zip(nodes,nodes[1:])]
            assert len(set(intervals))==1,(ci,a,intervals)
            beats=len(nodes)-1;scale=intervals[0]
            record={'measure':a['measure'],'beats_per_measure':beats,'pixels_per_beat':scale,'grid_rows':nodes,'source_column_id':ci,'source_evidence':'exact printed measure glyphs plus measured quarter grid lines'}
            if a['measure'] in measure_records:assert measure_records[a['measure']]['beats_per_measure']==beats
            measure_records[a['measure']]=record
            provisional.append({'measure':a['measure'],'beat_start':0.,'beat_end':float(beats),'column_id':ci,'xcol':xcol,'y_start':a['y'],'y_end':b['y'],'pixels_per_beat':scale})
    last=cols[-1];tail=last['anchors'][-1];n=tail['measure']
    assert sorted(measure_records)==list(range(1,n))
    # Only 1.25 beats of the final, empty measure are rendered.
    scale=measure_records[n-1]['pixels_per_beat'];tail_beats=(tail['y']-last['lane_image_top'])/scale
    measure_records[n]={'measure':n,'beats_per_measure':4,'pixels_per_beat':scale,'grid_rows':[y for y in last['grid_rows'] if y<=tail['y']],'source_column_id':last['id'],'source_evidence':'partial empty tail; preceding meter carried only for time indexing','uncertainty':'empty_tail_full_meter_unconfirmed'}
    provisional.append({'measure':n,'beat_start':0.,'beat_end':tail_beats,'column_id':last['id'],'xcol':last['xcol'],'y_start':tail['y'],'y_end':last['lane_image_top'],'pixels_per_beat':scale,'partial_empty_tail':True})
    total=0.;measures=[]
    for number in sorted(measure_records):
        m=measure_records[number];m['absolute_beat_start']=total;m['global_beat_start']=total
        total+=m['beats_per_measure'];m['absolute_beat_end']=total;m['global_beat_end']=total;m['meter_status']='image_inferred_pending_human_review';measures.append(m)
    for s in provisional:
        m=measures[s['measure']-1];s['absolute_beat_start']=m['absolute_beat_start']+s['beat_start'];s['absolute_beat_end']=m['absolute_beat_start']+s['beat_end']
    cal={'schema_version':'1.0','chart':'Dyscontrolled Galaxy MXM 19.8','source_image_size':list(lane.size),'columns':cols,'measures':measures,'measure_segments':provisional,'tempo_events':[],'review_status':'pending_user','chart_end':{'measure':n,'beat_offset':tail_beats,'meaning':'rendered lane end, not synchronized audio end'},'uncertainties':['Source PNG transcription is pending human review.','Final empty tail meter is unconfirmed; its visible duration is measured.','Audio offset and stops are not encoded by these PNG layers.']}
    for i,col in enumerate(cols):
        end=cols[i+1]['start_measure'] if i+1<len(cols) else n
        col['end_measure_exclusive']=end;col['owned_start']={'measure':col['start_measure'],'beat_offset':0.};col['owned_end']={'measure':end,'beat_offset':tail_beats if i==len(cols)-1 else 0.}
        col['y_top']=time_to_pixel(cal,end,tail_beats if i==len(cols)-1 else 0.,column_id=i)['y']
    for col in cols:
        for color in [(102,255,0),(125,195,255),(245,169,184)]:
            ys=[y for y in range(lane.height) if any(tp[x,y][:3]==color and tp[x,y][3]>128 for x in range(col['xcol']+55,min(col['xcol']+100,lane.width)))]
            groups=[]
            for y in ys:
                if groups and y==groups[-1][-1]+1:groups[-1].append(y)
                else:groups.append([y])
            for group in groups:
                y=group[-1]+1;box=[col['xcol']+55,y-7,col['xcol']+100,y]
                value=_decode(tp,box,color,templates)
                assert value and '?' not in value,(col['id'],y,value)
                cal['tempo_events'].append({**pixel_to_time(cal,col['id'],y),'bpm':int(value),'source_column_id':col['id'],'source_y':y,'source_label_bbox':box,'evidence':'exact glyph match of printed BPM label'})
    cal['tempo_events']=list({(e['absolute_beat'],e['bpm']):e for e in cal['tempo_events']}.values());cal['tempo_events'].sort(key=lambda e:e['absolute_beat'])
    cal['chart_end']['absolute_beat']=global_beat(cal,cal['chart_end'])
    error=0.;tests=0
    for s in provisional:
        for step in range(int((s['beat_end']-s['beat_start'])*4)+1):
            b=s['beat_start']+step/4;y=s['y_start']-(b-s['beat_start'])*s['pixels_per_beat'];point=pixel_to_time(cal,s['column_id'],y)
            error=max(error,abs(global_beat(cal,point)-(s['absolute_beat_start']+step/4)));tests+=1
    assert error<1e-7
    cal['validation']={'printed_measure_labels_exactly_decoded':sum(len(c['anchors']) for c in cols),'all_complete_measures_regular_quarter_spacing':True,'consecutive_measure_labels_verified':True,'beat_point_roundtrips':tests,'maximum_absolute_beat_roundtrip_error':error,'tempo_labels_exactly_decoded':len(cal['tempo_events'])}
    CALIBRATION_PATH.write_text(json.dumps(cal,ensure_ascii=False,indent=2),encoding='utf8')
    return cal

if __name__=='__main__':
    cal=build()
    print(json.dumps({'columns':len(cal['columns']),'measures':len(cal['measures']),'tempo_events':cal['tempo_events'],'non4':[(m['measure'],m['beats_per_measure']) for m in cal['measures'] if m['beats_per_measure']!=4]}))
