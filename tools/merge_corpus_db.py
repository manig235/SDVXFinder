"""Build a resumable corpus snapshot from successful, hash-verified chart records.

python tools/merge_corpus_db.py

The original four-chart database is never opened. Each chart is loaded and
committed separately; the completed snapshot replaces corpus/corpus.sqlite only
after SQLite integrity and foreign-key checks have passed.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from time import perf_counter

from build_chart_db import SCHEMA, KINDS, encoded, event_points, observations, validate_chart

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.database_paths import database_path

PROJECT = Path(__file__).resolve().parents[1]
REVIEWED = {'reviewed', 'user_confirmed', 'user_reviewed', 'human_reviewed', 'confirmed',
            'validated_by_user', 'user_corrected'}
EXTRA_SCHEMA = '''
CREATE TABLE corpus_meta(key TEXT PRIMARY KEY,value_json TEXT NOT NULL);
CREATE TABLE chart_validation(chart_id INTEGER PRIMARY KEY,raw_json TEXT NOT NULL,
 FOREIGN KEY(chart_id) REFERENCES charts(id));
CREATE TABLE corpus_provenance(chart_id INTEGER PRIMARY KEY,chart_sha256 TEXT NOT NULL,
 chart_path TEXT NOT NULL,status_json TEXT NOT NULL,manifest_entry_json TEXT NOT NULL,
 FOREIGN KEY(chart_id) REFERENCES charts(id));
'''


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat()


def project_path(value):
    path = (PROJECT / value).resolve()
    if not path.is_relative_to(PROJECT):
        raise ValueError('Path leaves the project: ' + str(value))
    return path


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def atomic_json(path, value):
    temporary = path.with_name(path.name + '.tmp-' + str(os.getpid()))
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


@contextmanager
def writer_lock(path):
    """OS-managed lock survives a crashed process without a stale-lock override."""
    with path.open('a+b') as handle:
        handle.seek(0)
        if not handle.read(1):
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def reviewed_patterns(analysis):
    """Keep unreviewed hypotheses in analysis_json, outside the patterns table."""
    whole_reviewed = analysis.get('review_status', analysis.get('status')) in REVIEWED
    return [p for p in observations(analysis)
            if whole_reviewed or p['status'] in REVIEWED or p['raw'].get('user_confirmed') is True]


def insert_chart(con, chart_id, entry, status, chart, chart_sha, validation, metrics):
    sample = project_path(entry['sample_dir'])
    song_path, analysis_path = sample / 'song.json', sample / 'analysis.json'
    song = read(song_path) if song_path.exists() else {}
    analysis = read(analysis_path) if analysis_path.exists() else {
        'status': 'automated_raster_transcription_pending_human_review',
        'observations': [], 'difficulty_prediction_validated': False}
    errors = validate_chart(chart, metrics)
    if errors:
        raise ValueError('Chart validation: ' + encoded(errors[:10]))
    if validation.get('structural_errors'):
        raise ValueError('Saved validation contains structural errors')
    if validation.get('chip_count_matches_source') is False:
        raise ValueError('Saved source chip count does not match')
    if chart.get('source_url', '').rstrip('/') != entry['source_url'].rstrip('/'):
        raise ValueError('Manifest/chart source URL mismatch')
    con.execute('INSERT INTO charts VALUES(?,?,?,?,?,?,?,?,?,?,?)', (
        chart_id, entry['chart_key'], chart['song'], chart.get('artist', song.get('artist')),
        chart.get('difficulty', entry['difficulty']), chart.get('displayed_level', entry['level']),
        chart['source_url'], chart.get('review_status', song.get('review_status', 'pending_user')),
        encoded(song), encoded(analysis), encoded(chart)))
    con.executemany('INSERT INTO measures VALUES(?,?,?,?,?,?)', (
        (chart_id, m['measure'], m['quarter_beat_start'], m['beats_per_measure'],
         m.get('meter_status'), encoded(m)) for m in chart['measures']))
    con.executemany('INSERT INTO tempo_events VALUES(?,?,?,?,?,?,?)', (
        (chart_id, i, t['measure'], t['beat_offset'], t['quarter_beat'], t['bpm'], encoded(t))
        for i, t in enumerate(chart['tempo_events'])))
    for plural, kind in KINDS.items():
        for event in chart[plural]:
            a, z = event_points(kind, event)
            con.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                chart_id, event['id'], kind, event.get('lane'), event.get('knob'),
                a['measure'], a['beat_offset'], a['quarter_beat'], z['measure'],
                z['beat_offset'], z['quarter_beat'], event.get('direction'), encoded(event)))
            if kind == 'knob_path':
                con.executemany('INSERT INTO knob_points VALUES(?,?,?,?,?,?,?,?)', (
                    (chart_id, event['id'], i, p['measure'], p['beat_offset'],
                     p['quarter_beat'], p['position'], encoded(p))
                    for i, p in enumerate(event['points'])))
    fields = ['measure', 'chip_count', 'hold_start_count', 'button_start_count', 'onset_count',
              'slam_count', 'max_chord', 'button_start_rate', 'button_move_count', 'button_slam_count']
    con.executemany('INSERT INTO measure_features VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', (
        (chart_id, *[row[k] for k in fields], encoded(row)) for row in metrics['per_measure']))
    patterns = reviewed_patterns(analysis)
    con.executemany('INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?)', (
        (chart_id, p['id'], p['start_measure'], p['end_measure'], p['primary'],
         encoded(p['secondary']), encoded(p['raw']), p['status']) for p in patterns))
    source_count = 0
    for path in sorted((sample / 'source').glob('*.png')):
        con.execute('INSERT INTO sources VALUES(?,?,?,?)', (
            chart_id, path.relative_to(PROJECT).as_posix(),
            hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size))
        source_count += 1
    con.execute('INSERT INTO chart_validation VALUES(?,?)', (chart_id, encoded(validation)))
    con.execute('INSERT INTO corpus_provenance VALUES(?,?,?,?,?)', (
        chart_id, chart_sha, entry['chart_json'], encoded(status), encoded(entry)))
    return {'chart_id': chart_id, 'chart_key': entry['chart_key'], 'title': chart['song'],
            'difficulty': chart.get('difficulty', entry['difficulty']),
            'source_level': chart.get('displayed_level', entry['level']),
            'integer_level': entry['integer_level'], 'source_url': chart['source_url'],
            'chart_json': entry['chart_json'], 'chart_sha256': chart_sha,
            'validation_json': entry['validation_json'], 'metrics_json': entry['metrics_json'],
            'review_status': chart.get('review_status', 'pending_user'),
            'counts': {k: len(chart[k]) for k in KINDS}, 'reviewed_patterns': len(patterns),
            'source_files': source_count}


def build(manifest_path, output):
    started = perf_counter()
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes.decode('utf-8-sig'))
    entries = manifest['charts']
    keys = [e['chart_key'] for e in entries]
    if len(keys) != len(set(keys)):
        raise ValueError('Duplicate chart_key in frozen manifest')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + '.build-' + str(os.getpid()) + '.sqlite')
    if temporary.exists():
        raise FileExistsError(str(temporary))
    report = {'created_at_kst': now(), 'manifest': manifest_path.relative_to(PROJECT).as_posix(),
              'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
              'database': ('corpus/corpus.sqlite' if output == database_path(PROJECT / 'corpus/corpus.sqlite')
                           else output.relative_to(PROJECT).as_posix()),
              'selected': len(entries), 'status_counts': {}, 'included': 0, 'excluded': [],
              'scope': 'Automatic raster evidence snapshot; no new difficulty labels or human validation.'}
    counts = Counter()
    catalog = []
    con = sqlite3.connect(temporary)
    try:
        con.executescript(SCHEMA + EXTRA_SCHEMA)
        for chart_id, entry in enumerate(entries, 1):
            key = entry['chart_key']
            # Status paths are keyed by identifiers, never interpreted as arbitrary paths.
            if Path(key).name != key or '/' in key or '\\' in key:
                raise ValueError('Unsafe chart key: ' + key)
            status_path = manifest_path.parent / 'status' / (key + '.json')
            if not status_path.exists():
                counts['pending'] += 1
                continue
            try:
                status = read(status_path)
                state = status.get('status', 'unknown')
                if state != 'success':
                    counts[state] += 1
                    continue
                chart_path = project_path(entry['chart_json'])
                chart_bytes = chart_path.read_bytes()
                chart_sha = hashlib.sha256(chart_bytes).hexdigest()
                if status.get('chart_sha256') != chart_sha:
                    raise ValueError('Chart SHA256 differs from success record')
                chart = json.loads(chart_bytes)
                validation = read(project_path(entry['validation_json']))
                metrics = read(project_path(entry['metrics_json']))
                with con:
                    summary = insert_chart(con, chart_id, entry, status, chart, chart_sha, validation, metrics)
                catalog.append(summary)
                counts['included'] += 1
                if counts['included'] % 50 == 0:
                    print(encoded({'included': counts['included'], 'selected': len(entries)}), flush=True)
            except Exception as exc:
                con.rollback()
                counts['rejected'] += 1
                report['excluded'].append({'chart_key': key, 'reason': str(exc),
                                           'exception': type(exc).__name__})
        report.update({'included': len(catalog), 'status_counts': dict(counts)})
        for key, value in {'schema_version': '1.0.0', 'build': report,
                           'time_basis': 'quarter_note_and_raster_derived_seconds_not_audio_sync'}.items():
            con.execute('INSERT INTO corpus_meta VALUES(?,?)', (key, encoded(value)))
        con.commit()
        integrity = con.execute('PRAGMA integrity_check').fetchall()
        foreign_keys = con.execute('PRAGMA foreign_key_check').fetchall()
        if integrity != [('ok',)] or foreign_keys:
            raise ValueError(encoded({'integrity': integrity, 'foreign_keys': foreign_keys[:20]}))
        tables = ['charts', 'measures', 'tempo_events', 'events', 'knob_points',
                  'measure_features', 'patterns', 'sources']
        report['table_counts'] = {table: con.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                                  for table in tables}
        report.update({'sqlite_integrity': 'ok', 'foreign_key_errors': [],
                       'elapsed_seconds': round(perf_counter() - started, 3)})
    except Exception:
        con.close()
        # Preserve a failed temporary build for diagnosis; the previous snapshot is untouched.
        raise
    con.close()
    report['database_bytes'] = temporary.stat().st_size
    temporary.replace(output)
    reports = PROJECT / 'corpus' if output == database_path(PROJECT / 'corpus/corpus.sqlite') else output.parent
    atomic_json(reports / 'catalog.json', {
        'schema_version': '1.0.0', 'created_at_kst': report['created_at_kst'],
        'database': output.name, 'manifest_sha256': report['manifest_sha256'], 'charts': catalog})
    atomic_json(reports / 'build-report.json', report)
    print(encoded(report), flush=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', default='corpus/manifest.json')
    parser.add_argument('--output', default='corpus/corpus.sqlite')
    args = parser.parse_args(argv)
    manifest, output = project_path(args.manifest), project_path(args.output)
    output = database_path(output)
    if output == database_path(PROJECT / 'db/sdvx-patterns.sqlite'):
        parser.error('The original evidence database must not be overwritten')
    output.parent.mkdir(parents=True, exist_ok=True)
    with writer_lock(output.with_suffix('.merge.lock')):
        build(manifest, output)


if __name__ == '__main__':
    main()
