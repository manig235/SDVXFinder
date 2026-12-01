"""Inspect and repair only retained failures raised inside raster calibration."""
from collections import Counter
from pathlib import Path
import argparse
import hashlib
import json
import sys
from time import perf_counter
import traceback
from unittest.mock import patch
from PIL import Image, ImageDraw

PROJECT = Path(__file__).resolve().parents[1]
QA = PROJECT / 'corpus/qa/calibration-repair'
COLORS = [(102, 255, 0), (125, 195, 255), (245, 169, 184)]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def candidates():
    entries = {row['chart_key']: row for row in read(PROJECT / 'corpus/manifest.json')['charts']}
    failed = read(PROJECT / 'corpus/failure-queue.json')['records']
    return [entries[row['chart_key']] for row in failed if 'in calibrate' in row.get('status_record', {}).get('error', '')]


def inspect():
    import transcribe_continuous_chart as pipeline
    glyph = pipeline.load_module('calibration_repair_glyphs', PROJECT / 'samples/daisycutter-mxm/full/calibration_full.py')
    records, strips = [], []
    for row in candidates():
        root = PROJECT / row['sample_dir']
        lane = Image.open(root / 'source/lane.png').convert('RGBA')
        text = Image.open(root / 'source/text_normal.png').convert('RGBA')
        w, h = lane.size
        lp, tp, gray, xcol = lane.load(), text.load(), (175, 175, 175), 48
        anchors = sorted([y for y in range(h) if lp[xcol + 20, y] == (125, 125, 125, 255)], reverse=True)
        present = [y for y in anchors if glyph.glyphs(tp, (18, y-7, 47, y), gray)]
        templates = {glyph.glyphs(tp, (18, y-7, 47, y), gray)[0]: str(n) for n, y in enumerate(present[:9], 1)}
        zero = glyph.glyphs(tp, (18, present[9]-7, 47, present[9]), gray)
        templates[zero[1]] = '0'
        measure_labels = [{'y': y, 'value': glyph.decode(tp, (18, y-7, 47, y), gray, templates)} for y in anchors]
        tempos = []
        for color in COLORS:
            ys = [y for y in range(h) if any(tp[x,y][:3] == color and tp[x,y][3] > 128 for x in range(103,w))]
            groups = []
            for y in ys:
                if groups and y == groups[-1][-1] + 1:
                    groups[-1].append(y)
                else:
                    groups.append([y])
            for group in groups:
                y = group[-1] + 1
                value = glyph.decode(tp, (103,y-7,w,y), color, templates)
                tempos.append({'y': y, 'value': value, 'color': color, 'height': len(group), 'outside_chart': y > anchors[0], 'glyphs': glyph.glyphs(tp, (103,y-7,w,y), color)})
                if '?' in value or y > anchors[0]:
                    strips.append((row['chart_key'] + ' BPM y=' + str(y) + ' old=' + value, text, y, lane))
        unknown = [item for item in measure_labels if '?' in item['value']]
        for item in unknown:
            strips.append((row['chart_key'] + ' measure y=' + str(item['y']) + ' old=' + item['value'], text, item['y'], lane))
        records.append({'chart_key': row['chart_key'], 'title': read(root/'song.json')['title'], 'metadata_bpm': read(root/'song.json')['bpm'], 'size': [w,h], 'bottom_anchor': anchors[0], 'unknown_measures': unknown, 'tempo_labels': tempos, 'digit_templates': {digit: template for template,digit in templates.items()}})
    canvas = Image.new('RGB', (1000, max(1, len(strips))*150), '#16181b')
    draw = ImageDraw.Draw(canvas)
    for index, (label, text, y, lane) in enumerate(strips):
        crop = Image.new('RGBA', (text.width, 20), '#101114')
        box = (0, max(0,y-12), text.width, min(text.height,y+8))
        crop.alpha_composite(lane.crop(box))
        crop.alpha_composite(text.crop(box))
        canvas.paste(crop.convert('RGB').resize((text.width*5,100), Image.Resampling.NEAREST), (10,index*150+25))
        draw.text((10,index*150+6), label, fill='white')
    QA.mkdir(parents=True, exist_ok=True)
    canvas.save(QA/'problem-labels.png')
    save(QA/'inspection.json', records)
    print(json.dumps([{'chart_key': r['chart_key'], 'unknown_measures': r['unknown_measures'], 'unknown_tempos': [{k:v for k,v in t.items() if k!='glyphs'} for t in r['tempo_labels'] if '?' in t['value'] or t['outside_chart']]} for r in records], ensure_ascii=True), flush=True)


