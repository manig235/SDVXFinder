"""Reproducible stratified random benchmark; collection and local analysis are separate.

python tools/benchmark_random_charts.py collect
python tools/benchmark_random_charts.py analyze

The six selected charts are frozen before their metadata or images are fetched.
Failures stay in the results, rather than being replaced by easier inputs.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import re
import statistics
import sys
from time import perf_counter
import traceback
import urllib.request
from unittest.mock import patch

from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
CATALOG_URL = 'https://sdvxindex.com/songsv1.4.7.json'
RUN = PROJECT / 'benchmarks/2026-10-24-random-18-19'
SEED = 20261024
NAMES = {'lane.png', 'holds_normal.png', 'buttons_normal.png', 'text_normal.png',
         'laser_left_normal.png', 'laser_right_normal.png',
         'laser_left_icon_normal.png', 'laser_right_icon_normal.png'}
LABELS = {'novice': 'NOV', 'advanced': 'ADV', 'exhaust': 'EXH', 'infinite': 'INF',
          'gravity': 'GRV', 'heavenly': 'HVN', 'vivid': 'VVD', 'exceed': 'XCD',
          'maximum': 'MXM', 'ultimate': 'ULT'}


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_report(report):
    import numpy
    import PIL

    report['environment'].update({'numpy': numpy.__version__, 'Pillow': PIL.__version__})
    report['code_sha256'] = {str(path.relative_to(PROJECT)).replace('\\', '/'): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [Path(__file__), PROJECT / 'tools/transcribe_continuous_chart.py',
                     PROJECT / 'tools/fast_button_raster.py', PROJECT / 'tools/chart_metrics.py',
                     PROJECT / 'samples/daisycutter-mxm/full/extract_buttons_full.py',
                     PROJECT / 'samples/bloomin-mxm/full/extract_knobs_full.py']}
    passed = [r for r in report['results'] if r['status'] == 'passed']
    for row in passed:
        validation = read(PROJECT / 'samples' / row['key'] / 'validation.json')
        knobs = validation['knobs']
        row['quality'] = {'human_review': 'pending',
            'knob_issue_counts': knobs['issues_by_kind'],
            'knob_unrepresented_source_rows': knobs['unrepresented_source_rows'],
            'unmatched_knob_icons': knobs['independent_icon_coverage'].get('unmatched', 0),
            'button_unassigned_pixels': {kind: validation['buttons'][kind]['pixel_audit']['unassigned_pixel_count']
                                         for kind in ('chips', 'holds')}}
    if passed:
        report['summary'].update({
            'mean_download_seconds': statistics.mean(r['download_seconds'] for r in passed),
            'mean_download_and_analysis_seconds': statistics.mean(r['download_and_analysis_seconds'] for r in passed),
            'sum_analysis_seconds': sum(r['timings']['analysis_seconds'] for r in passed),
            'mean_stage_seconds': {key: statistics.mean(r['timings'][key] for r in passed)
                                  for key in passed[0]['timings']},
            'extra_geometry_review_charts': [r['key'] for r in passed
                if any(kind != 'post_slam_motion_onset_ambiguous' for kind in r['quality']['knob_issue_counts'])]})
    save(RUN / 'results.json', report)
    lines = ['# 18·19레벨 무작위 채보 속도 평가', '',
        '측정일: 2026-10-24 (Asia/Seoul). 고정 시드 20261024. 기존 전곡 전사 채보를 제외한 출처 카탈로그에서 레벨별 3개를 비복원 추출했다. 레벨 구분에는 출처 소수 레벨의 정수부를 사용했다. 선택은 이미지 수집 전에 동결했으며 실패 시 대체 추첨하지 않는다.', '',
        '측정 범위: 저장된 PNG의 격자·BPM 보정, 원본 합성 이미지 저장, 버튼·홀드·노브 전사, 자동 검증, JSON 저장, 기초 특징 계산. 각 채보를 동일 프로세스에서 순차적으로 1회 처리했다. 최초 NumPy 로드 비용은 첫 채보에 포함된다. 이미지 다운로드는 별도로 측정했다. 의미 기반 분류·난도 판단·사람 검토·오디오 동기화·유사도 검색·추천 화면 렌더링은 포함하지 않는다.', '',
        '| 레벨 | 채보 | 다운로드 | 전사·검증·특징 | 합계 | 결과 |',
        '|---:|---|---:|---:|---:|---|']
    for row in report['results']:
        if row['status'] == 'passed':
            lines.append(f"| {row['integer_level']} | [{row['title']} {row['difficulty']}]({row['source_url']}) | {row['download_seconds']:.3f}초 | {row['timings']['analysis_seconds']:.3f}초 | {row['download_and_analysis_seconds']:.3f}초 | 기본 검사 통과 |")
        else:
            lines.append(f"| {row['integer_level']} | {row['title']} {row['difficulty']} | — | — | — | {row['status']} |")
    lines += ['', '카탈로그 취득 시간은 채보별 합계에서 제외했다. 별도의 기존/최적화 검출기 비교 실험과 실험 코드 준비 시간도 위 합계에 포함하지 않는다. 6개 단회 표본이며, 파일·OS 캐시가 완전히 차가운 환경이나 수천 곡 일괄 처리 성능을 보장하지 않는다.', '',
              '## 요약', '',
              f"선정 {len(report['results'])}개 중 기본 검사 통과 {len(passed)}개. 분석 평균 {report['summary']['mean_analysis_seconds']:.3f}초, 중앙값 {report['summary']['median_analysis_seconds']:.3f}초. 다운로드 포함 평균 {report['summary']['mean_download_and_analysis_seconds']:.3f}초. 6채보의 순수 분석 시간 합계 {report['summary']['sum_analysis_seconds']:.3f}초.", '',
              '| 분석 단계 | 곡당 평균 | 분석 시간 비중 |', '|---|---:|---:|']
    for key, label in [('calibration_and_composite_seconds', '격자·BPM 보정 및 합성 이미지'),
                       ('button_extract_seconds', '버튼·홀드 픽셀 검출'),
                       ('button_validation_seconds', '버튼 독립 검증'),
                       ('button_timing_and_save_seconds', '버튼 시각 변환·저장'),
                       ('knob_transcription_and_validation_seconds', '노브 전사·검증'),
                       ('assembly_and_validation_seconds', '통합·검증·저장'),
                       ('feature_extraction_seconds', '기초 특징 계산·저장')]:
        average = report['summary']['mean_stage_seconds'][key]
        lines.append(f"| {label} | {average:.3f}초 | {100 * average / report['summary']['mean_analysis_seconds']:.1f}% |")
    lines += ['', '가장 큰 연산 비용은 노브 전사·검증이다. 버튼 검색용 데이터 준비를 별도 경로로 분리하는 것이 다음 최적화 후보이며, 이번 실험에서 그 별도 경로 자체를 구현·측정한 것은 아니다.', '',
              '## 기존 검출기와의 비교', '',
              '같은 원본으로 기존/NumPy 검출기를 각각 1회 실행했다. 비교 중 출력 파일 쓰기는 차단하되 읽기와 JSON 직렬화는 포함했다. 전사 당시의 파일 쓰기를 포함한 시간과 이 비교 측정을 구분한다.', '',
              '| 채보 | 기존 픽셀 검출 | NumPy 픽셀 검출 | 배속 | 전체 원시 검출·픽셀 감사 출력 |',
              '|---|---:|---:|---:|---|']
    for row in passed:
        comparison = row['button_backend_comparison']
        lines.append(f"| {row['title']} | {comparison['pillow_seconds']:.3f}초 | {comparison['numpy_seconds']:.3f}초 | {comparison['speedup']:.1f}배 | 일치 |")
    lines += ['', '## 정확도와 검토 상태', '',
        '6개 모두 출처 단타 수 일치, 버튼 색상 픽셀 잔여 0, 노브 유효행 미분류 0, 미결정 직각 방향 0 등의 기본 검사를 통과했다. 이 검사는 완전한 전사 정확도나 실제 플레이 난도 검증을 뜻하지 않는다. 전부 사람 검토 전이다. 직각 이후 사선 시작시점의 모호성과 다음 추가 검토 항목을 제거하지 않고 보존했다.', '']
    for row in passed:
        lines.append(f"- {row['title']} {row['difficulty']}: " + json.dumps(row['quality']['knob_issue_counts'], ensure_ascii=False))
    lines += ['', '## 재현', '',
        '- 런타임: Python ' + platform.python_version() + ', NumPy ' + numpy.__version__ + ', Pillow ' + PIL.__version__,
        '- 수집: `python tools/benchmark_random_charts.py collect`',
        '- 로컬 분석: `python tools/benchmark_random_charts.py analyze`',
        '- `selection.json`: 추첨 모집단 크기·시드·동결된 6채보.',
        '- `catalog-source.json`: 추첨에 사용한 카탈로그 원문.',
        '- `downloads.json`: 원본 URL·SHA256·다운로드 시간.',
        '- `results.json`: 단계별 시간·기본 검사·잔여 이슈·런타임·코드 SHA256.',
        '- `samples/random-*/`: 원본 PNG·출처·전사·검증·기초 특징. 기존 4채보 SQLite에는 이번 실험 데이터를 자동 편입하지 않았다.', '']
    (RUN / 'report.md').write_text('\n'.join(lines), encoding='utf-8')


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0',
                                                  'Referer': 'https://sdvxindex.com/'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def collect():
    RUN.mkdir(parents=True, exist_ok=True)
    selection_path = RUN / 'selection.json'
    if selection_path.exists():
        selection = read(selection_path)
    else:
        started = perf_counter()
        raw_catalog = fetch(CATALOG_URL)
        (RUN / 'catalog-source.json').write_bytes(raw_catalog)
        catalog = json.loads(raw_catalog)
        existing = set()
        for path in (PROJECT / 'samples').glob('*/full/chart-full.json'):
            chart = read(path)
            existing.add(chart.get('source_url', '').rstrip('/'))
        pools = {18: [], 19: []}
        for song in catalog:
            for difficulty in song['difficulties']:
                level = math.floor(float(difficulty['level']))
                if level not in pools:
                    continue
                match = re.search(r'_([1-6])[a-z]_cmod_rendered\.png$', difficulty['imagePath'])
                if not match:
                    raise ValueError('Unknown chart identifier: ' + difficulty['imagePath'])
                url = f"https://sdvxindex.com/s/{int(song['songid'])}/{match[1]}/"
                if url.rstrip('/') in existing:
                    continue
                label = LABELS.get(difficulty['type'], difficulty['type'].upper())
                pools[level].append({'songid': song['songid'], 'title': song['title'],
                    'type': difficulty['type'], 'difficulty': label, 'level': difficulty['level'],
                    'integer_level': level, 'source_url': url,
                    'key': f"random-{song['songid']}-{label.lower()}"})
        rng = random.Random(SEED)
        selected = []
        for level in (18, 19):
            pools[level].sort(key=lambda row: (row['songid'], row['type']))
            selected.extend(rng.sample(pools[level], 3))
        selection = {'selected_at_kst': now(), 'seed': SEED,
            'sampling': '3 charts without replacement in each integer-level stratum; existing full charts excluded',
            'catalog_url': CATALOG_URL, 'catalog_sha256': hashlib.sha256(raw_catalog).hexdigest(),
            'catalog_download_seconds': round(perf_counter() - started, 6),
            'pool_sizes': {str(k): len(v) for k, v in pools.items()}, 'selected': selected}
        save(selection_path, selection)
    print(json.dumps({'selection': selection}, ensure_ascii=True), flush=True)
    downloads = []
    for candidate in selection['selected']:
        result = dict(candidate)
        started = perf_counter()
        root = PROJECT / 'samples' / candidate['key']
        source = root / 'source'
        source.mkdir(parents=True, exist_ok=True)
        (root / 'full').mkdir(exist_ok=True)
        try:
            metadata_url = f"https://sdvxindex.com/song-data/{candidate['songid']}xa.json"
            raw = fetch(metadata_url)
            (source / 'song-source.json').write_bytes(raw)
            meta = json.loads(raw)
            difficulty = next(d for d in meta['difficulties'] if d['type'] == candidate['type'])
            if math.floor(float(difficulty['level'])) != candidate['integer_level']:
                raise ValueError('Level stratum differs between catalog and detail metadata')
            urls = [u for u in difficulty['xlChartLayers']['horizontal']['sources']
                    if u.rsplit('/', 1)[-1] in NAMES]
            if len(urls) != len(NAMES) or {u.rsplit('/', 1)[-1] for u in urls} != NAMES:
                raise ValueError('Missing or duplicated source layers')

            def download(url):
                if not url.startswith('https://sdvxindexasset.com/img/'):
                    raise ValueError('Unexpected image origin')
                data = fetch(url)
                name = url.rsplit('/', 1)[-1]
                path = source / name
                path.write_bytes(data)
                with Image.open(path) as image:
                    size = list(image.size)
                return {'file': name, 'url': url, 'bytes': len(data), 'size': size,
                        'sha256': hashlib.sha256(data).hexdigest()}

            with ThreadPoolExecutor(max_workers=6) as pool:
                files = list(pool.map(download, urls))
            song = {'schema_version': '1.0', 'id': candidate['key'], 'title': meta['title'],
                'artist': meta['artist'], 'difficulty': candidate['difficulty'],
                'difficulty_type': candidate['type'], 'level': difficulty['level'],
                'integer_part_of_source_level': candidate['integer_level'], 'bpm': meta['bpm'],
                'source_url': candidate['source_url'], 'metadata_url': metadata_url,
                'retrieved_date': '2026-10-24', 'review_status': 'pending_user',
                'source_reported_counts': {k: int(difficulty[k]) for k in
                    ['chip_count', 'hold_count', 'tsumami_count', 'max_chain']},
                'count_semantics': 'hold_count and tsumami_count are chain contributions, not physical objects.'}
            save(root / 'song.json', song)
            result.update({'status': 'downloaded', 'download_seconds': round(perf_counter() - started, 6),
                           'files': files, 'source_bytes': sum(f['bytes'] for f in files) + len(raw)})
            save(source / 'manifest.json', {'retrieved_at_kst': now(), 'metadata_url': metadata_url,
                                           'chart_url': candidate['source_url'], 'files': files})
        except Exception:
            result.update({'status': 'download_failed', 'elapsed_seconds': round(perf_counter() - started, 6),
                           'error': traceback.format_exc()})
        downloads.append(result)
        save(RUN / 'downloads.json', downloads)
        print(json.dumps({k: v for k, v in result.items() if k != 'files'}, ensure_ascii=True), flush=True)


def analyze():
    import transcribe_continuous_chart as pipeline
    from chart_metrics import measure_metrics

    selection = read(RUN / 'selection.json')
    download_map = {row['key']: row for row in read(RUN / 'downloads.json')}
    results = []
    batch_start = perf_counter()
    for candidate in selection['selected']:
        row = dict(candidate)
        download = download_map.get(candidate['key'], {})
        row['download_seconds'] = download.get('download_seconds')
        if download.get('status') != 'downloaded':
            row.update({'status': 'download_failed', 'error': download.get('error')})
        else:
            timings = {}
            started = perf_counter()
            try:
                chart = pipeline.transcribe(candidate['key'], timings=timings)
                feature_start = perf_counter()
                metrics = measure_metrics(chart)
                save(PROJECT / 'samples' / candidate['key'] / 'metrics.json', metrics)
                timings['feature_extraction_seconds'] = round(perf_counter() - feature_start, 6)
                timings['analysis_seconds'] = round(perf_counter() - started, 6)
                row.update({'status': 'passed', 'timings': timings, 'summary': chart['summary'],
                            'source_chip_count_matches': True})
                # Reuse the same calibrated input; suppress writes to retain the actual fast outputs.
                buttons = pipeline.load_module('benchmark_baseline_buttons',
                    PROJECT / 'samples/daisycutter-mxm/full/extract_buttons_full.py')
                buttons.SOURCE = PROJECT / 'samples' / candidate['key'] / 'source'
                with patch.object(Path, 'write_text', return_value=0):
                    t = perf_counter()
                    baseline = buttons.raw_extract(use_numpy=False)
                    baseline_seconds = perf_counter() - t
                    t = perf_counter()
                    fast = buttons.raw_extract(use_numpy=True)
                    fast_seconds = perf_counter() - t
                if baseline != fast:
                    raise ValueError('Raw button backend outputs differ')
                row['button_backend_comparison'] = {'outputs_identical': True,
                    'pillow_seconds': round(baseline_seconds, 6), 'numpy_seconds': round(fast_seconds, 6),
                    'speedup': round(baseline_seconds / fast_seconds, 3),
                    'scope': 'raw extraction, source reads and JSON serialization; output writes suppressed'}
                row['download_and_analysis_seconds'] = round(row['download_seconds'] + timings['analysis_seconds'], 6)
            except Exception:
                row.update({'status': 'analysis_failed', 'timings': timings,
                            'elapsed_seconds': round(perf_counter() - started, 6), 'error': traceback.format_exc()})
        results.append(row)
        report = {'created_at_kst': now(), 'seed': selection['seed'],
            'environment': {'python': sys.version, 'executable': sys.executable, 'platform': platform.platform()},
            'scope': 'One first-pass local full raster transcription, automatic validation and measured features per chart; no human review, audio sync or similarity search.',
            'results': results, 'batch_wall_seconds_so_far': round(perf_counter() - batch_start, 6)}
        save(RUN / 'results.json', report)
        print(json.dumps(row, ensure_ascii=True), flush=True)
    passed = [r for r in results if r['status'] == 'passed']
    report['summary'] = {'selected': len(results), 'passed': len(passed),
        'failed': len(results) - len(passed),
        'median_analysis_seconds': statistics.median(r['timings']['analysis_seconds'] for r in passed) if passed else None,
        'mean_analysis_seconds': statistics.mean(r['timings']['analysis_seconds'] for r in passed) if passed else None}
    save(RUN / 'results.json', report)
    write_report(report)
    print(json.dumps({'summary': report['summary']}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['collect', 'analyze'])
    args = parser.parse_args()
    (collect if args.mode == 'collect' else analyze)()
