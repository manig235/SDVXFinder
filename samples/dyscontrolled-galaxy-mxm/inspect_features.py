from pathlib import Path
from collections import Counter,defaultdict
import json

ROOT=Path(__file__).parent
chart=json.loads((ROOT/'full/chart-full.json').read_text(encoding='utf8'))
chips=chart['chips'];holds=chart['holds'];slams=chart['slams']
print('lanes',dict(Counter(e['lane'] for e in chips)))
print('holds',dict(Counter(e['lane'] for e in holds)))
print('last',sorted([(e['quarter_beat'],e['measure'],e['beat_offset'],'chip') for e in chips]+[(e['end']['quarter_beat'],e['end']['measure'],e['end']['beat_offset'],'hold') for e in holds]+[(e['quarter_beat'],e['measure'],e['beat_offset'],'slam') for e in slams])[-5:])
print('measures top chips',Counter(e['measure'] for e in chips).most_common(15))
print('measures top slams',Counter(e['measure'] for e in slams).most_common(15))
for n in [5,6,10,11,12,13,14,15,16,17,18,22,23,24,25,27,28,29,30,31,32,33,34,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87,88,89]:
    local=[e for e in chips if e['measure']==n]
    q=(n-1)*4
    hs=[h for h in holds if h['start']['quarter_beat']<q+4 and h['end']['quarter_beat']>q]
    print(n,' '.join(f"{e['beat_offset']:g}{e['lane'][3:]}" for e in local), 'H',[(h['lane'],h['start']['measure'],h['start']['beat_offset'],h['end']['measure'],h['end']['beat_offset']) for h in hs])
