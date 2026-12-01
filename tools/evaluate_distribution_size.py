"""Measure a query-only copy without editing the active search index or corpus."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sqlite3
import sys
from time import perf_counter
import zlib

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from search_index.index import connect, load_chart, stats
from search_index.search import search


def query(path):
    db = connect(path, readonly=True)
    try:
        db.execute('BEGIN')
        chart = load_chart(db, '1103-mxm')
        result = search(db, chart, chart.position('16:0'), chart.position('17:0'),
                        allow_same_song=True, limit=20)
        result['metrics'].pop('elapsed_seconds', None)
        return result
    finally:
        db.close()


def main():
    run = PROJECT / 'benchmarks/distribution-evaluation-2026-10-24'
    run.mkdir(parents=True, exist_ok=True)
    target = run / 'query-only.sqlite'
    if target.exists():
        raise SystemExit('Evaluation copy already exists; refusing to overwrite.')
    started = perf_counter()
    source = PROJECT / 'search_index/index.sqlite'
    original = connect(source, readonly=True)
    copy = sqlite3.connect(target)
    try:
        original.backup(copy)
    finally:
        copy.close()
        original.close()
    before_bytes = target.stat().st_size
    before_query = query(target)
    before = connect(target, readonly=True)
    before_stats = stats(before)
    before.close()
    copy = sqlite3.connect(target)
    copy.execute('PRAGMA journal_mode=DELETE')
    copy.execute('DROP INDEX postings_chart')
    copy.execute('DELETE FROM import_log')
    copy.commit()
    copy.execute('VACUUM')
    assert copy.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert not copy.execute('PRAGMA foreign_key_check').fetchall()
    copy.close()
    after_query = query(target)
    assert before_query == after_query, 'Query results changed after stripping maintenance data'
    compressed_bytes = 0
    compressor = zlib.compressobj(level=6, wbits=31)
    with target.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            compressed_bytes += len(compressor.compress(block))
    compressed_bytes += len(compressor.flush())
    manifest = json.loads((PROJECT / 'corpus/manifest.json').read_text(encoding='utf-8'))
    result = {'created_at_kst': datetime.now(timezone(timedelta(hours=9))).isoformat(),
        'scope': 'Read-only deployment size experiment; active source index was not changed.',
        'source_index': str(source.relative_to(PROJECT)), 'snapshot_stats': before_stats,
        'total_corpus_charts': manifest['total_charts'],
        'coverage_note': 'Snapshot may lag current corpus; this is not a complete release package.',
        'original_snapshot_bytes': before_bytes, 'query_only_bytes': target.stat().st_size,
        'query_only_gzip_level6_bytes': compressed_bytes,
        'removed': ['postings_chart maintenance index', 'import_log rows'],
        'preserved': ['all charts and compressed source JSON', 'all positional postings',
                      'source hashes and metadata', 'index/tokenizer versions'],
        'validation': {'sqlite_integrity': 'ok', 'foreign_key_errors': 0,
                       'dyscontrolled_galaxy_16_query_outputs_identical': True,
                       'regression_match_count': len(after_query['results'])},
        'query_only_limit': 'For queries only; recreate maintenance index before running updates.',
        'additional_release_work': ['Refresh snapshot to complete corpus',
            'Sanitize developer absolute paths/maintenance metadata',
            'Bundle runtime/application separately and measure it',
            'Add release manifest, data/source versions and checksums'],
        'elapsed_seconds': round(perf_counter() - started, 3)}
    (run / 'report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True, indent=2), flush=True)


if __name__ == '__main__':
    main()
