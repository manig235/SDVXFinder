"""Publish consistent final corpus reports after manual repair, merge and audit.

python tools/refresh_corpus_reports.py --audit-only
python tools/refresh_corpus_reports.py --apply --note "All failed charts repaired"

The default is a preview. --apply preserves all previous batch reports under
backup names and never changes or removes the one-pass retry checkpoint.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

from build_corpus import atomic_bytes, now, read, save
from finalize_corpus_build import ByteLock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.database_paths import database_path, sqlite_uri

PROJECT = Path(__file__).resolve().parents[1]
CORPUS = PROJECT / 'corpus'


def digest_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha(path: Path) -> str:
    return digest_bytes(path.read_bytes())


def relative(path: Path) -> str:
    return path.relative_to(PROJECT).as_posix()


def optional_read(path: Path) -> dict[str, Any]:
    return read(path) if path.is_file() else {}


def category(error: str) -> str:
    """Traceback location categories; these are not unverified root causes."""
    if 'calibrate' in error:
        if 'invalid literal for int()' in error:
            return 'calibration_measure_glyph'
        if 'value.isdigit' in error:
            return 'calibration_tempo_glyph'
        if 'StopIteration' in error:
            return 'calibration_coordinate_mapping'
        return 'calibration_other'
    if 'unrepresented_source_rows' in error or 'unresolved_slam_directions' in error:
        return 'knob_coverage_validation'
    return 'other'


def snapshot() -> dict[str, Any]:
    manifest_path = CORPUS / 'manifest.json'
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    entries = manifest['charts']
    if len(entries) != len({entry['chart_key'] for entry in entries}):
        raise ValueError('Duplicate chart keys')
    counts: Counter[str] = Counter()
    levels: dict[str, Counter[str]] = defaultdict(Counter)
    records, marker_fingerprints, unfinished = {}, [], []
    for entry in entries:
        key = entry['chart_key']
        if Path(key).name != key or '/' in key or '\\' in key:
            raise ValueError('Unsafe chart key: ' + key)
        path = CORPUS / 'status' / (key + '.json')
        try:
            marker_raw = path.read_bytes()
            marker = json.loads(marker_raw)
            state = marker.get('status', 'unknown')
            marker_hash = digest_bytes(marker_raw)
        except FileNotFoundError:
            marker, state, marker_hash = {}, 'pending', None
        except (OSError, ValueError) as exc:
            marker, state, marker_hash = {'read_error': str(exc)}, 'unreadable_status', None
        counts[state] += 1
        levels[str(entry['integer_level'])][state] += 1
        records[key] = marker
        marker_fingerprints.append([key, marker_hash])
        if state != 'success':
            error = marker.get('error', '')
            item = {'chart_key': key, 'title': entry['title'], 'integer_level': entry['integer_level'],
                'shard': entry['shard'], 'status': state, 'status_record': marker,
                'traceback_category': category(error),
                'exception_tail': error.strip().splitlines()[-1] if error.strip() else None}
            validation_path = PROJECT / entry['validation_json']
            validation = optional_read(validation_path)
            if validation:
                knobs = validation.get('knobs', {})
                item['saved_validation_evidence'] = {
                    'structural_errors': validation.get('structural_errors'),
                    'chip_count_matches_source': validation.get('chip_count_matches_source'),
                    'knob_unrepresented_source_rows': knobs.get('unrepresented_source_rows'),
                    'unresolved_slam_directions': knobs.get('unresolved_slam_directions'),
                    'knob_issues_by_kind': knobs.get('issues_by_kind')}
            unfinished.append(item)
    return {'manifest': manifest, 'manifest_sha256': digest_bytes(raw),
        'status_snapshot_sha256': digest_bytes(json.dumps(marker_fingerprints, separators=(',', ':')).encode()),
        'total_charts': len(entries), 'counts': dict(counts),
        'counts_by_level': {level: dict(found) for level, found in sorted(levels.items())},
        'recorded_success': counts['success'], 'recorded_incomplete': len(entries)-counts['success'],
        'records': records, 'unfinished': unfinished}


def database_info(expected: dict[str, str], deep: bool) -> dict[str, Any]:
    path = database_path(CORPUS / 'corpus.sqlite')
    if not path.is_file():
        return {'path': 'corpus/corpus.sqlite', 'exists': False, 'matches_current_successes': False}
    con = sqlite3.connect(sqlite_uri(path), uri=True)
    try:
        rows = con.execute('SELECT c.chart_key,p.chart_sha256 FROM charts c '
                           'JOIN corpus_provenance p ON p.chart_id=c.id').fetchall()
        found = dict(rows)
        count = con.execute('SELECT COUNT(*) FROM charts').fetchone()[0]
        info = {'path': 'corpus/corpus.sqlite', 'exists': True, 'bytes': path.stat().st_size,
            'chart_count': count, 'provenance_count': len(rows),
            'matches_current_successes': found == expected and count == len(expected),
            'missing_keys': sorted(set(expected)-set(found)),
            'unexpected_keys': sorted(set(found)-set(expected)),
            'hash_mismatch_keys': sorted(key for key in set(expected) & set(found)
                                         if expected[key] != found[key]),
            'independent_readonly_checks': ['chart count', 'chart key set', 'per-chart provenance SHA256']}
        if deep:
            integrity = con.execute('PRAGMA integrity_check').fetchall()
            foreign_keys = con.execute('PRAGMA foreign_key_check').fetchall()
            info.update({'independent_sqlite_integrity': 'ok' if integrity == [('ok',)] else integrity,
                         'independent_foreign_key_errors': foreign_keys})
        return info
    finally:
        con.close()


def assess(found: dict[str, Any], deep_db: bool) -> dict[str, Any]:
    verification = optional_read(CORPUS / 'verification.json')
    merge = optional_read(CORPUS / 'build-report.json')
    expected_hash = found['manifest_sha256']
    expected = {key: marker.get('chart_sha256') for key, marker in found['records'].items()
                if marker.get('status') == 'success'}
    audit_rows = {row['chart_key']: row for row in verification.get('charts', [])}
    mismatches = []
    for key, marker in found['records'].items():
        row = audit_rows.get(key, {})
        state = marker.get('status', 'pending')
        if row.get('recorded_status') != state:
            mismatches.append({'chart_key': key, 'reason': 'recorded_status_changed_since_verification'})
        elif state == 'success' and (row.get('verification_status') != 'verified'
                                    or row.get('chart_sha256') != marker.get('chart_sha256')):
            mismatches.append({'chart_key': key, 'reason': 'unverified_or_changed_success_hash'})
    summary = verification.get('summary', {})
    verification_fresh = (verification.get('manifest_sha256') == expected_hash
        and summary.get('selected') == found['total_charts'] and not mismatches
        and len(audit_rows) == found['total_charts'])
    db = database_info(expected, deep_db)
    merge_fresh = (merge.get('manifest_sha256') == expected_hash
        and merge.get('included') == found['recorded_success']
        and merge.get('database_bytes') == db.get('bytes')
        and db.get('matches_current_successes') is True)
    source_deep = verification.get('scope', {}).get('deep') is True and verification.get('scope', {}).get('source_hashes_checked') is True
    ready = (verification_fresh and merge_fresh and source_deep
        and verification.get('manifest_error_count') == 0 and summary.get('invalid') == 0
        and merge.get('sqlite_integrity') == 'ok' and not merge.get('foreign_key_errors')
        and not merge.get('excluded'))
    if deep_db:
        ready = ready and db.get('independent_sqlite_integrity') == 'ok' and not db.get('independent_foreign_key_errors')
    complete = (ready and found['recorded_success'] == found['total_charts']
                and summary.get('complete') is True)
    return {'ready_for_publication': bool(ready), 'complete': bool(complete),
        'verification': {'fresh_manifest_and_statuses': verification_fresh,
            'summary': summary, 'manifest_error_count': verification.get('manifest_error_count'),
            'deep_and_source_hashes_checked': source_deep, 'mismatches': mismatches,
            'path': 'corpus/verification.json', 'verified_at_kst': verification.get('verified_at_kst')},
        'database': {**db, 'fresh_manifest_and_statuses': merge_fresh,
            'included': merge.get('included'), 'rejected': merge.get('excluded'),
            'sqlite_integrity': merge.get('sqlite_integrity'),
            'table_counts': merge.get('table_counts')},
        'artifact_hashes': {relative(path): sha(path) for path in
            (CORPUS / 'verification.json', CORPUS / 'build-report.json') if path.is_file()}}


def qa_report(found: dict[str, Any], assessment: dict[str, Any] | None) -> dict[str, Any]:
    report = {'schema_version': '1.0.0', 'captured_at_kst': now(),
        'manifest_sha256': found['manifest_sha256'], 'status_snapshot_sha256': found['status_snapshot_sha256'],
        'counts': found['counts'], 'counts_by_level': found['counts_by_level'],
        'remaining_count': len(found['unfinished']),
        'traceback_categories': dict(Counter(row['traceback_category'] for row in found['unfinished'])),
        'records': found['unfinished'], 'assessment': assessment,
        'human_review_completed': False, 'difficulty_prediction_validated': False,
        'limits': ['Traceback categories describe the failing check, not a confirmed root cause.',
                   'Automatic raster evidence remains pending human review; no checks are relaxed.']}
    folder = CORPUS / 'qa/remaining-failures'
    stamp = datetime.now(timezone(timedelta(hours=9))).strftime('%Y%m%dT%H%M%S%f')
    save(folder / (stamp + '.json'), report)
    save(folder / 'latest.json', report)
    return report


def publish(found: dict[str, Any], assessment: dict[str, Any], note: str,
            evidence: list[str] | None = None) -> dict[str, Any]:
    if not assessment['ready_for_publication']:
        raise ValueError('Fresh full source-hash verification and matching merged DB are required before --apply')
    # Both public reports and the retry checkpoint are preserved byte-for-byte.
    checkpoint = CORPUS / 'finalize-retry-state.json'
    checkpoint_before = checkpoint.read_bytes() if checkpoint.is_file() else None
    previous = optional_read(CORPUS / 'build-summary-all.json')
    previous_queue = optional_read(CORPUS / 'failure-queue.json')
    stamp = datetime.now(timezone(timedelta(hours=9))).strftime('%Y%m%dT%H%M%S%f')
    backups = {}
    for name in ('progress-all.json', 'build-summary-all.json', 'failure-queue.json'):
        path = CORPUS / name
        if path.is_file():
            raw = path.read_bytes()
            backup = path.with_name(path.stem + '.pre-manual-repair-' + stamp + path.suffix)
            atomic_bytes(backup, raw)
            backups[name] = {'path': relative(backup), 'sha256': digest_bytes(raw)}
    # Refuse races with a repair process or a newly published verification.
    fresh = snapshot()
    if fresh['status_snapshot_sha256'] != found['status_snapshot_sha256'] or fresh['manifest_sha256'] != found['manifest_sha256']:
        raise ValueError('Status or manifest changed during publication; no current reports were replaced')
    if any(sha(PROJECT / path) != digest for path, digest in assessment['artifact_hashes'].items()):
        raise ValueError('Merge or verification report changed during publication')
    prior_failed = {row['chart_key'] for row in previous_queue.get('records', [])}
    unfinished = {row['chart_key'] for row in found['unfinished']}
    current_time = now()
    code_paths = ['tools/transcribe_continuous_chart.py', 'tools/build_corpus.py',
                  'tools/fast_button_raster.py', 'tools/chart_metrics.py',
                  'tools/merge_corpus_db.py', 'tools/verify_corpus.py',
                  'tools/refresh_corpus_reports.py',
                  'tools/repair_knob_failures.py',
                  'samples/bloomin-mxm/full/extract_knobs_full.py']
    evidence_rows = []
    measured_stages = {}
    for value in evidence or []:
        path = (PROJECT / value).resolve()
        if not path.is_relative_to(PROJECT) or not path.is_file():
            raise ValueError('Repair evidence must be a saved project file: ' + value)
        evidence_rows.append({'path': relative(path), 'sha256': sha(path)})
        if path.suffix.lower() == '.json':
            document = read(path)
            if isinstance(document, dict) and document.get('kind') == 'manual_repair_finalization':
                measured_stages = document.get('stages', {})
    try:
        elapsed = round((datetime.fromisoformat(current_time)
                         - datetime.fromisoformat(previous['started_at_kst'])).total_seconds(), 3)
    except (KeyError, TypeError, ValueError):
        elapsed = previous.get('elapsed_seconds')
    state = {**previous, 'schema_version': '1.0.0',
        'status': 'complete' if assessment['complete'] else 'finished_with_failures',
        'phase': 'manual_repair', 'pid': os.getpid(), 'updated_at_kst': current_time,
        'elapsed_seconds': elapsed,
        'elapsed_seconds_semantics': 'Wall time since the initial supervisor start, including the gap before manual repair; measured stage times remain in repair evidence.',
        'finished_at_kst': current_time, 'manifest_sha256': found['manifest_sha256'],
        'status_snapshot_sha256': found['status_snapshot_sha256'], 'total_charts': found['total_charts'],
        'counts': found['counts'], 'counts_by_level': found['counts_by_level'],
        'recorded_success': found['recorded_success'], 'recorded_incomplete': found['recorded_incomplete'],
        'counts_are_recorded_status_not_deep_verification': True,
        'human_review_completed': False, 'difficulty_prediction_validated': False,
        'source_review_status': 'pending_human_review',
        'verification': assessment['verification'], 'database': assessment['database'],
        'unresolved_count': len(unfinished), 'failure_queue': 'corpus/failure-queue.json',
        'manual_repair': {'refreshed_at_kst': current_time, 'note': note,
            'recovered_keys': sorted(prior_failed-unfinished), 'remaining_keys': sorted(unfinished),
            'previous_batch_reports': backups, 'previous_batch_status': previous.get('status'),
            'previous_batch_elapsed_seconds': previous.get('elapsed_seconds'),
            'retry_checkpoint_preserved_sha256': digest_bytes(checkpoint_before) if checkpoint_before else None,
            'no_automatic_retry_pass_added': True,
            'code_sha256_at_refresh': {value: sha(PROJECT / value) for value in code_paths
                                       if (PROJECT / value).is_file()},
            'code_scope': 'Finalization snapshot; each chart retains its own extractor provenance.',
            'repair_evidence': evidence_rows,
            'checks': 'Current status, verified chart hashes and merged database provenance match.'}}
    # Historical failed stage records remain in the byte-exact batch backup.
    state['previous_batch_finalization'] = previous.get('finalization', {})
    state['finalization'] = {
        'merge_corpus_db.py': {'status': 'passed', 'phase': 'manual_repair',
            'report': 'corpus/build-report.json', 'independently_matches_current_statuses': True},
        'verify_corpus.py': {'status': 'passed' if assessment['complete'] else 'incomplete',
            'phase': 'manual_repair', 'report': 'corpus/verification.json',
            'deep': True, 'verify_source_hashes': True}}
    for name, measured in measured_stages.items():
        if name in state['finalization']:
            state['finalization'][name].update(measured)
    queue = {'schema_version': '1.0.0', 'captured_at_kst': current_time,
        'phase': 'manual_repair', 'manifest_sha256': found['manifest_sha256'],
        'status_snapshot_sha256': found['status_snapshot_sha256'], 'unresolved_count': len(unfinished),
        'records': found['unfinished'], 'prior_failures': backups.get('failure-queue.json', {}).get('path'),
        'automatic_retry_passes': previous_queue.get('automatic_retry_passes', 1),
        'retry_checkpoint_preserved': True, 'manual_repair_note': note}
    save(CORPUS / 'failure-queue.json', queue)
    save(CORPUS / 'progress-all.json', state)
    save(CORPUS / 'build-summary-all.json', state)
    if (checkpoint.read_bytes() if checkpoint.is_file() else None) != checkpoint_before:
        raise ValueError('Retry checkpoint was changed by another process')
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Publish only after matching final merge and full verification')
    parser.add_argument('--audit-only', action='store_true', help='Read status failures; do not inspect or publish DB reports')
    parser.add_argument('--deep-db', action='store_true', help='Independently check SQLite integrity and foreign keys')
    parser.add_argument('--note', default='Manual extractor repairs followed by full merge and verification')
    parser.add_argument('--evidence', action='append', default=[], help='Saved project-relative repair or timing report; repeat as needed')
    args = parser.parse_args()
    if args.apply and args.audit_only:
        parser.error('--apply and --audit-only are mutually exclusive')
    locks = []
    try:
        if args.apply:
            for path in (CORPUS / 'finalizer-all.lock', CORPUS / 'corpus.merge.lock'):
                lock = ByteLock(path)
                if not lock.acquire():
                    raise RuntimeError('Another finalizer or merger is active: ' + str(path))
                locks.append(lock)
        found = snapshot()
        assessment = None if args.audit_only else assess(found, args.deep_db)
        qa_report(found, assessment)
        result = publish(found, assessment, args.note, args.evidence) if args.apply else {
            'status': 'audit_only' if args.audit_only else 'preview',
            'counts': found['counts'], 'remaining': len(found['unfinished']), 'assessment': assessment}
        print(json.dumps(result, ensure_ascii=True, separators=(',', ':')), flush=True)
        return 0
    finally:
        for lock in reversed(locks):
            lock.close()


if __name__ == '__main__':
    raise SystemExit(main())
