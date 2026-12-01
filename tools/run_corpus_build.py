"""Durable supervisor: three isolated workers, progress snapshots, final DB/verification."""
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

PROJECT = Path(__file__).resolve().parents[1]
CORPUS = PROJECT / 'corpus'
LOGS = CORPUS / 'logs'


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat()


def save(path, data):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def counts(manifest):
    found = Counter()
    for entry in manifest['charts']:
        path = CORPUS / 'status' / (entry['chart_key'] + '.json')
        if not path.exists():
            found['pending'] += 1
            continue
        try:
            found[read(path)['status']] += 1
        except (OSError, ValueError, KeyError):
            found['unreadable_status'] += 1
    return dict(found)


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    lock = (CORPUS / 'supervisor.lock').open('a+b')
    lock.seek(0)
    if os.name == 'nt':
        import msvcrt
        if not lock.read(1):
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit('A corpus supervisor is already running.')
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    manifest = read(CORPUS / 'manifest.json')
    started = time.monotonic()
    state = {'status': 'running', 'pid': os.getpid(), 'started_at_kst': now(),
             'python': sys.executable, 'total_charts': manifest['total_charts'], 'workers': []}
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    processes, handles = [], []
    try:
        for shard in range(manifest['shard_count']):
            out = (LOGS / f'worker-{shard}.out.log').open('a', encoding='utf-8')
            err = (LOGS / f'worker-{shard}.err.log').open('a', encoding='utf-8')
            handles.extend([out, err])
            command = [sys.executable, '-u', str(PROJECT / 'tools/build_corpus.py'), 'worker', '--shard', str(shard)]
            process = subprocess.Popen(command, cwd=PROJECT, stdout=out, stderr=err, creationflags=flags)
            processes.append(process)
            state['workers'].append({'shard': shard, 'pid': process.pid,
                                     'stdout': str(out.name), 'stderr': str(err.name)})
        while True:
            for worker, process in zip(state['workers'], processes):
                worker['exit_code'] = process.poll()
            state.update({'updated_at_kst': now(), 'elapsed_seconds': round(time.monotonic() - started, 2),
                          'counts': counts(manifest)})
            save(CORPUS / 'progress.json', state)
            if all(process.poll() is not None for process in processes):
                break
            time.sleep(20)
        for script in ['merge_corpus_db.py', 'verify_corpus.py']:
            command = [sys.executable, '-u', str(PROJECT / 'tools' / script)]
            if script == 'verify_corpus.py':
                command.append('--deep')
            with (LOGS / (script + '.log')).open('a', encoding='utf-8') as log:
                completed = subprocess.run(command, cwd=PROJECT, stdout=log, stderr=subprocess.STDOUT,
                                           creationflags=flags, check=False)
            state.setdefault('finalization', {})[script] = {'exit_code': completed.returncode,
                                                          'log': str(LOGS / (script + '.log'))}
        state['counts'] = counts(manifest)
        state['status'] = ('complete' if state['counts'].get('success', 0) == manifest['total_charts']
                           and all(x['exit_code'] == 0 for x in state['finalization'].values())
                           else 'finished_with_failures')
    except Exception:
        state['status'] = 'supervisor_failed'
        state['error'] = traceback.format_exc()
        raise
    finally:
        state.update({'updated_at_kst': now(), 'elapsed_seconds': round(time.monotonic() - started, 2)})
        save(CORPUS / 'progress.json', state)
        save(CORPUS / 'build-summary.json', state)
        for handle in handles:
            handle.close()
        lock.close()


if __name__ == '__main__':
    main()
