"""Embed the complete chart and original raster for interactive review."""
from pathlib import Path
import base64
import json

ROOT=Path(__file__).parent
VIZ=Path(r'C:\Users\Manig\.codex\visualizations\2026\10\23\01a1694a-00ec-7e13-abd0-9aa228e8f042')
LANES=['BT-A','BT-B','BT-C','BT-D','FX-L','FX-R']


def main():
    chart=json.loads((ROOT/'chart-full.json').read_text(encoding='utf-8'))
    cal=json.loads((ROOT/'calibration-full.json').read_text(encoding='utf-8'))
    q=lambda p:round(p['quarter_beat'],6)
    k=lambda event:0 if event['knob']=='left' else 1
    payload={
        'measures':[{'m':m['measure'],'beats':m['beats_per_measure'],'q':m['quarter_beat_start']} for m in chart['measures']],
        'tempos':[[q(t),t['bpm']] for t in chart['tempo_events']],
        'end':q(chart['chart_end']),
        'chips':[[q(c),LANES.index(c['lane'])] for c in chart['chips']],
        'holds':[[q(h['start']),q(h['end']),LANES.index(h['lane'])] for h in chart['holds']],
        'slams':[[q(s),k(s),s['from_position'],s['to_position']] for s in chart['slams']],
        'paths':[{'k':k(p),'points':[[q(v),v['position']] for v in p['points']]} for p in chart['knob_paths']],
        'moves':[[q(m['start']),q(m['end']),k(m),1 if m['direction']=='right' else -1] for m in chart['knob_moves']],
        'segments':[{'m':s['measure'],'x':s['xcol'],'y0':s['y_start'],'y1':s['y_end'],
                     'q0':s['absolute_beat_start'],'q1':s['absolute_beat_end']} for s in cal['measure_segments']],
        'issues':[{'m':131,'text':'마지막 노브 끝의 그림 두께는 입력 시점과 약간 다를 수 있음'},
                  {'m':132,'text':'132마디 이후: 원본에 입력이 없는 빈 표시 영역'},
                  {'m':135,'text':'135마디: 빈 표시 영역의 전체 박자 미확정 · 렌더링된 부분만 표시'}],
        'source':'data:image/png;base64,'+base64.b64encode((ROOT.parent/'source-composite.png').read_bytes()).decode()
    }
    payload['classifications']=[]
    workload_path=ROOT/'workload-features.json'
    if workload_path.exists():
        workload=json.loads(workload_path.read_text(encoding='utf-8'))
        for m in workload['per_measure']:
            for c in m['pattern_classifications']:
                payload['classifications'].append({'m':c['measure'],'primary':c['primary'],'secondary':c['secondary']})
    ambiguous_measures=set()
    for item in chart['issues']:
        detail=item.get('detail',{})
        if isinstance(detail,dict) and detail.get('kind')=='post_slam_motion_onset_ambiguous':
            ambiguous_measures.add(detail['measure'])
    payload['issues'].extend({'m':m,'text':'직각 직후 이동 시작 시점: 측정값 보존 · 원본 검수 필요'} for m in sorted(ambiguous_measures))
    for file in sorted(ROOT.glob('audit-*.json')):
        audit=json.loads(file.read_text(encoding='utf-8'))
        for issue in audit.get('issues',[]):
            if issue.get('status','').startswith('fixed'):continue
            measure=issue.get('measure')
            if isinstance(measure,int):payload['issues'].append({'m':measure,'text':'노브 시점의 불확실성을 원본 픽셀 범위로 보존'})
    text=(ROOT/'full-review-template.html').read_text(encoding='utf-8')
    fragment=text.replace('__FULL_DATA__',json.dumps(payload,ensure_ascii=False,separators=(',',':')))
    path=VIZ/'bloomin-full-chart-review.html'
    path.write_text(fragment,encoding='utf-8')
    assert path.stat().st_size<1_000_000
    print(json.dumps({'path':str(path),'bytes':path.stat().st_size,'measures':len(payload['measures'])}))


if __name__=='__main__':main()
