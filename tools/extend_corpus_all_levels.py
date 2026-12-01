"""Append all remaining level 1..20 charts from the frozen catalog.

Preview by default; --apply preserves the old manifest and reports before an
atomic append. Existing chart paths, shard assignments and status files stay
unchanged. No network requests or transcription are performed here.
"""
from collections import Counter
from contextlib import ExitStack
import argparse
import hashlib
import json
import math
import re

from benchmark_random_charts import LABELS
from build_corpus import CORPUS, PROJECT, acquire_lock, atomic_bytes, now, read, release_lock, save
from verify_corpus import validate_manifest


def prepare(before, catalog_raw):
    if hashlib.sha256(catalog_raw).hexdigest() != before['catalog_sha256']:
        raise ValueError('Frozen catalog SHA256 changed')
    previous = {row['chart_key']: row for row in before['charts']}
    if len(previous) != len(before['charts']):
        raise ValueError('Duplicate existing chart keys')
    expected, additions = set(), []
    catalog = json.loads(catalog_raw)
    for song in catalog:
        for diff in song['difficulties']:
            level = math.floor(float(diff['level']))
            if level not in range(1, 21):
                raise ValueError('Catalog level outside supported 1..20 scope')
            match = re.search(r'_([1-6])[a-z]_cmod_rendered\.png$', diff['imagePath'])
            if not match:
                raise ValueError('Unknown chart identifier: ' + diff['imagePath'])
            label = LABELS.get(diff['type'], diff['type'].upper())
            key = f"{song['songid']}-{label.lower()}"
            if key in expected:
                raise ValueError('Duplicate catalog chart key: ' + key)
            expected.add(key)
            url = f"https://sdvxindex.com/s/{int(song['songid'])}/{match[1]}/"
            counts = {field: int(diff[field]) for field in
                      ('chip_count', 'hold_count', 'tsumami_count', 'max_chain')}
            if key in previous:
                old = previous[key]
                if (old['source_url'] != url or old['type'] != diff['type']
                        or old['level'] != diff['level'] or old['source_reported_counts'] != counts):
                    raise ValueError('Frozen chart identity changed: ' + key)
                continue
            root = 'corpus/charts/' + key
            additions.append({'chart_key': key, 'songid': song['songid'],
                'title': song['title'], 'artist': song['artist'], 'type': diff['type'],
                'difficulty': label, 'level': diff['level'], 'integer_level': level,
                'source_url': url,
                'metadata_url': f"https://sdvxindex.com/song-data/{song['songid']}xa.json",
                'sample_dir': root, 'chart_json': root + '/full/chart-full.json',
                'validation_json': root + '/validation.json', 'metrics_json': root + '/metrics.json',
                'source_reported_counts': counts})
    if set(previous) - expected:
        raise ValueError('Existing charts absent from frozen catalog')
    additions.sort(key=lambda row: (row['integer_level'], row['songid'], row['type']))
    for index, row in enumerate(additions, len(previous)):
        row['shard'] = index % before['shard_count']
    combined = before['charts'] + additions
    if len(combined) != len(expected):
        raise ValueError('Catalog coverage mismatch')
    result = {**before, 'scope': 'all chart difficulties with floor(source level) in [1..20]',
        'total_charts': len(combined),
        'counts_by_level': {str(level): sum(row['integer_level'] == level for row in combined)
                            for level in range(1, 21)}, 'charts': combined}
    audit, _ = validate_manifest(result)
    if audit.error_count:
        raise ValueError('Invalid extended manifest: ' + json.dumps(audit.errors[:5]))
    assert result['charts'][:len(before['charts'])] == before['charts']
    return result, additions, len(catalog)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with ExitStack() as stack:
        for name in ['supervisor.lock', 'finalizer-all.lock', 'level20.lock',
                     'corpus.merge.lock', 'worker-0.lock', 'worker-1.lock', 'worker-2.lock']:
            handle = acquire_lock(CORPUS / name, 'extend_all_levels')
            stack.callback(release_lock, handle)
        path = CORPUS / 'manifest.json'
        before_raw = path.read_bytes()
        before = json.loads(before_raw)
        result, added, songs = prepare(before, (CORPUS / 'catalog-source.json').read_bytes())
        summary = {'status': 'preview' if not args.apply else 'extended', 'songs': songs,
            'previous_charts': len(before['charts']), 'added_charts': len(added),
            'total_charts': result['total_charts'], 'counts_by_level': result['counts_by_level'],
            'existing_entries_unchanged': True, 'catalog_sha256': before['catalog_sha256']}
        if args.apply and added:
            stamp = now().replace(':', '').replace('+', '_')
            backup = CORPUS / 'history' / ('before-all-levels-' + stamp)
            backup.mkdir(parents=True)
            for name in ['manifest.json', 'progress.json', 'progress-all.json', 'build-summary.json',
                         'build-summary-all.json', 'verification.json', 'build-report.json',
                         'failure-queue.json', 'finalize-retry-state.json', 'catalog.json']:
                source = CORPUS / name
                if source.exists():
                    atomic_bytes(backup / name, source.read_bytes())
            result.update({'revision': before.get('revision', 1) + 1, 'updated_at_kst': now(),
                'expansion': {'added_levels': sorted({row['integer_level'] for row in added}),
                    'added_charts': len(added), 'catalog_song_count': songs,
                    'prior_manifest': (backup / 'manifest.json').relative_to(PROJECT).as_posix(),
                    'prior_manifest_sha256': hashlib.sha256(before_raw).hexdigest()}})
            result['revision_history'] = before.get('revision_history', []) + [{
                'revision': result['revision'], 'added_charts': len(added),
                'scope': 'all levels 1..20', 'updated_at_kst': now(),
                'prior_manifest': result['expansion']['prior_manifest']}]
            if path.read_bytes() != before_raw:
                raise ValueError('Manifest changed during extension')
            save(path, result)
            summary['backup'] = backup.relative_to(PROJECT).as_posix()
            save(CORPUS / 'expansion-all-levels.json', {**summary, 'created_at_kst': now()})
        elif args.apply:
            summary['status'] = 'already_extended'
        print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
