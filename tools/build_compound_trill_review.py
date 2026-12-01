"""Build the focused review from saved source crops and canonical button events."""
from pathlib import Path
import base64
import io
import json
from PIL import Image

PROJECT=Path(__file__).resolve().parents[1]
OUTPUT=Path('C:/Users/Manig/.codex/visualizations/2026/10/23/01a1694a-00ec-7e13-abd0-9aa228e8f042/compound-trill-review.html')
EPS=1e-5

def read(path):return json.loads(path.read_text(encoding='utf-8'))

def main():
    cases=[]
    comparison=read(PROJECT/'samples/compound-trill-comparison.json')
    specifications=[('kamui-mxm',113,116,'롱 종료·새 입력 엇갈림'),
        ('kamui-mxm',117,120,'BT·FX 유지 역할 변화'),
        ('kamui-mxm',125,128,'홀드 교체 + 계단·트릴'),
        ('everlasting-message-ult',8,12,'FX 트릴·BT 롱 이동'),
        ('everlasting-message-ult',17,20,'동시치기 조합 + 홀드 교체'),
        ('everlasting-message-ult',25,32,'양 FX 유지 + BT 롱잡'),
        ('everlasting-message-ult',33,36,'동일 버튼 연타 + 복합'),
        ('bloomin-mxm',126,127,'기준: 고정 두 조합 트릴')]
    for key,first,last,pattern in specifications:
        root=PROJECT/'samples'/key
        chart=read(root/'full/chart-full.json');cal=read(root/'full/calibration-full.json')
        image=Image.open(root/'source-composite.png').convert('RGB')
        case={'key':key,'label':f"{chart['song']} {chart['difficulty']} · {first}~{last}",
              'pattern':pattern,'source':chart['source_url'],'bpm':chart['tempo_events'][0]['bpm'],'measures':[]}
        for n in range(first,last+1):
            m=next(m for m in chart['measures'] if m['measure']==n)
            start=m['quarter_beat_start'];end=start+m['beats_per_measure']
            segments=[s for s in cal['measure_segments'] if s['measure']==n]
            assert len(segments)==1,(key,n)
            s=segments[0];x=s['xcol']
            crop=image.crop((max(0,x-46),max(0,round(s['y_end'])-8),min(image.width,x+84),round(s['y_start'])+4))
            buffer=io.BytesIO();crop.save(buffer,format='PNG',optimize=True)
            chips=[{'beat':c['beat_offset'],'lane':c['lane']} for c in chart['chips'] if c['measure']==n]
            holds=[{'start':max(0,h['start']['quarter_beat']-start),'end':min(m['beats_per_measure'],h['end']['quarter_beat']-start),
                'lane':h['lane'],'head':h['start']['quarter_beat']>=start-EPS} for h in chart['holds']
                if h['start']['quarter_beat']<end-EPS and h['end']['quarter_beat']>start+EPS]
            input_events=[c for c in chart['chips'] if c['measure']==n]+[
                {**h['start'],'lane':h['lane']} for h in chart['holds'] if h['start']['measure']==n]
            instants=sorted({0.0}|{round(e['quarter_beat']-start,5) for e in input_events}|{
                round(h['end']['quarter_beat']-start,5) for h in chart['holds'] if start-EPS<=h['end']['quarter_beat']<end-EPS})
            states=[]
            for t in instants:
                q=start+t
                states.append({'beat_offset':t,
                    'pressed':sorted(e['lane'] for e in input_events if abs(e['quarter_beat']-q)<EPS),
                    'held':sorted(h['lane'] for h in chart['holds'] if h['start']['quarter_beat']<=q+EPS and h['end']['quarter_beat']>q+EPS),
                    'released':sorted(h['lane'] for h in chart['holds'] if abs(h['end']['quarter_beat']-q)<EPS)})
            case['measures'].append({'measure':n,'beats':m['beats_per_measure'],'chips':chips,'holds':holds,'states':states,
                'image':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')})
        cases.append(case)
    data=json.dumps({'cases':cases},ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    template=(PROJECT/'tools/compound-trill-review-template.html').read_text(encoding='utf-8')
    result=template.replace('__COMPOUND_DATA__',data)
    assert len(result.encode('utf-8'))<1_000_000
    OUTPUT.write_text(result,encoding='utf-8')
    print(json.dumps({'path':str(OUTPUT),'bytes':OUTPUT.stat().st_size,'cases':len(cases),'measure_views':sum(len(c['measures']) for c in cases)}))

if __name__=='__main__':main()
