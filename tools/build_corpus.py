"""Resume the frozen SDVX corpus in independent, sequential worker shards.

Usage: python tools/build_corpus.py worker --shard 0
The coordinator owns corpus/manifest.json. This worker never mutates samples/.
Success requires the audited transcriber's assertions, measured features, and an
atomic status marker that identifies the resulting chart by SHA256.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import random
import sys
from time import perf_counter, sleep
import traceback
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
CORPUS = PROJECT / 'corpus'
NAMES = {'lane.png', 'holds_normal.png', 'buttons_normal.png', 'text_normal.png',
         'laser_left_normal.png', 'laser_right_normal.png',
         'laser_left_icon_normal.png', 'laser_right_icon_normal.png'}
USER_AGENT = 'SDVXHelperCorpus/1.0 (public raster transcription; resumable)'


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp-' + str(os.getpid()))
    try:
        temporary.write_bytes(data)
        # Windows readers and virus scanners can briefly deny replacement even
        # when they immediately release the target; preserve atomic publication.
        for attempt in range(8):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                sleep(.02 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def save(path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def acquire_lock(path, shard):
    """An OS lock is automatically released even when the worker is killed."""
    handle = path.open('a+b')
    try:
        if handle.seek(0, 2) == 0:
            handle.write(b'\n')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({'pid': os.getpid(), 'started_at_kst': now(), 'shard': shard}).encode('utf-8'))
        handle.flush()
        return handle
    except Exception:
        handle.close()
        raise RuntimeError('Another worker already holds shard ' + str(shard)) from None


def release_lock(handle):
    handle.seek(0)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    handle.close()


def project_path(value):
    path = (PROJECT / value).resolve()
    if not path.is_relative_to(PROJECT):
        raise ValueError('Manifest path escapes the project: ' + str(value))
    return path


def chart_root(candidate):
    root = project_path(candidate['sample_dir'])
    if not root.is_relative_to(CORPUS / 'charts'):
        raise ValueError('Worker may write only corpus/charts; existing samples require a valid success marker')
    for field, fallback in [('chart_json', root / 'full/chart-full.json'),
                            ('validation_json', root / 'validation.json'),
                            ('metrics_json', root / 'metrics.json')]:
        path = project_path(candidate[field]) if candidate.get(field) else fallback
        if not path.is_relative_to(root):
            raise ValueError(field + ' must stay inside its chart directory')
    return root


def status_path(candidate):
    key = candidate['chart_key']
    if not key or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in key):
        raise ValueError('Unsafe chart_key')
    return CORPUS / 'status' / (key + '.json')


def existing_success(candidate):
    try:
        status = read(status_path(candidate))
        chart = project_path(candidate['chart_json'])
        return status.get('status') == 'success' and chart.is_file() and status.get('chart_sha256') == sha256(chart)
    except (OSError, ValueError, KeyError):
        return False


def retry_after_seconds(headers):
    raw = headers.get('Retry-After') if headers else None
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            due = parsedate_to_datetime(raw)
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            return max(0.0, (due - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 0.0


def fetch(url, attempts=4):
    last_error = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers={
                'User-Agent': USER_AGENT, 'Referer': 'https://sdvxindex.com/'})
            with urllib.request.urlopen(request, timeout=45) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code not in (408, 425, 429, 500, 502, 503, 504) or attempt + 1 == attempts:
                raise
            delay = max(retry_after_seconds(error.headers), 2 ** attempt + random.uniform(0, .4))
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
            last_error = error
            if attempt + 1 == attempts:
                raise
            delay = 2 ** attempt + random.uniform(0, .4)
        sleep(delay)
    raise RuntimeError('Fetch failed') from last_error


def checked_image(path):
    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image:
        return list(image.size)


def collect(candidate, root):
    source = root / 'source'
    source.mkdir(parents=True, exist_ok=True)
    (root / 'full').mkdir(exist_ok=True)
    metadata_url = 'https://sdvxindex.com/song-data/' + str(candidate['songid']) + 'xa.json'
    metadata_path = source / 'song-source.json'
    try:
        meta = read(metadata_path)
        if not isinstance(meta.get('difficulties'), list):
            raise ValueError('Invalid cached metadata')
        metadata_cached = True
    except (OSError, ValueError, AttributeError):
        raw = fetch(metadata_url)
        meta = json.loads(raw)
        if not isinstance(meta.get('difficulties'), list):
            raise ValueError('Invalid metadata response')
        atomic_bytes(metadata_path, raw)
        metadata_cached = False
    difficulty = next(d for d in meta['difficulties'] if d['type'] == candidate['type'])
    import math
    if math.floor(float(difficulty['level'])) != candidate['integer_level']:
        raise ValueError('Frozen catalog and detail metadata level strata differ')
    urls = [url for url in difficulty['xlChartLayers']['horizontal']['sources']
            if urllib.parse.urlsplit(url).path.rsplit('/', 1)[-1] in NAMES]
    if len(urls) != len(NAMES) or {urllib.parse.urlsplit(u).path.rsplit('/', 1)[-1] for u in urls} != NAMES:
        raise ValueError('Missing or duplicated normal source layers')
    try:
        cached = {row['file']: row for row in read(source / 'manifest.json')['files']}
    except (OSError, ValueError, KeyError, TypeError):
        cached = {}

    def download(url):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc != 'sdvxindexasset.com' or not parsed.path.startswith('/img/'):
            raise ValueError('Unexpected image origin: ' + url)
        name = parsed.path.rsplit('/', 1)[-1]
        path = source / name
        prior = cached.get(name, {})
        cache_path = source / 'download-cache' / (name + '.json')
        if not prior:
            try:
                prior = read(cache_path)
            except (OSError, ValueError):
                prior = {}
        if (prior.get('url') == url and path.is_file() and path.stat().st_size == prior.get('bytes')
                and sha256(path) == prior.get('sha256')):
            size = checked_image(path)
            return {**prior, 'size': size, 'cache_reused': True}
        data = fetch(url)
        atomic_bytes(path, data)
        size = checked_image(path)
        row = {'file': name, 'url': url, 'bytes': len(data), 'size': size,
               'sha256': hashlib.sha256(data).hexdigest(), 'cache_reused': False}
        save(cache_path, row)
        return row

    with ThreadPoolExecutor(max_workers=2) as pool:
        files = sorted(pool.map(download, urls), key=lambda row: row['file'])
    if len({tuple(row['size']) for row in files}) != 1:
        raise ValueError('Source layers have different image dimensions')
    save(source / 'manifest.json', {'retrieved_at_kst': now(), 'metadata_url': metadata_url,
        'metadata_sha256': sha256(metadata_path), 'metadata_cache_reused': metadata_cached,
        'chart_url': candidate['source_url'], 'files': files,
        'representation': 'normal layers; site simplified layers are a separate pipeline'})
    song = {'schema_version': '1.0', 'id': candidate['chart_key'], 'title': meta['title'],
        'artist': meta['artist'], 'difficulty': candidate['difficulty'],
        'difficulty_type': candidate['type'], 'level': difficulty['level'],
        'integer_part_of_source_level': candidate['integer_level'], 'bpm': meta['bpm'],
        'source_url': candidate['source_url'], 'metadata_url': metadata_url,
        'retrieved_date': now()[:10], 'review_status': 'pending_user',
        'source_reported_counts': {key: int(difficulty[key]) for key in
                                  ['chip_count', 'hold_count', 'tsumami_count', 'max_chain']},
        'count_semantics': 'hold_count and tsumami_count are chain contributions, not physical objects.'}
    save(root / 'song.json', song)
    return {'source_bytes': sum(row['bytes'] for row in files) + metadata_path.stat().st_size,
            'cached_images': sum(row['cache_reused'] for row in files),
            'metadata_cache_reused': metadata_cached}


def process_chart(candidate):
    import transcribe_continuous_chart as pipeline
    from chart_metrics import measure_metrics

    started = perf_counter()
    root = chart_root(candidate)
    root.mkdir(parents=True, exist_ok=True)
    base = {'schema_version': '1.0', 'chart_key': candidate['chart_key'], 'shard': candidate['shard'],
            'source_url': candidate['source_url'], 'started_at_kst': now(),
            'review_status': 'pending_user', 'difficulty_prediction_validated': False}
    timings = {}
    current_stage = 'collection'
    save(status_path(candidate), {**base, 'status': 'running', 'stage': current_stage})
    try:
        collection_start = perf_counter()
        collection = collect(candidate, root)
        timings['collection_seconds'] = round(perf_counter() - collection_start, 6)
        current_stage = 'transcription'
        save(status_path(candidate), {**base, 'status': 'running', 'stage': current_stage,
                                      'timings': timings, 'collection': collection})
        analysis_start = perf_counter()
        with (root / 'analysis.log').open('w', encoding='utf-8') as log:
            with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                chart = pipeline.transcribe(candidate['chart_key'], timings=timings, root_override=root)
        current_stage = 'feature_extraction'
        feature_start = perf_counter()
        metrics = measure_metrics(chart)
        save(project_path(candidate['metrics_json']), metrics)
        timings['feature_extraction_seconds'] = round(perf_counter() - feature_start, 6)
        timings['analysis_seconds'] = round(perf_counter() - analysis_start, 6)
        timings['elapsed_seconds'] = round(perf_counter() - started, 6)
        chart_path = project_path(candidate['chart_json'])
        validation_path = project_path(candidate['validation_json'])
        if not chart_path.is_file() or not validation_path.is_file():
            raise ValueError('Expected chart or validation output is missing')
        validation = read(validation_path)
        if validation['structural_errors'] or not validation['chip_count_matches_source']:
            raise ValueError('Final validation failed')
        result = {**base, 'status': 'success', 'finished_at_kst': now(),
            'chart_json': candidate['chart_json'], 'validation_json': candidate['validation_json'],
            'metrics_json': candidate['metrics_json'], 'chart_sha256': sha256(chart_path),
            'validation_sha256': sha256(validation_path),
            'metrics_sha256': sha256(project_path(candidate['metrics_json'])),
            'timings': timings, 'collection': collection, 'summary': chart['summary'],
            'quality': {'human_review': 'pending', 'knob_issue_counts': validation['knobs']['issues_by_kind']}}
        save(status_path(candidate), result)
        return result
    except Exception:
        error = traceback.format_exc()
        atomic_bytes(root / 'error.log', error.encode('utf-8'))
        result = {**base, 'status': 'failed', 'stage': current_stage, 'finished_at_kst': now(),
                  'timings': timings, 'elapsed_seconds': round(perf_counter() - started, 6),
                  'error': error, 'error_log': str((root / 'error.log').relative_to(PROJECT)).replace('\\', '/')}
        save(status_path(candidate), result)
        return result


def worker(args):
    manifest = read(args.manifest)
    candidates = [row for row in manifest['charts'] if row['shard'] == args.shard]
    if not candidates:
        raise ValueError('Manifest contains no charts for shard ' + str(args.shard))
    CORPUS.mkdir(exist_ok=True)
    lock = CORPUS / ('worker-' + str(args.shard) + '.lock')
    lock_handle = acquire_lock(lock, args.shard)
    summary = {'schema_version': '1.0', 'shard': args.shard, 'pid': os.getpid(),
        'started_at_kst': now(), 'manifest_sha256': sha256(args.manifest),
        'total': len(candidates), 'skipped_success': 0, 'attempted': 0, 'success': 0,
        'failed': 0, 'failed_keys': [], 'status': 'running'}
    summary_path = CORPUS / 'status' / ('shard-' + str(args.shard) + '.json')
    started = perf_counter()
    try:
        save(summary_path, summary)
        for candidate in candidates:
            if existing_success(candidate):
                summary['skipped_success'] += 1
                continue
            if args.limit is not None and summary['attempted'] >= args.limit:
                summary['status'] = 'limited'
                break
            summary['current_chart_key'] = candidate['chart_key']
            summary['updated_at_kst'] = now()
            save(summary_path, summary)
            try:
                result = process_chart(candidate)
            except Exception:
                # Path ownership failures must not write inside existing samples.
                result = {'schema_version': '1.0', 'chart_key': candidate['chart_key'],
                    'shard': args.shard, 'status': 'failed', 'stage': 'worker_setup',
                    'finished_at_kst': now(), 'error': traceback.format_exc()}
                save(status_path(candidate), result)
            summary['attempted'] += 1
            summary[result['status']] += 1
            if result['status'] == 'failed':
                summary['failed_keys'].append(candidate['chart_key'])
            summary['elapsed_seconds'] = round(perf_counter() - started, 6)
            summary['updated_at_kst'] = now()
            save(summary_path, summary)
            print(json.dumps({'shard': args.shard, 'chart_key': candidate['chart_key'],
                'status': result['status'], 'completed': summary['attempted'] + summary['skipped_success'],
                'total': summary['total'], 'success': summary['success'], 'failed': summary['failed']},
                ensure_ascii=True), flush=True)
        else:
            summary['status'] = 'complete_with_failures' if summary['failed'] else 'complete'
    finally:
        summary['elapsed_seconds'] = round(perf_counter() - started, 6)
        summary['finished_at_kst'] = now()
        summary.pop('current_chart_key', None)
        save(summary_path, summary)
        # The metadata file stays for diagnostics; the OS lock is what matters.
        release_lock(lock_handle)
    print(json.dumps(summary, ensure_ascii=True), flush=True)
    return 1 if summary['failed'] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='command', required=True)
    command = subcommands.add_parser('worker', help='process one frozen, independent shard')
    command.add_argument('--shard', type=int, choices=range(3), required=True)
    command.add_argument('--manifest', type=Path, default=CORPUS / 'manifest.json')
    command.add_argument('--limit', type=int, help='smoke test: attempt at most this many unfinished charts')
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive')
    return worker(args)


if __name__ == '__main__':
    sys.exit(main())
