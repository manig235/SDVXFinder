"""Resume the full 1..20 corpus, retry failures, then build local databases.

The same OS locks and three sequential raster workers as the original corpus
are used. Progress, child PIDs, stage logs and failures survive chat/app closure.
Existing successful chart bytes are never rewritten by the workers.
"""
from collections import Counter, defaultdict
from contextlib import closing
import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
import traceback

from build_corpus import CORPUS, PROJECT, acquire_lock, now, read, release_lock, save
from verify_corpus import validate_manifest

sys.path.insert(0, str(PROJECT))
from tools.database_paths import database_path, sqlite_uri

LOGS = CORPUS / 'logs' / 'all-levels'


def snapshot(manifest):
    counts, levels, unfinished = Counter(), defaultdict(Counter), []
    for row in manifest['charts']:
        try:
            marker = read(CORPUS / 'status' / (row['chart_key'] + '.json'))
            state = marker.get('status', 'unknown')
        except FileNotFoundError:
            marker, state = {}, 'pending'
        except (OSError, ValueError):
            marker, state = {}, 'unreadable_status'
        counts[state] += 1
        levels[str(row['integer_level'])][state] += 1
        if state != 'success':
            error = marker.get('error', '')
            unfinished.append({'chart_key': row['chart_key'], 'integer_level': row['integer_level'],
                'status': state, 'stage': marker.get('stage'),
                'exception_tail': error.strip().splitlines()[-1] if error.strip() else None})
    return {'counts': dict(counts), 'counts_by_level': dict(levels),
            'recorded_success': counts['success'], 'recorded_incomplete': len(unfinished),
            'unfinished': unfinished}