def regression():
    import transcribe_continuous_chart as pipeline
    selected = read(PROJECT/'benchmarks/2026-10-24-random-18-19/selection.json')['selected']
    checks = []
    for row in selected:
        root = PROJECT/'samples'/row['key']
        expected = read(root/'full/calibration-full.json')
        original_sha = hashlib.sha256((root/'full/calibration-full.json').read_bytes()).hexdigest()
        with patch.object(pipeline, 'save'), patch.object(Image.Image, 'save'):
            actual = pipeline.calibrate(root, read(root/'song.json'))
        actual = json.loads(json.dumps(actual, ensure_ascii=False))
        checks.append({'chart_key': row['key'], 'calibration_json_identical': actual == expected, 'original_calibration_sha256': original_sha})
        assert actual == expected, row['key']
    save(QA/'regression.json', {'scope': 'All six frozen random benchmark calibrations; file writes suppressed.', 'checks': checks, 'all_identical': True})
    return checks


def repair():
    import build_corpus
    import verify_corpus
    checks = regression()
    report = {'schema_version': '1.0.0', 'scope': 'Only retained calibration failures; raster source files and the database are not rewritten.', 'regression': checks, 'results': []}
    manifest = read(PROJECT/'corpus/manifest.json')
    _, paths = verify_corpus.validate_manifest(manifest)
    for candidate in candidates():
        key = candidate['chart_key']
        root = PROJECT/candidate['sample_dir']
        qa = QA/key
        qa.mkdir(parents=True, exist_ok=True)
        source_files = sorted((root/'source').glob('*.png')) + [root/'source/song-source.json']
        before = {str(path.relative_to(PROJECT)).replace('\\','/'): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_files}
        status_path = PROJECT/'corpus/status'/(key+'.json')
        (qa/'prior-failure-status.json').write_bytes(status_path.read_bytes())
        started = perf_counter()
        result = build_corpus.process_chart(candidate)
        after = {str(path.relative_to(PROJECT)).replace('\\','/'): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_files}
        item = {'chart_key': key, 'status': result['status'], 'elapsed_seconds': round(perf_counter()-started,6), 'source_files_unchanged': before == after, 'source_sha256_before': before, 'source_sha256_after': after}
        assert before == after, ('Source changed', key)
        if result['status'] == 'success':
            verified = verify_corpus.validate_success(candidate, paths[key], result, True, True)
            item['independent_verification'] = verified
            assert verified['verification_status'] == 'verified', verified
        else:
            item['error'] = result.get('error')
        report['results'].append(item)
        save(QA/'repair-report.json', report)
        print(json.dumps({'chart_key': key, 'status': item['status'], 'elapsed_seconds': item['elapsed_seconds'], 'source_files_unchanged': item['source_files_unchanged'], 'independent_verification': item.get('independent_verification',{}).get('verification_status'), 'error': item.get('error')},ensure_ascii=True),flush=True)
    report['success_keys'] = [row['chart_key'] for row in report['results'] if row['status']=='success']
    report['failed_keys'] = [row['chart_key'] for row in report['results'] if row['status']!='success']
    report['code_sha256'] = {str(path.relative_to(PROJECT)).replace('\\','/'): hashlib.sha256(path.read_bytes()).hexdigest() for path in [Path(__file__), PROJECT/'tools/transcribe_continuous_chart.py']}
    report['site_javascript_sources'] = [{'path': str(path.relative_to(PROJECT)).replace('\\','/'), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'url': 'https://sdvxindex.com/static/js/'+path.name} for path in [QA/'site-main.js', QA/'chart-data.aa16dfdb.chunk.js', QA/'83.bd58592f.chunk.js', QA/'chart-renderer.1af22834.chunk.js']]
    report['site_javascript_sources'][0]['url'] = 'https://sdvxindex.com/static/js/main.75d47880.js'
    report['upstream_discovery'] = {'url_rule': 'The getViewerChartAssetUrls function in chart-data.aa16dfdb.chunk.js derives <chart basename>.render.json from the catalog imagePath; the supporting manifest records each exact resulting URL and SHA256.', 'render_schema': 'format=sdvx-chart-render, version=1; resolution; timing.signatures/bpms/end; eight native note tracks; originalLasers; controllers and scripts. These are preserved as separate supporting evidence, not copied over the raster event arrays.', 'pixel_model': 'The same chart-data chunk p()/f() functions define the quantized 48-tick raster-spacing map used for cross-checks. Native BPM fractional values are retained; PNG note boundaries are compared at the renderer quantization, with exact touching source holds united only for raster-body comparison.', 'future_work': 'Structured native events may support a separately verified image-free ingestion path; this repair changes only seven failed calibrations.'}
    save(QA/'repair-report.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['inspect', 'regression', 'repair'])
    args = parser.parse_args()
    if args.mode == 'inspect':
        inspect()
    elif args.mode == 'regression':
        print(json.dumps(regression(),ensure_ascii=True),flush=True)
    else:
        repair()


if __name__ == '__main__':
    main()
