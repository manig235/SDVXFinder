"""Atomically append level 20 while preserving every frozen 17..19 record."""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re

from benchmark_random_charts import LABELS
from build_chart_db import validate_chart
from chart_metrics import measure_metrics
from build_corpus import CORPUS, PROJECT, atomic_bytes, now, read, save


def relative(path):
    return path.relative_to(PROJECT).as_posix()


def check_unique(entries, expected):
    if len(entries) != expected or len({row['chart_key'] for row in entries}) != expected:
        raise ValueError('Unexpected or duplicate chart count: ' + str(len(entries)))
    if len({row['source_url'].rstrip('/') for row in entries}) != expected:
        raise ValueError('Duplicate source chart URL')
    if any(row['shard'] not in range(3) for row in entries):
        raise ValueError('Invalid shard allocation')


def main():
    manifest_path = CORPUS / 'manifest.json'
    before_bytes = manifest_path.read_bytes()
    before = json.loads(before_bytes)
    if before.get('revision') == 2:
        check_unique(before['charts'], 1922)
        print(json.dumps({'status': 'already_extended', 'total_charts': 1922}, ensure_ascii=True))
        return
    check_unique(before['charts'], 1886)
    if any(row['integer_level'] not in (17, 18, 19) for row in before['charts']):
        raise ValueError('Unexpected original level scope')
    catalog_bytes = (CORPUS / 'catalog-source.json').read_bytes()
    if hashlib.sha256(catalog_bytes).hexdigest() != before['catalog_sha256']:
        raise ValueError('Frozen catalog SHA256 changed')
    catalog = json.loads(catalog_bytes)
    existing = {}
    for path in (PROJECT / 'samples').glob('*/full/chart-full.json'):
        chart = read(path)
        existing.setdefault(chart.get('source_url', '').rstrip('/'), []).append((path, chart))
    entries, reused, rejected, reuse_markers = [], [], [], []
    for song in catalog:
        for diff in song['difficulties']:
            if math.floor(float(diff['level'])) != 20:
                continue
            match = re.search(r'_([1-6])[a-z]_cmod_rendered\.png$', diff['imagePath'])
            if not match:
                raise ValueError('Unknown chart identifier: ' + diff['imagePath'])
            label = LABELS.get(diff['type'], diff['type'].upper())
            key = f"{song['songid']}-{label.lower()}"
            url = f"https://sdvxindex.com/s/{int(song['songid'])}/{match[1]}/"
            root = CORPUS / 'charts' / key
            reused_chart = None
            for path, chart in existing.get(url.rstrip('/'), []):
                try:
                    sample = path.parent.parent
                    if not (sample / 'validation.json').is_file() or not (sample / 'metrics.json').is_file():
                        raise ValueError('Missing existing validation or metrics')
                    metrics = measure_metrics(chart)
                    errors = validate_chart(chart, metrics)
                    if errors:
                        raise ValueError('Time/schema/partition errors: ' + str(errors[:3]))
                    if len(chart['chips']) != int(diff['chip_count']):
                        raise ValueError('Chip count differs from catalog')
                    if chart['difficulty'] != label:
                        raise ValueError('Difficulty differs from catalog')
                    validation = read(sample / 'validation.json')
                    if validation.get('structural_errors') or validation.get('chip_count_matches_source') is False:
                        raise ValueError('Original validation failed')
                    root, reused_chart = sample, chart
                    break
                except Exception as exc:
                    rejected.append({'chart_key': key, 'path': relative(path), 'reason': str(exc)})
            entry = {'chart_key': key, 'songid': song['songid'], 'title': song['title'],
                'artist': song['artist'], 'type': diff['type'], 'difficulty': label,
                'level': diff['level'], 'integer_level': 20, 'source_url': url,
                'metadata_url': f"https://sdvxindex.com/song-data/{song['songid']}xa.json",
                'sample_dir': relative(root), 'chart_json': relative(root / 'full/chart-full.json'),
                'validation_json': relative(root / 'validation.json'),
                'metrics_json': relative(root / 'metrics.json'),
                'source_reported_counts': {k: int(diff[k]) for k in
                    ['chip_count', 'hold_count', 'tsumami_count', 'max_chain']}}
            entries.append(entry)
            if reused_chart is not None:
                reused.append(key)
                reuse_markers.append((entry, {'chart_key': key, 'status': 'success',
                    'origin': 'reused_existing_checked_transcription',
                    'chart_sha256': hashlib.sha256((root / 'full/chart-full.json').read_bytes()).hexdigest(),
                    'chart_json': entry['chart_json'], 'validation_json': entry['validation_json'],
                    'metrics_json': entry['metrics_json'], 'source_chip_count_matches': True,
                    'review_status': reused_chart.get('review_status', 'pending_user')}))
    entries.sort(key=lambda row: (row['songid'], row['type']))
    for index, entry in enumerate(entries, len(before['charts'])):
        entry['shard'] = index % 3
    check_unique(entries, 36)
    combined = before['charts'] + entries
    check_unique(combined, 1922)
    if combined[:1886] != before['charts']:
        raise ValueError('Original chart paths or shards changed')
    backup = CORPUS / 'manifest-17-19.json'
    if backup.exists():
        if backup.read_bytes() != before_bytes:
            raise ValueError('Original manifest backup already exists with different contents')
    else:
        atomic_bytes(backup, before_bytes)
    extended = {**before, 'revision': 2, 'updated_at_kst': now(),
        'scope': 'all chart difficulties with floor(source level) in [17,18,19,20]',
        'total_charts': 1922,
        'counts_by_level': {str(level): sum(e['integer_level'] == level for e in combined)
                            for level in (17, 18, 19, 20)},
        'reused_existing': before.get('reused_existing', []) + reused,
        'existing_reuse_rejected': before.get('existing_reuse_rejected', []) + rejected,
        'revision_history': [{'revision': 1, 'manifest': 'corpus/manifest-17-19.json',
            'sha256': hashlib.sha256(before_bytes).hexdigest(), 'total_charts': 1886},
            {'revision': 2, 'added_level': 20, 'added_charts': 36, 'updated_at_kst': now()}],
        'charts': combined}
    for entry, marker in reuse_markers:
        save(CORPUS / 'status' / (entry['chart_key'] + '.json'), marker)
    save(CORPUS / 'manifest-level20.json', {**extended, 'scope': 'floor(source level) == 20',
        'total_charts': 36, 'counts_by_level': {'20': 36}, 'reused_existing': reused,
        'existing_reuse_rejected': rejected, 'charts': entries})
    save(manifest_path, extended)
    after = read(manifest_path)
    check_unique(after['charts'], 1922)
    assert after['charts'][:1886] == before['charts']
    print(json.dumps({'status': 'extended', 'total_charts': 1922,
        'counts_by_level': extended['counts_by_level'], 'level20_reused': reused,
        'level20_pending': 36-len(reused), 'level20_reuse_rejected': rejected,
        'original_entries_unchanged': True}, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    main()