class Supervisor:
    def __init__(self, args):
        self.args = args
        self.manifest_raw = (CORPUS / 'manifest.json').read_bytes()
        self.manifest = json.loads(self.manifest_raw)
        audit, _ = validate_manifest(self.manifest)
        if audit.error_count:
            raise ValueError('Invalid manifest: ' + json.dumps(audit.errors[:5]))
        if set(map(int, self.manifest['counts_by_level'])) != set(range(1, 21)):
            raise ValueError('Extend the manifest to all levels 1..20 before running')
        self.started = time.monotonic()
        self.flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        self.state = {'schema_version': '1.0.0', 'status': 'running', 'pid': os.getpid(),
            'started_at_kst': now(), 'python': sys.executable, 'scope': 'all levels 1..20',
            'manifest_sha256': hashlib.sha256(self.manifest_raw).hexdigest(),
            'total_charts': self.manifest['total_charts'], 'human_review_completed': False,
            'difficulty_prediction_validated': False, 'workers': [], 'stages': [],
            'retry_policy': 'One initial resume pass plus one retry pass; success SHA256 is checked before skipping.'}

    def publish(self, phase=None):
        if (CORPUS / 'manifest.json').read_bytes() != self.manifest_raw:
            raise ValueError('Manifest changed while full-corpus supervisor was running')
        if phase:
            self.state['phase'] = phase
        found = snapshot(self.manifest)
        self.state.update({key: value for key, value in found.items() if key != 'unfinished'})
        self.state.update({'updated_at_kst': now(), 'elapsed_seconds': round(time.monotonic()-self.started, 2),
            'counts_are_recorded_status_not_deep_verification': True})
        save(CORPUS / 'progress-all.json', self.state)
        save(CORPUS / 'build-summary-all.json', self.state)
        save(CORPUS / 'failure-queue-all-levels.json', {
            'manifest_sha256': self.state['manifest_sha256'], 'updated_at_kst': now(),
            'unresolved_count': len(found['unfinished']), 'records': found['unfinished']})
        return found

    def workers(self, number):
        children, handles = [], []
        self.state['workers'] = []
        try:
            # Check all locks before dispatching any child; don't overlap an old run.
            probes = []
            try:
                for shard in range(self.manifest['shard_count']):
                    probes.append(acquire_lock(CORPUS / f'worker-{shard}.lock', 'probe_full_build'))
            finally:
                for handle in probes:
                    release_lock(handle)
            for shard in range(self.manifest['shard_count']):
                out_path = LOGS / f'pass-{number}-worker-{shard}.out.log'
                err_path = LOGS / f'pass-{number}-worker-{shard}.err.log'
                out, err = out_path.open('a', encoding='utf-8'), err_path.open('a', encoding='utf-8')
                handles.extend([out, err])
                command = [sys.executable, '-u', str(PROJECT / 'tools/build_corpus.py'),
                           'worker', '--shard', str(shard)]
                child = subprocess.Popen(command, cwd=PROJECT, stdout=out, stderr=err,
                                         creationflags=self.flags)
                children.append(child)
                self.state['workers'].append({'pass': number, 'shard': shard, 'pid': child.pid,
                    'stdout': out_path.relative_to(PROJECT).as_posix(),
                    'stderr': err_path.relative_to(PROJECT).as_posix(), 'exit_code': None})
            while True:
                for row, child in zip(self.state['workers'], children):
                    row['exit_code'] = child.poll()
                self.publish('collection_and_transcription' if number == 1 else 'retry_failed_charts')
                if all(child.poll() is not None for child in children):
                    break
                time.sleep(self.args.interval)
        except BaseException:
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                child.wait()
            raise
        finally:
            for handle in handles:
                handle.close()

    def stage(self, name, command):
        path = LOGS / (name + '.log')
        record = {'name': name, 'command': command, 'log': path.relative_to(PROJECT).as_posix(),
                  'started_at_kst': now(), 'status': 'running'}
        self.state['stages'].append(record)
        with path.open('a', encoding='utf-8') as log:
            child = subprocess.Popen([sys.executable, '-u', *command], cwd=PROJECT,
                stdout=log, stderr=subprocess.STDOUT, creationflags=self.flags)
            record['pid'] = child.pid
            try:
                while True:
                    code = child.poll()
                    record['exit_code'] = code
                    self.publish(name)
                    if code is not None:
                        break
                    time.sleep(self.args.interval)
            except BaseException:
                if child.poll() is None:
                    child.terminate()
                child.wait()
                raise
        record.update({'status': 'passed' if code == 0 else 'failed', 'finished_at_kst': now()})
        self.publish()
        return code == 0

    def run(self):
        self.publish('starting')
        for number in (1, 2):
            self.workers(number)
            if self.state['recorded_incomplete'] == 0:
                break
        self.stage('merge_database', ['tools/merge_corpus_db.py'])
        self.stage('verify_sources_and_transcription', ['tools/verify_corpus.py', '--deep',
            '--verify-source-hashes', '--require-complete'])
        self.stage('update_search_index', ['-m', 'search_index', 'update',
            '--report', 'corpus/search-index-all-levels.json'])
        self.stage('optimize_search_index', ['-m', 'search_index', 'optimize',
            '--report', 'corpus/search-optimization-all-levels.json'])
        self.stage('cache_song_jackets', ['-m', 'tools.cache_song_jackets'])
        verification = read(CORPUS / 'verification.json')
        merge = read(CORPUS / 'build-report.json')
        expected = self.state['manifest_sha256']
        search_audit = self.audit_search()
        self.state['search_audit'] = search_audit
        save(CORPUS / 'search-audit-all-levels.json', search_audit)
        complete = (not self.publish()['unfinished']
            and all(stage['status'] == 'passed' for stage in self.state['stages'])
            and search_audit['complete']
            and verification.get('manifest_sha256') == expected
            and verification.get('summary', {}).get('complete') is True
            and merge.get('manifest_sha256') == expected
            and merge.get('included') == self.manifest['total_charts'])
        self.state.update({'status': 'complete' if complete else 'finished_with_failures',
            'finished_at_kst': now(), 'verification': 'corpus/verification.json',
            'database': 'corpus/corpus.sqlite', 'search_database': 'search_index/index.sqlite'})
        self.publish('finished')
        print(json.dumps(self.state, ensure_ascii=True), flush=True)
        return 0 if complete else 1

    def audit_search(self):
        path = database_path(PROJECT / 'search_index/index.sqlite')
        with closing(sqlite3.connect(sqlite_uri(path), uri=True)) as db:
            found = dict(db.execute('SELECT chart_key,sha256 FROM charts'))
            integrity = db.execute('PRAGMA quick_check').fetchall()
        missing, mismatched = [], []
        for row in self.manifest['charts']:
            key = row['chart_key']
            if key not in found:
                missing.append(key)
            else:
                marker = read(CORPUS / 'status' / (key + '.json'))
                if marker.get('status') != 'success' or found[key] != marker.get('chart_sha256'):
                    mismatched.append(key)
        return {'checked_at_kst': now(), 'manifest_sha256': self.state['manifest_sha256'],
            'expected_manifest_charts': self.manifest['total_charts'], 'indexed_charts': len(found),
            'missing_keys': missing, 'sha256_mismatch_keys': mismatched,
            'sqlite_quick_check': integrity,
            'complete': not missing and not mismatched and integrity == [('ok',)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=int, default=20, choices=range(5, 61))
    args = parser.parse_args()
    LOGS.mkdir(parents=True, exist_ok=True)
    lock = acquire_lock(CORPUS / 'supervisor.lock', 'full_corpus')
    other_locks = []
    supervisor = None
    try:
        for name in ('finalizer-all.lock', 'level20.lock'):
            other_locks.append(acquire_lock(CORPUS / name, 'full_corpus'))
        supervisor = Supervisor(args)
        return supervisor.run()
    except BaseException:
        if supervisor is not None:
            supervisor.state.update({'status': 'supervisor_failed', 'finished_at_kst': now(),
                                      'error': traceback.format_exc()})
            try:
                supervisor.publish('failed')
            except Exception:
                save(CORPUS / 'build-summary-all.json', supervisor.state)
        raise
    finally:
        for handle in other_locks:
            release_lock(handle)
        release_lock(lock)


if __name__ == '__main__':
    raise SystemExit(main())
