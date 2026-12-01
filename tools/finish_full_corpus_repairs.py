"""After an in-flight build, rebuild stale snapshots if repaired charts were missed.

This is a one-off continuation of the active build, not a scheduled task. The
current supervisor is allowed to finish before any reports or DBs are written.
"""
import json
import subprocess
import sys
import time

from build_corpus import CORPUS, PROJECT, acquire_lock, atomic_bytes, now, read, release_lock


def main():
    while True:
        try:
            lock = acquire_lock(CORPUS / 'supervisor.lock', 'repair_finalization_probe')
        except RuntimeError:
            time.sleep(20)
            continue
        release_lock(lock)
        break
    manifest = read(CORPUS / 'manifest.json')
    summary = read(CORPUS / 'build-summary-all.json')
    merge = read(CORPUS / 'build-report.json')
    verification = read(CORPUS / 'verification.json')
    audit_path = CORPUS / 'search-audit-all-levels.json'
    audit = read(audit_path) if audit_path.exists() else {}
    complete = (summary.get('status') == 'complete'
        and summary.get('total_charts') == manifest['total_charts']
        and merge.get('included') == manifest['total_charts']
        and verification.get('summary', {}).get('complete') is True
        and audit.get('complete') is True)
    if complete:
        print(json.dumps({'status': 'already_complete', 'total_charts': manifest['total_charts']}), flush=True)
        return 0
    stamp = now().replace(':', '').replace('+', '_')
    backup = CORPUS / 'history' / ('before-repair-finalization-' + stamp)
    for name in ('build-summary-all.json', 'progress-all.json', 'build-report.json',
                 'verification.json', 'search-audit-all-levels.json'):
        source = CORPUS / name
        if source.exists():
            atomic_bytes(backup / name, source.read_bytes())
    print(json.dumps({'status': 'refreshing_repaired_snapshot',
        'previous_included': merge.get('included'), 'expected': manifest['total_charts'],
        'prior_reports': backup.relative_to(PROJECT).as_posix()}), flush=True)
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
    return subprocess.call([sys.executable, '-u', 'tools/run_full_corpus_build.py'],
                           cwd=PROJECT, creationflags=flags)


if __name__ == '__main__':
    raise SystemExit(main())
