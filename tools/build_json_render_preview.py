"""Build a read-only JSON/Canvas reproduction comparison; no source downloads.

Reference PNGs are stitched from saved normal layers. The renderer receives only
compact event data, never reference pixels, source bboxes, or raster traces.
"""
import argparse
import base64
import gzip
import html
import io
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
LANES = ['BT-A', 'BT-B', 'BT-C', 'BT-D', 'FX-L', 'FX-R']
CASES = [
    ('daisycutter-mxm', 3, 6, '버튼·홀드와 양쪽 노브'),
    ('daisycutter-mxm', 43, 46, '곡선 노브·직각'),
    ('bloomin-mxm', 55, 56, '촘촘한 BT·FX 입력'),
    ('bloomin-mxm', 96, 99, '여러 홀드의 시작·끝 / 원본 열 경계 연결'),
    ('akasha-mxm', 86, 88, 'BT·FX 복합 입력'),
    ('feels-seasickness-mxm', 41, 43, '마디별 원본 세로 간격 변화'),
]
LAYERS = ['lane.png', 'holds_normal.png', 'laser_left_normal.png',
          'laser_right_normal.png', 'buttons_normal.png', 'text_normal.png']


def dumps(o):
    return json.dumps(o, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def compact(d, first, last):
    ms = [m for m in d['measures'] if first <= m['measure'] <= last]
    lo = ms[0]['quarter_beat_start']
    hi = ms[-1]['quarter_beat_start'] + ms[-1]['beats_per_measure']
    overlap = lambda a, b: a < hi and b > lo
    paths = [p for p in d['knob_paths']
             if overlap(p['points'][0]['quarter_beat'], p['points'][-1]['quarter_beat'])]
    # Keep complete intersecting segments, so clipping interpolates the edge.
    pp = []
    for p in paths:
        points = p['points']
        keep = set()
        for i in range(len(points)-1):
            if points[i]['quarter_beat'] <= hi and points[i+1]['quarter_beat'] >= lo:
                keep.update([i, i+1])
        if keep:
            selected = [[points[i]['quarter_beat'], points[i]['position']] for i in sorted(keep)]
            # A change of pixels-per-beat changes the drawing slope, not time.
            # Insert exact interpolated measure intersections without quantizing.
            nodes = []
            for a, b in zip(selected, selected[1:]):
                nodes.append(a)
                for m in ms:
                    q = m['quarter_beat_start']
                    if a[0] < q < b[0]:
                        nodes.append([q, a[1]+(b[1]-a[1])*(q-a[0])/(b[0]-a[0])])
            nodes.append(selected[-1])
            pp.append([int(p['knob'] == 'right'),
                       nodes])
    tempos = [t for t in d['tempo_events'] if t['quarter_beat'] <= lo][-1:]
    tempos += [t for t in d['tempo_events'] if lo < t['quarter_beat'] < hi]
    payload = dict(song=d['song'], difficulty=d['difficulty'], start=lo, end=hi,
        measures=[[m['measure'], m['quarter_beat_start'], m['beats_per_measure'],
                   m['pixels_per_beat']] for m in ms],
        tempo=[[t['quarter_beat'], t['bpm']] for t in tempos],
        chips=[[LANES.index(o['lane']), o['quarter_beat']] for o in d['chips']
               if lo <= o['quarter_beat'] < hi],
        holds=[[LANES.index(o['lane']), o['start']['quarter_beat'], o['end']['quarter_beat']]
               for o in d['holds'] if overlap(o['start']['quarter_beat'], o['end']['quarter_beat'])],
        slams=[[int(o['knob'] == 'right'), o['quarter_beat'], o['from_position'], o['to_position']]
               for o in d['slams'] if lo <= o['quarter_beat'] < hi], paths=pp,
        review_status=d['review_status'], representation='normal_transcription_not_site_simplified')
    return payload, ms, paths


def reference(sample, measures):
    """Restack source measures to a single column; preserve their native spacing."""
    cal = json.loads((sample/'full/calibration-full.json').read_text(encoding='utf-8'))
    cols = {c.get('column_id', c.get('id')): c for c in cal['columns']}
    layers = [(n, Image.open(sample/'source'/n).convert('RGBA')) for n in LAYERS]
    height = round(sum(m['beats_per_measure']*m['pixels_per_beat'] for m in measures))
    result = Image.new('RGBA', (96, height), '#101216')
    bottom = height
    for m in measures:
        col = cols[m.get('source_column_id', 0)]
        x = col['xcol']
        y = m['grid_rows'][0] if 'grid_rows' in m else m['source_y']
        h = round(m['beats_per_measure']*m['pixels_per_beat'])
        box = (x-20, round(y-h), x+76, round(y))
        bottom -= h
        for _, im in layers:
            result.alpha_composite(im.crop(box), (0, bottom))
    return result.convert('RGB')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='benchmarks/json-render-preview-2026-10-24')
    args = parser.parse_args()
    out = ROOT/args.out
    out.mkdir(parents=True, exist_ok=True)
    cases, report, cards = [], [], []
    for index, (name, first, last, purpose) in enumerate(CASES):
        sample = ROOT/'samples'/name
        src = sample/'full/chart-full.json'
        d = json.loads(src.read_text(encoding='utf-8'))
        payload, ms, paths = compact(d, first, last)
        encoded = dumps(payload).encode('utf-8')
        (out/f'case-{index+1}.json').write_bytes(encoded)
        im = reference(sample, ms)
        im.save(out/f'reference-{index+1}.png')
        buffer = io.BytesIO(); im.save(buffer, format='PNG')
        b64 = base64.b64encode(buffer.getvalue()).decode('ascii')
        cases.append(payload)
        residuals = [p.get('quality', {}).get('measured_max_horizontal_residual_px') for p in paths]
        residuals = [v for v in residuals if isinstance(v, (int, float))]
        row = dict(sample=name, first=first, last=last, purpose=purpose,
                   counts={k:len(payload[k]) for k in ['chips','holds','slams','paths']},
                   render_json_bytes=len(encoded), render_json_gzip_bytes=len(gzip.compress(encoded, mtime=0)),
                   reference_crop_png_bytes=len(buffer.getvalue()),
                   source_path_recorded_max_horizontal_residual_px=max(residuals, default=None),
                   residual_note='Existing extraction QA, not an independent renderer accuracy measurement.',
                   reference_layers=LAYERS, reference_stitched_by_measure=True)
        report.append(row)
        title = html.escape(f"{d['song']} {d['difficulty']} · {first}–{last}마디")
        cards.append(f'''<article id="case-{index+1}"><h2>{title}</h2><p>{purpose}</p>
<div class="columns"><div><h3>원본 normal 레이어</h3><img width="192" height="{im.height*2}" src="data:image/png;base64,{b64}" alt="{title} 원본"></div>
<div><h3>JSON → Canvas</h3><canvas id="chart-{index}" aria-label="{title} 재현"></canvas></div></div>
<div class="size">구간 JSON {len(encoded):,} B · gzip {row['render_json_gzip_bytes']:,} B<br>원본 비교용 PNG {len(buffer.getvalue()):,} B</div></article>''')
    (out/'report.json').write_text(json.dumps(dict(cases=report,
        limitations=['Six selected ranges, not a corpus-wide accuracy audit.',
                     'Reference: normal lane/hold/laser/button/text layers; chain counters and laser hand icons excluded.',
                     'Renderer: compact events only; no reference pixels, bboxes or raster traces.',
                     'Original pixels-per-beat is transcription layout resolution, not game scroll speed.',
                     'Timing is not quantized. Both previews retain source measure spacing.']),
        ensure_ascii=False, indent=2), encoding='utf-8')
    script = (ROOT/'tools/json-chart-renderer.js').read_text(encoding='utf-8')
    page = '''<!doctype html><html lang="ko"><meta charset="utf-8"><title>JSON 채보 재현 비교</title>
<style>*{box-sizing:border-box}body{margin:0;background:#101216;color:#e8edf4;font:15px/1.6 "Segoe UI","Malgun Gothic",sans-serif}main{max-width:1600px;padding:32px;margin:auto}h1{font-size:30px;letter-spacing:-1px;margin:0 0 12px}header p{max-width:1150px;color:#aeb7c6}#grid{display:grid;grid-template-columns:repeat(3,minmax(420px,1fr));gap:22px;align-items:start}article{background:#191e26;border:1px solid #333e4e;border-radius:10px;padding:20px}h2{font-size:17px;margin:0}article p{font-size:12px;color:#aeb7c6;margin:6px 0 14px}.columns{display:flex;justify-content:center;gap:18px}.columns>div{width:192px}h3{font-size:12px;font-weight:500;color:#b7c8d9;text-align:center;margin:0 0 12px}.columns img{display:block;image-rendering:pixelated}.columns canvas{display:block}.size{font-size:12px;color:#aeb7c6;margin-top:16px}button{background:#28374b;border:1px solid #537092;color:#e8edf4;padding:7px 14px;border-radius:5px;cursor:pointer;margin:0 8px 20px 0}#status{color:#74dbc7;font-size:13px}@media(max-width:1300px){#grid{grid-template-columns:repeat(2,minmax(420px,1fr))}}@media(max-width:900px){#grid{grid-template-columns:1fr}main{padding:16px}}</style>
<main><header><h1>저장된 JSON만으로 채보 재현</h1><p>왼쪽은 보관된 SDVX INDEX 일반 레이어를 합성한 비교본, 오른쪽은 이벤트 JSON에서 직접 그린 Canvas입니다. 양쪽 모두 같은 마디와 원본의 세로 간격을 사용합니다. 원본은 마디별로 이어 붙였으며 체인 수·노브 손 아이콘은 양쪽에서 제외했습니다. 세로 간격은 전사 이미지의 해상도이며 게임 스크롤 속도를 뜻하지 않습니다.</p><button id="export">비교 이미지 PNG 만들기</button><button id="mode">겹쳐 비교</button><span id="status"></span></header><section id="grid">''' + ''.join(cards) + '</section></main>'
    page += '<script id="data" type="application/json">'+dumps(cases).replace('<','\\u003c')+'</script><script>'+script+'</script></html>'
    (out/'comparison.html').write_text(page, encoding='utf-8')
    print(dumps(report))


if __name__ == '__main__':
    main()
