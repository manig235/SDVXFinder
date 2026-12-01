"""Repair the full-corpus calibration failures using the existing audited fallback.

Collect per-difficulty supporting render JSON, then require all retained raster
boundaries, grid lines and readable labels to agree through the established
calibrator. No extractor assertions are changed. Successful charts are skipped.
"""
from contextlib import ExitStack
import hashlib
import json
import re
from time import perf_counter

from build_corpus import (CORPUS, PROJECT, acquire_lock, atomic_bytes, existing_success,
                          fetch, now, process_chart, read, release_lock, save, sha256)
from verify_corpus import validate_manifest, validate_success

QA = CORPUS / 'qa' / 'all-levels-calibration-repair'
SUPPORT = CORPUS / 'qa' / 'calibration-repair'


def main():
    QA.mkdir(parents=True, exist_ok=True)
    target_path = QA / 'targets.json'
    if not target_path.exists():
        targets = []
        for row in read(CORPUS / 'manifest.json')['charts']:
            marker_path = CORPUS / 'status' / (row['chart_key'] + '.json')
            if marker_path.exists():
                marker = read(marker_path)
                if marker.get('status') == 'failed' and '_calibrate_raster' in marker.get('error', ''):
                    targets.append(row)
        save(target_path, {'created_at_kst': now(), 'charts': targets})
    targets = read(target_path)['charts']
    audit, paths = validate_manifest({'charts': targets, 'total_charts': len(targets)})
    if audit.error_count:
        raise ValueError(audit.errors)
    report = {'started_at_kst': now(), 'scope': 'Only frozen failed calibrations; existing audited native-timing fallback',
              'target_count': len(targets), 'results': [], 'assertions_unchanged': True}
    with ExitStack() as stack:
        for name in ('worker-0.lock', 'worker-1.lock', 'worker-2.lock', 'calibration-support.lock'):
            handle = acquire_lock(CORPUS / name, 'all_levels_calibration_repair')
            stack.callback(release_lock, handle)
        support_path = SUPPORT / 'render-source-manifest.json'
        before_support = support_path.read_bytes()
        backup = QA / 'render-source-manifest.before.json'
        if not backup.exists():
            atomic_bytes(backup, before_support)
        support_rows = json.loads(before_support)
        by_key = {row['chart_key']: row for row in support_rows}
        for candidate in targets:
            key = candidate['chart_key']
            root = PROJECT / candidate['sample_dir']
            prior = QA / key
            prior.mkdir(exist_ok=True)
            for name, source in [('prior-status.json', CORPUS / 'status' / (key + '.json')),
                                 ('prior-error.log', root / 'error.log')]:
                if source.exists() and not (prior / name).exists():
                    atomic_bytes(prior / name, source.read_bytes())
            metadata = read(root / 'source/song-source.json')
            difficulty = next(d for d in metadata['difficulties'] if d['type'] == candidate['type'])
            image = difficulty['imagePath']
            if not image.startswith('/img/') or not image.endswith('_cmod_rendered.png'):
                raise ValueError('Unexpected supporting source path: ' + image)
            url = 'https://sdvxindexasset.com' + re.sub(r'_cmod_rendered\.png$', '.render.json', image)
            render_path = SUPPORT / key / 'render-source.json'
            if key in by_key:
                record = by_key[key]
                if record['url'] != url or sha256(render_path) != record['sha256']:
                    raise ValueError('Cached support identity/hash differs: ' + key)
            else:
                raw = fetch(url)
                native = json.loads(raw)
                if native.get('format') != 'sdvx-chart-render' or native.get('version') != 1:
                    raise ValueError('Unexpected render schema: ' + key)
                atomic_bytes(render_path, raw)
                record = {'chart_key': key, 'url': url, 'sha256': hashlib.sha256(raw).hexdigest(),
                    'bytes': len(raw), 'keys': list(native), 'retrieved_at_kst': now()}
                support_rows.append(record)
                by_key[key] = record
                save(support_path, support_rows)
            print(json.dumps({'chart_key': key, 'support': 'ready'}), flush=True)
        for candidate in targets:
            key = candidate['chart_key']
            root = PROJECT / candidate['sample_dir']
            sources = sorted((root / 'source').glob('*.png')) + [root / 'source/song-source.json']
            before = {path.relative_to(PROJECT).as_posix(): sha256(path) for path in sources}
            started = perf_counter()
            if existing_success(candidate):
                result = read(CORPUS / 'status' / (key + '.json'))
            else:
                result = process_chart(candidate)
            after = {path.relative_to(PROJECT).as_posix(): sha256(path) for path in sources}
            if before != after:
                raise ValueError('Retained raster/metadata changed: ' + key)
            row = {'chart_key': key, 'status': result['status'], 'elapsed_seconds': round(perf_counter()-started, 3),
                'source_files_unchanged': True, 'source_sha256': before,
                'supporting_source': by_key[key]}
            if result['status'] == 'success':
                verification = validate_success(candidate, paths[key], result, True, True)
                row['independent_verification'] = verification
                if verification['verification_status'] != 'verified':
                    raise ValueError(verification)
            else:
                row['error'] = result.get('error')
            report['results'].append(row)
            save(QA / 'repair-report.json', report)
            print(json.dumps({'chart_key': key, 'status': row['status'],
                'source_files_unchanged': True, 'verified': row.get('independent_verification', {}).get('verification_status'),
                'error_tail': row.get('error', '')[-600:]}, ensure_ascii=True), flush=True)
        report.update({'finished_at_kst': now(),
            'repaired': sum(row['status'] == 'success' for row in report['results']),
            'remaining_keys': [row['chart_key'] for row in report['results'] if row['status'] != 'success']})
        save(QA / 'repair-report.json', report)
        return 1 if report['remaining_keys'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
