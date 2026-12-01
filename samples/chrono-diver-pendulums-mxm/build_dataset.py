"""Transcribe the complete continuous source strip; retain raster uncertainty.

Run with Python 3.12 and Pillow. This reuses the project's audited knob extractor,
adapting only dimensions, source names, and QA pagination to the continuous strip.
No Bl∞min' corrections or musical assumptions are copied to this chart.
"""
from pathlib import Path
from collections import Counter
from bisect import bisect_right
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
from PIL import Image

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
SOURCE = ROOT / 'source'
FULL = ROOT / 'full'
FULL.mkdir(exist_ok=True)
XCOL = 48

def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def runs(values):
    out = []
    for value in values:
        if not out or value != out[-1][-1] + 1:
            out.append([])
        out[-1].append(value)
    return out

def main():
    knowledge = json.loads((PROJECT / 'pattern-knowledge.json').read_text(encoding='utf-8'))
    source = json.loads((SOURCE / 'song-detail.json').read_text(encoding='utf-8'))
    difficulty = next(d for d in source['difficulties'] if d['type'] == 'maximum')
    song = {'song': source['title'], 'artist': source['artist'], 'song_id': source['songid'],
            'difficulty': 'MXM', 'displayed_level': difficulty['level'], 'bpm': source['bpm'],
            'source_url': 'https://sdvxindex.com/s/1260/5/', 'retrieved_date': '2026-10-24',
            'catalog_snapshot': difficulty, 'catalog_counts_are_chain_components': True,
            'catalog_version': 'songsv1.4.7 + song-data/1260xa.json'}
    save(ROOT / 'song.json', song)
    lane = Image.open(SOURCE / 'horizontal-lane.png').convert('RGBA')
    text = Image.open(SOURCE / 'horizontal-text_normal.png').convert('RGBA')
    height = lane.height
    lp, tp = lane.load(), text.load()
    anchors = sorted([y for y in range(height) if lp[XCOL + 20, y] == (125,125,125,255)], reverse=True)
    grids = sorted([y for y in range(height) if lp[XCOL + 20, y] in ((125,125,125,255),(34,34,34,255))], reverse=True)
    glyph = load_module('source_glyph', PROJECT / 'samples/bloomin-mxm/full/calibration_full.py')
    templates = {}
    for n, y in enumerate(anchors[:9], 1):
        gs = glyph._glyphs(tp, (XCOL-30,y-7,XCOL-1,y), (175,175,175))
        assert len(gs) == 1
        templates[gs[0]] = str(n)
    tenth = glyph._glyphs(tp, (XCOL-30,anchors[9]-7,XCOL-1,anchors[9]), (175,175,175))
    assert len(tenth) == 2 and templates[tenth[0]] == '1'
    templates[tenth[1]] = '0'
    labels = [glyph._decode(tp, (XCOL-30,y-7,XCOL-1,y), (175,175,175), templates) for y in anchors]
    assert labels == [str(n) for n in range(1, len(anchors)+1)], labels
    intervals = Counter(a-b for a,b in zip(grids,grids[1:]))
    assert set(intervals) == {48}, intervals
    ppb = 48
    bottom = anchors[0]
    measures = []
    for i, y in enumerate(anchors):
        following = anchors[i+1] if i+1 < len(anchors) else None
        length = (y-following)/ppb if following is not None else 4
        start = (bottom-y)/ppb
        measures.append({'measure': i+1, 'beats_per_measure': length,
                         'absolute_beat_start': start, 'absolute_beat_end': start+length,
                         'quarter_beat_start': start, 'source_y': y,
                         'pixels_per_beat': ppb, 'meter_status': 'printed_grid_inference' if following else 'partial_tail_4_quarters_unconfirmed',
                         'source_label': labels[i]})
    starts = [m['absolute_beat_start'] for m in measures]
    def stamp(beat):
        beat = max(0, beat)
        i = min(len(starts)-1, max(0, bisect_right(starts, beat+1e-8)-1))
        return {'measure': i+1, 'beat_offset': round(beat-starts[i],8),
                'quarter_beat': round(beat,8), 'seconds_from_chart_start': round(beat*60/196,8)}
    def at(y):
        return stamp((bottom-y)/ppb)
    tempos = []
    for color in [(102,255,0),(125,195,255),(245,169,184)]:
        ys = [y for y in range(height) if any(tp[x,y][:3] == color and tp[x,y][3] > 128 for x in range(XCOL+55,lane.width))]
        for run in runs(ys):
            y = run[-1]+1
            value = glyph._decode(tp,(XCOL+55,y-7,lane.width,y),color,templates)
            assert value.isdigit(), (y,value)
            tempos.append({**at(y),'bpm':int(value),'source_y':y,'evidence':'printed_color_glyph_exact_match'})
    assert [(t['quarter_beat'],t['bpm']) for t in tempos] == [(0,196)], tempos
    chart_end = at(0)
    segments = []
    for m in measures:
        extent = min(m['beats_per_measure'],m['source_y']/ppb)
        segments.append({'measure':m['measure'],'beat_start':0,'beat_end':extent,'column_id':0,'xcol':XCOL,
                         'y_start':m['source_y'],'y_end':m['source_y']-extent*ppb,'pixels_per_beat':ppb})
    calibration = {'schema_version':'1.0','chart':source['title']+' MXM',
        'source_image_size':lane.size,'measures':measures,'tempo_events':tempos,
        'columns':[{'id':0,'column_id':0,'xcol':XCOL,'start_measure':1,'end_measure_exclusive':len(measures),
                    'y_top':0,'y_bottom':bottom,'owned_start':{'measure':1,'beat_offset':0},
                    'owned_end':chart_end}], 'measure_segments':segments,'chart_end':chart_end,
        'review_status':'pending_user','uncertainties':['Final printed measure has no following barline; its full meter is unconfirmed.',
            'Quarter time derives from printed grids; audio synchronization and stops are unconfirmed.']}
    save(FULL / 'calibration-full.json',calibration)
    chips, holds, raw = [], [], []
    pixel_audit = {}
    lanes = [('BT-A',8,17,'bt'),('BT-B',18,27,'bt'),('BT-C',28,37,'bt'),('BT-D',38,47,'bt'),
             ('FX-L',8,27,'fx'),('FX-R',28,47,'fx')]
    for kind, filename, target in [('chip','buttons_normal',chips),('hold','holds_normal',holds)]:
        im = Image.open(SOURCE / ('horizontal-'+filename+'.png')).convert('RGBA')
        px = im.load()
        assigned = set()
        def qualifies(pixel, family):
            r,g,b,a = pixel
            return a > 128 and (r > 230 and b < 55 if family == 'fx' else g > 120 and b > 140 if kind == 'hold' else r > 170 and g > 190 and b > 190)
        for name, lo, hi, family in lanes:
            rows = {}
            minimum = (5 if kind == 'hold' else 6) if family == 'bt' else 1
            for y in range(height):
                xs = [x for x in range(XCOL+lo,XCOL+hi) if qualifies(px[x,y],family)]
                if len(xs) >= minimum:
                    rows[y] = xs
            for group in runs(sorted(rows)):
                ys = group
                xs = [x for y in ys for x in rows[y]]
                bbox = [min(xs),ys[0],max(xs)+1,ys[-1]+1]
                evidence = {'lane':name,'kind':kind,'source_bbox':bbox,'source_layer':'horizontal-'+filename+'.png'}
                raw.append(evidence)
                assigned.update((x,y) for y in ys for x in rows[y])
                if kind == 'chip':
                    assert len(ys) == 3, evidence
                    target.append({**at(ys[-1]+1),'id':'','kind':'chip','lane':name,
                                   'source_bbox':bbox,'source_event_y':ys[-1]+1,'source_layer':evidence['source_layer'],
                                   'quality':{'time_uncertainty_px':1},'review_status':'pending_user'})
                else:
                    target.append({'id':'','kind':'hold','lane':name,'start':at(ys[-1]+1),'end':at(ys[0]),
                        'source_bbox':bbox,'source_layer':evidence['source_layer'],
                        'quality':{'time_uncertainty_px':1},'review_status':'pending_user'})
        qualified = {(x,y) for y in range(height) for x in range(im.width) if qualifies(px[x,y],'bt') or qualifies(px[x,y],'fx')}
        pixel_audit[kind] = {'qualified_pixels':len(qualified),'assigned_pixels':len(assigned),
                             'unassigned_pixels':len(qualified-assigned)}
    chips.sort(key=lambda c:(c['quarter_beat'],c['lane']))
    holds.sort(key=lambda h:(h['start']['quarter_beat'],h['lane']))
    for kind,events in [('chip',chips),('hold',holds)]:
        for n,event in enumerate(events,1):
            event['id'] = f'{kind}-{n:05d}'
    save(FULL / 'raw-buttons-full.json',raw)
    # Materialize the dimension-adapted extractor so that rebuilding remains reviewable.
    code = (PROJECT / 'samples/bloomin-mxm/full/extract_knobs_full.py').read_text(encoding='utf-8')
    code = code.replace('range(0,978)',f'range(0,{height})').replace('range(978)',f'range({height})')
    code = code.replace('min(978,',f'min({height},').replace('min(4570,',f'min({lane.width},')
    code = code.replace("f'laser_{", "f'horizontal-laser_{")
    code = code.replace("SOURCE/'lane.png'", "SOURCE/'horizontal-lane.png'")
    code = code.replace('sdvxindex raster layers, chart 1889/5','sdvxindex raster layers, chart 1260/5')
    code = code.replace('    render_qa(mapper,data)','    # Continuous-strip QA is provided by the combined review report.')
    save_path = FULL / 'extract_knobs_full.py'
    save_path.write_text(code,encoding='utf-8')
    subprocess.run([sys.executable,str(save_path)],check=True,capture_output=True)
    knobs = json.loads((FULL / 'knobs-full.json').read_text(encoding='utf-8'))
    for key in ['slams','knob_paths','knob_moves','knob_connections']:
        for event in knobs[key]:
            def annotate(point):
                m = measures[point['measure']-1]
                point.update(stamp(m['absolute_beat_start']+point['beat_offset']))
            if key == 'slams': annotate(event)
            elif key == 'knob_paths':
                for point in event['points']: annotate(point)
            else:
                annotate(event['start']); annotate(event['end'])
    chart = {'schema_version':'1.0.0','song':source['title'],'artist':source['artist'],'difficulty':'MXM',
        'displayed_level':difficulty['level'],'source_url':song['source_url'],'review_status':'pending_user',
        'audio_offset_seconds':None,'measures':measures,'tempo_events':tempos,'chart_end':chart_end,
        'time_basis':{'beat_unit':'quarter_note','seconds_origin':'measure_1_start_not_audio_sync','meter':'printed_grid_inference'},
        'chips':chips,'holds':holds,**{k:knobs[k] for k in ['slams','knob_paths','knob_moves','knob_connections']},
        'annotations':{'pattern_labels':[],'fingering_hypotheses':[],'human_difficulty_labels':[]},
        'issues':knobs['issues']+calibration['uncertainties'],
        'provenance':{'source_files':[{'path':'../source/'+p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(SOURCE.glob('horizontal-*.png'))],
                      'knowledge_sha256':hashlib.sha256((PROJECT/'pattern-knowledge.json').read_bytes()).hexdigest()},
        'interpretation_limits':['Raster transcription is pending human review.','Object counts differ from game chain counts.',
            'No exact hand allocation or numeric difficulty prediction is inferred.']}
    chart['summary'] = {k:len(chart[k]) for k in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']}
    chart['summary']['rendered_measures'] = len(measures)
    save(FULL / 'chart-full.json',chart)
    validation = {'review_status':'pending_user','source_chip_count':int(difficulty['chip_count']),
        'extracted_chips':len(chips),'chip_count_matches_source':len(chips)==int(difficulty['chip_count']),
        'pixel_audit':pixel_audit,'printed_measure_labels_verified':len(labels),'grid_interval_histogram':dict(intervals),
        'bpm_labels_verified':tempos,'summary':chart['summary'],
        'knob_validation':json.loads((FULL/'knobs-validation.json').read_text(encoding='utf-8'))}
    assert validation['chip_count_matches_source']
    assert all(v['unassigned_pixels']==0 for v in pixel_audit.values())
    save(ROOT / 'validation.json',validation)
    print(json.dumps({'summary':chart['summary'],'pixel_audit':pixel_audit},ensure_ascii=True))

if __name__ == '__main__':
    main()
