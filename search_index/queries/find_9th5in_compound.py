"""Read-only exploration: two FX + BT alternating with changing BT combinations.

This is a research query, not a general difficulty classifier or production search.
"""
import json
import sqlite3
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
from tools.database_paths import database_path, sqlite_uri
db = sqlite3.connect(sqlite_uri(database_path(ROOT / 'search_index/index.sqlite')), uri=True)
results = []
for key, raw, meta in db.execute('SELECT chart_key,source,metadata FROM charts'):
    if key.startswith('1583-'):
        continue
    data = json.loads(zlib.decompress(raw))
    points = {}
    for c in data['chips']:
        p = points.setdefault(c['quarter_beat'], {'lanes': set(), 'time': c})
        p['lanes'].add(c['lane'])
    for h in data['holds']:
        p = points.setdefault(h['start']['quarter_beat'], {'lanes': set(), 'time': h['start']})
        p['lanes'].add(h['lane'])
    ps = [dict(p, q=q) for q, p in sorted(points.items())]
    i = 0
    while i + 5 < len(ps):
        seq = ps[i:i+6]
        gap = ps[i+1]['q'] - ps[i]['q']
        def good(p, n):
            f = p['lanes'] & {'FX-L', 'FX-R'}
            b = p['lanes'] - f
            return bool(b) and (f == {'FX-L', 'FX-R'} if n % 2 == 0 else not f)
        if not (0 < gap <= 1.00002) or not all(good(p,n) and abs(p['q']-ps[i]['q']-n*gap)<.00002 for n,p in enumerate(seq)):
            i += 1
            continue
        j = i+6
        while j < len(ps) and good(ps[j],j-i) and abs(ps[j]['q']-ps[j-1]['q']-gap)<.00002:
            j += 1
        seq = ps[i:j]
        a, b = seq[0]['q'], seq[-1]['q']
        holds = [h for h in data['holds'] if h['start']['quarter_beat'] <= b and h['end']['quarter_beat'] > a]
        knobs = [k for k in data['knob_connections'] if k['start']['quarter_beat'] <= b and k['end']['quarter_beat'] > a]
        secs = [y['time']['seconds_from_chart_start']-x['time']['seconds_from_chart_start'] for x,y in zip(seq,seq[1:])]
        short = {'BT-A':'A','BT-B':'B','BT-C':'C','BT-D':'D','FX-L':'L','FX-R':'R'}
        results.append({'chart_key':key,'song':data['song'],'difficulty':data['difficulty'],
            'level':json.loads(meta).get('manifest_entry',{}).get('integer_level'),
            'source_url':data.get('source_url'), 'start':seq[0]['time'], 'last':seq[-1]['time'],
            'sequence':['+'.join(short[l] for l in sorted(p['lanes'])) for p in seq],
            'onsets':len(seq),'gap_beats':gap,'sixteenth_bpm_range':[15/max(secs),15/min(secs)],
            'rate_vs_9th5in_range':[(60/222*.5)/max(secs),(60/222*.5)/min(secs)],
            'unique_bt_on_fx':len({tuple(sorted(p['lanes']-{'FX-L','FX-R'})) for p in seq[::2]}),
            'unique_bt_between_fx':len({tuple(sorted(p['lanes'])) for p in seq[1::2]}),
            'holds_overlapping':len(holds),'knob_connections_overlapping':len(knobs),
            'review_status':data['review_status']})
        i = j
out = ROOT/'search_index/queries/9th5in-compound-candidates.json'
out.write_text(json.dumps({'query':'9TH5IN MXM around 99–102; alternating LR+BT / BT; >=6 consecutive uniform onsets',
    'scope':'Existing indexed snapshots; heuristic candidates, no difficulty or practice efficacy validation',
    'results':results},ensure_ascii=False,indent=2),encoding='utf-8')
for r in sorted(results,key=lambda r:(r['holds_overlapping']>0, -(r['unique_bt_on_fx']>1 and r['unique_bt_between_fx']>1), abs(r['rate_vs_9th5in_range'][1]-.85),-r['onsets']))[:65]:
    print(json.dumps({k:r[k] for k in ('chart_key','song','difficulty','level','onsets','gap_beats','sixteenth_bpm_range','rate_vs_9th5in_range','unique_bt_on_fx','unique_bt_between_fx','holds_overlapping','knob_connections_overlapping')} | {'start':[r['start']['measure'],r['start']['beat_offset']], 'last':[r['last']['measure'],r['last']['beat_offset']],'sequence':r['sequence'][:18]},ensure_ascii=False))
print('TOTAL',len(results),'OUTPUT',out)
