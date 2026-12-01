"""Freeze all integer-level 17..20 charts and reuse checked existing transcriptions."""
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import re

from benchmark_random_charts import LABELS
from build_chart_db import validate_chart
from chart_metrics import measure_metrics

PROJECT = Path(__file__).resolve().parents[1]
CORPUS = PROJECT / 'corpus'
CATALOG = PROJECT / 'benchmarks/2026-10-24-random-18-19/catalog-source.json'


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def relative(path):
    return str(path.relative_to(PROJECT)).replace('\\', '/')


def main():
    CORPUS.mkdir(exist_ok=True)
    (CORPUS / 'status').mkdir(exist_ok=True)
    if (CORPUS / 'manifest.json').exists():
        raise SystemExit('Manifest already frozen; use tools/build_corpus.py to resume it.')
    raw = CATALOG.read_bytes()
    catalog = json.loads(raw)
    existing = {}
    for path in (PROJECT / 'samples').glob('*/full/chart-full.json'):
        chart = read(path)
        existing.setdefault(chart.get('source_url', '').rstrip('/'), []).append((path, chart))
    entries, reused, rejected = [], [], []
    seen = set()
    for song in catalog:
        for diff in song['difficulties']:
            level = math.floor(float(diff['level']))
            if level not in (17, 18, 19, 20):
                continue
            match = re.search(r'_([1-6])[a-z]_cmod_rendered\.png$', diff['imagePath'])
            if not match:
                raise ValueError(diff['imagePath'])
            label = LABELS.get(diff['type'], diff['type'].upper())
            key = f"{song['songid']}-{label.lower()}"
            if key in seen:
                raise ValueError('Duplicate chart key: ' + key)
            seen.add(key)
            url = f"https://sdvxindex.com/s/{int(song['songid'])}/{match[1]}/"
            root = CORPUS / 'charts' / key
            reuse = None
            for path, chart in existing.get(url.rstrip('/'), []):
                try:
                    sample_root = path.parent.parent
                    if not (sample_root / 'validation.json').is_file():
                        raise ValueError('Missing original validation')
                    metrics = measure_metrics(chart)
                    errors = validate_chart(chart, metrics)
                    if errors:
                        raise ValueError('Time/schema/partition errors: ' + str(errors[:3]))
                    if len(chart['chips']) != int(diff['chip_count']):
                        raise ValueError('Chip count differs from catalog')
                    if chart['difficulty'] != label:
                        raise ValueError('Difficulty differs from catalog')
                    if not (sample_root / 'metrics.json').is_file():
                        raise ValueError('Missing existing metrics')
                    reuse = (sample_root, chart)
                    root = sample_root
                    break
                except Exception as error:
                    rejected.append({'chart_key': key, 'path': relative(path), 'reason': str(error)})
            entry = {'chart_key': key, 'songid': song['songid'], 'title': song['title'],
                'artist': song['artist'], 'type': diff['type'], 'difficulty': label,
                'level': diff['level'], 'integer_level': level, 'source_url': url,
                'metadata_url': f"https://sdvxindex.com/song-data/{song['songid']}xa.json",
                'sample_dir': relative(root), 'chart_json': relative(root / 'full/chart-full.json'),
                'validation_json': relative(root / 'validation.json'),
                'metrics_json': relative(root / 'metrics.json'),
                'source_reported_counts': {k: int(diff[k]) for k in ['chip_count', 'hold_count', 'tsumami_count', 'max_chain']}}
            entries.append(entry)
            if reuse:
                reused.append(key)
                save(CORPUS / 'status' / (key + '.json'), {
                    'chart_key': key, 'status': 'success', 'origin': 'reused_existing_checked_transcription',
                    'chart_sha256': hashlib.sha256((root / 'full/chart-full.json').read_bytes()).hexdigest(),
                    'chart_json': entry['chart_json'], 'validation_json': entry['validation_json'],
                    'metrics_json': entry['metrics_json'], 'source_chip_count_matches': True,
                    'review_status': reuse[1].get('review_status', 'pending_user')})
    entries.sort(key=lambda row: (row['integer_level'], row['songid'], row['type']))
    for index, entry in enumerate(entries):
        entry['shard'] = index % 3
    (CORPUS / 'catalog-source.json').write_bytes(raw)
    manifest = {'schema_version': '1.0',
        'created_at_kst': datetime.now(timezone(timedelta(hours=9))).isoformat(),
        'catalog_url': 'https://sdvxindex.com/songsv1.4.7.json',
        'catalog_sha256': hashlib.sha256(raw).hexdigest(),
        'scope': 'all chart difficulties with floor(source level) in [17,18,19,20]',
        'source_level_semantics': 'Unmodified catalog value; integer part selects level stratum.',
        'shard_count': 3, 'total_charts': len(entries),
        'counts_by_level': {str(level): sum(e['integer_level'] == level for e in entries) for level in (17, 18, 19, 20)},
        'reused_existing': reused, 'existing_reuse_rejected': rejected, 'charts': entries}
    save(CORPUS / 'manifest.json', manifest)
    print(json.dumps({k: v for k, v in manifest.items() if k != 'charts'}, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
