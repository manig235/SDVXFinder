"""Resume the 36 appended level-20 charts under a separate, single-process lock."""
import json
import os
from time import perf_counter
import traceback

from build_corpus import (CORPUS, acquire_lock, existing_success, now, process_chart,
                          read, release_lock, save, sha256, status_path)


def main():
    manifest_path = CORPUS / 'manifest-level20.json'
    candidates = read(manifest_path)['charts']
    if len(candidates) != 36 or any(row['integer_level'] != 20 for row in candidates):
        raise ValueError('Level-20 manifest must contain exactly 36 level-20 charts')
    lock = acquire_lock(CORPUS / 'level20.lock', 'level20')
    started = perf_counter()
    summary_path = CORPUS / 'status/level20-summary.json'
    summary = {'schema_version': '1.0', 'runner': 'level20', 'pid': os.getpid(),
        'started_at_kst': now(), 'manifest_sha256': sha256(manifest_path), 'total': 36,
        'skipped_success': 0, 'attempted': 0, 'success': 0, 'failed': 0,
        'failed_keys': [], 'status': 'running'}
    try:
        save(summary_path, summary)
        for candidate in candidates:
            if existing_success(candidate):
                summary['skipped_success'] += 1
                save(summary_path, summary)
                continue
            summary.update({'current_chart_key': candidate['chart_key'], 'updated_at_kst': now()})
            save(summary_path, summary)
            try:
                result = process_chart(candidate)
            except Exception:
                result = {'chart_key': candidate['chart_key'], 'shard': candidate['shard'],
                    'status': 'failed', 'stage': 'level20_setup', 'finished_at_kst': now(),
                    'error': traceback.format_exc()}
                save(status_path(candidate), result)
            summary['attempted'] += 1
            summary[result['status']] += 1
            if result['status'] == 'failed':
                summary['failed_keys'].append(candidate['chart_key'])
            summary.update({'elapsed_seconds': round(perf_counter()-started, 3), 'updated_at_kst': now()})
            save(summary_path, summary)
            print(json.dumps({'runner': 'level20', 'chart_key': candidate['chart_key'],
                'status': result['status'], 'completed': summary['attempted']+summary['skipped_success'],
                'total': 36, 'failed': summary['failed']}, ensure_ascii=True), flush=True)
        summary['status'] = 'complete_with_failures' if summary['failed'] else 'complete'
    except Exception:
        summary.update({'status': 'runner_failed', 'error': traceback.format_exc()})
        raise
    finally:
        summary.update({'finished_at_kst': now(), 'elapsed_seconds': round(perf_counter()-started, 3)})
        summary.pop('current_chart_key', None)
        save(summary_path, summary)
        release_lock(lock)
    print(json.dumps(summary, ensure_ascii=True), flush=True)
    return 1 if summary['failed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
