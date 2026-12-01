"""Rebuild the four-chart evidence DB and a standalone offline review report.

All normalized records retain their complete original JSON. SQLite measurements
use the same feature definitions for every chart. No game chain/object mixing.
"""
from pathlib import Path
from collections import Counter
import hashlib
import html
import json
import math
import sqlite3
import sys
from chart_metrics import measure_metrics

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.database_paths import database_path

PROJECT=Path(__file__).resolve().parents[1]
OUTPUT=PROJECT/'db'
KEYS=['daisycutter-mxm','dyscontrolled-galaxy-mxm','bi-mxm','chrono-diver-pendulums-mxm']
KINDS={'chips':'chip','holds':'hold','slams':'slam','knob_paths':'knob_path',
       'knob_moves':'knob_move','knob_connections':'knob_connection'}

def encoded(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def observations(analysis):
    items=analysis.get('observations',analysis.get('sections',analysis.get('features',analysis.get('patterns',[]))))
    result=[]
    for i,item in enumerate(items,1):
        measures=item.get('measures',[])
        ranges = measures if measures and isinstance(measures[0],list) else [measures]
        for ri,span in enumerate(ranges):
            a=item.get('start_measure',span[0] if span else None)
            z=item.get('end_measure',span[-1] if span else a)
            pattern_id=item.get('id',f'observation-{i:03d}')
            if len(ranges)>1:pattern_id+=f'-range-{ri+1}'
            result.append({'id':pattern_id,'start_measure':a,'end_measure':z,
                'primary':item.get('primary','미분류'),'secondary':item.get('secondary',[]),
                'status':item.get('status',analysis.get('review_status',analysis.get('status','pending_user'))),
                'raw':item})
    return result

def primary(analysis):
    return analysis.get('primary',analysis.get('primary_classification','BT·FX 및 노브 복합'))

def event_points(kind,event):
    if kind in ('chip','slam'):return event,event
    if kind=='knob_path':return event['points'][0],event['points'][-1]
    return event['start'],event['end']

def validate_chart(chart,metrics):
    errors=[]
    seen=set()
    measure_map={m['measure']:m for m in chart['measures']}
    tempos=sorted(chart['tempo_events'],key=lambda p:p['quarter_beat'])
    def seconds(beat):
        return sum(max(0,min(beat,tempos[i+1]['quarter_beat'] if i+1<len(tempos) else beat)-t['quarter_beat'])*60/t['bpm'] for i,t in enumerate(tempos))
    def check_point(point,event_id):
        for field in ('quarter_beat','beat_offset','seconds_from_chart_start'):
            if field not in point or not isinstance(point[field],(int,float)) or not math.isfinite(point[field]) or point[field]<-1e-6:
                errors.append({'kind':'invalid_time','event':event_id,'field':field});return
        m=measure_map.get(point['measure'])
        if m is None:
            errors.append({'kind':'unknown_measure','event':event_id});return
        if abs(m['quarter_beat_start']+point['beat_offset']-point['quarter_beat'])>2e-5:
            errors.append({'kind':'measure_time_mismatch','event':event_id})
        if point['beat_offset']>m['beats_per_measure']+1e-5:
            errors.append({'kind':'offset_outside_measure','event':event_id})
        if abs(seconds(point['quarter_beat'])-point['seconds_from_chart_start'])>2e-5:
            errors.append({'kind':'tempo_seconds_mismatch','event':event_id})
    for plural,kind in KINDS.items():
        for event in chart[plural]:
            if event['id'] in seen:errors.append({'kind':'duplicate_id','event':event['id']})
            seen.add(event['id'])
            a,z=event_points(kind,event)
            for point in (event['points'] if kind=='knob_path' else [a,z]):check_point(point,event['id'])
            if kind not in ('chip','slam') and z['quarter_beat']<=a['quarter_beat']:
                errors.append({'kind':'nonpositive_interval','event':event['id']})
            if kind=='knob_path' and any(y['quarter_beat']<=x['quarter_beat'] for x,y in zip(event['points'],event['points'][1:])):
                errors.append({'kind':'nonmonotonic_path','event':event['id']})
    for metric,plural in [('chip_count','chips'),('hold_start_count','holds'),('slam_count','slams')]:
        if sum(r[metric] for r in metrics['per_measure'])!=len(chart[plural]):errors.append({'kind':'partition_mismatch','field':metric})
    return errors

SCHEMA='''
PRAGMA foreign_keys=ON;
CREATE TABLE charts(id INTEGER PRIMARY KEY,chart_key TEXT NOT NULL UNIQUE,title TEXT NOT NULL,artist TEXT,difficulty TEXT,source_level REAL,source_url TEXT,review_status TEXT,metadata_json TEXT NOT NULL,analysis_json TEXT NOT NULL,chart_json TEXT NOT NULL);
CREATE TABLE measures(chart_id INTEGER NOT NULL,number INTEGER NOT NULL,start_q REAL NOT NULL,length_q REAL NOT NULL,meter_status TEXT,raw_json TEXT NOT NULL,PRIMARY KEY(chart_id,number),FOREIGN KEY(chart_id) REFERENCES charts(id));
CREATE TABLE tempo_events(chart_id INTEGER NOT NULL,seq INTEGER NOT NULL,measure INTEGER,beat_offset REAL,quarter_beat REAL,bpm REAL,raw_json TEXT NOT NULL,PRIMARY KEY(chart_id,seq),FOREIGN KEY(chart_id) REFERENCES charts(id));
CREATE TABLE events(chart_id INTEGER NOT NULL,id TEXT NOT NULL,kind TEXT NOT NULL,lane TEXT,knob TEXT,start_measure INTEGER,start_beat REAL,start_q REAL,end_measure INTEGER,end_beat REAL,end_q REAL,direction TEXT,raw_json TEXT NOT NULL,PRIMARY KEY(chart_id,id),FOREIGN KEY(chart_id) REFERENCES charts(id));
CREATE INDEX idx_events_kind ON events(chart_id,kind,start_q);
CREATE INDEX idx_events_lane ON events(chart_id,lane,start_q);
CREATE TABLE knob_points(chart_id INTEGER NOT NULL,path_id TEXT NOT NULL,seq INTEGER NOT NULL,measure INTEGER,beat_offset REAL,quarter_beat REAL,position REAL,raw_json TEXT NOT NULL,PRIMARY KEY(chart_id,path_id,seq),FOREIGN KEY(chart_id,path_id) REFERENCES events(chart_id,id));
CREATE TABLE measure_features(chart_id INTEGER NOT NULL,measure INTEGER NOT NULL,chip_count INTEGER,hold_start_count INTEGER,button_start_count INTEGER,onset_count INTEGER,slam_count INTEGER,max_chord INTEGER,button_start_rate REAL,button_move_count INTEGER,button_slam_count INTEGER,raw_json TEXT NOT NULL,PRIMARY KEY(chart_id,measure),FOREIGN KEY(chart_id,measure) REFERENCES measures(chart_id,number));
CREATE TABLE patterns(chart_id INTEGER NOT NULL,id TEXT NOT NULL,start_measure INTEGER,end_measure INTEGER,primary_label TEXT,secondary_json TEXT,evidence_json TEXT,status TEXT,PRIMARY KEY(chart_id,id),FOREIGN KEY(chart_id) REFERENCES charts(id));
CREATE TABLE sources(chart_id INTEGER NOT NULL,path TEXT NOT NULL,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL,PRIMARY KEY(chart_id,path),FOREIGN KEY(chart_id) REFERENCES charts(id));
CREATE VIEW chart_counts AS SELECT c.chart_key,c.title,c.source_level,e.kind,COUNT(*) AS object_count FROM charts c JOIN events e ON c.id=e.chart_id GROUP BY c.id,e.kind;
CREATE VIEW button_start_peaks AS SELECT c.title,c.source_level,f.measure,f.button_start_count,f.button_start_rate FROM charts c JOIN measure_features f ON c.id=f.chart_id WHERE f.button_start_count>0;
'''

def make_report(records):
    compact=[]
    for record in records:
        chart,analysis,metrics=record['chart'],record['analysis'],record['metrics']
        compact.append({'key':record['key'],'title':chart['song'],'artist':chart.get('artist'),
            'level':chart.get('displayed_level'),'bpm':sorted({t['bpm'] for t in chart['tempo_events']}),
            'source':chart['source_url'],'primary':primary(analysis),
            'summary':analysis.get('summary_ko',analysis.get('summary','')),
            'counts':{k:len(chart[k]) for k in KINDS},'measures':len(chart['measures']),
            'rows':metrics['per_measure'],'patterns':record['patterns'],
            'repetitions':metrics['same_lane_repetitions'][:5],'trills':metrics['singleton_trills'][:5],
            'limits':analysis.get('limits',analysis.get('interpretation_limits',[])),
            'totals':metrics['totals']})
    data=encoded(compact).replace('<','\\u003c')
    template=(Path(__file__).parent/'db-report-template.html').read_text(encoding='utf-8')
    (OUTPUT/'report.html').write_text(template.replace('__DATA__',data),encoding='utf-8')
    lines=['# SDVX 최고난도 4채보 DB · 특징 분석','',
        '수집·분석일: 2026-10-24 (Asia/Seoul). 원본: SDVX INDEX. 전곡 래스터 전사이며 사람 검토 전 상태를 유지한다. 출처의 최신 소수 레벨을 그대로 보존했다.','',
        '| 채보 | 출처 레벨 | BPM | 단타 | 홀드 객체 | 직각 | 주특징 |',
        '|---|---:|---:|---:|---:|---:|---|']
    for r in compact:lines.append(f"| [{r['title']}]({r['source']}) MXM | {r['level']} | {','.join(map(str,r['bpm']))} | {r['counts']['chips']} | {r['counts']['holds']} | {r['counts']['slams']} | {r['primary']} |")
    lines+=['','객체 수는 출처의 체인 수와 다르다. 노브 경로·이동구간·연결 수는 전사 분할 단위에도 영향을 받으므로 곡간 난도 비교 점수로 쓰지 않는다.','',
            '## 구간별 근거','']
    for r in compact:
        lines += [f"### {r['title']} MXM",'',r['summary'],'']
        for p in r['patterns']:
            raw=p['raw'];description=raw.get('description',raw.get('interpretation',raw.get('evidence','')))
            if not isinstance(description,str):description=encoded(description)
            a,z=p['start_measure'],p['end_measure']
            location=f'{a}마디' if a==z else f'{a}~{z}마디'
            lines.append(f"- **{location} · {p['primary']}**: {', '.join(p['secondary'])}. {description}")
        lines+=['',f"상세: [분석 JSON](../samples/{r['key']}/analysis.json), [전곡 이벤트](../samples/{r['key']}/full/chart-full.json), [검증](../samples/{r['key']}/validation.json).",'']
    lines+=['## 사용 및 재현','',
        '- `sdvx-patterns.sqlite`: 곡·마디·템포·이벤트·노브 점·마디별 지표·분류·출처 SHA256 테이블. 원래 JSON도 각 행에 보존한다.',
        '- `report.html`: 오프라인 비교·곡 선택·마디 지표·대표 반복/트릴 탐색.',
        '- `catalog.json`: 파일 경로 및 곡별 객체 수 색인.',
        '- `queries.sql`: 반복, 밀도, 특정 마디 및 패턴 검색 예제.',
        '- `python tools/build_chart_db.py`: 로컬 전사로부터 SQLite·보고서·검증·매니페스트 재생성.',
        '- 개별 채보를 다시 전사하려면 각 samples 폴더 README의 파이프라인을 사용한다.','',
        '## 검증과 해석 한계','',
        '네 곡 단타 3240개가 각 출처 chip_count 합계와 일치한다. 전곡 버튼 색상 픽셀과 노브 유효행의 미분류 잔여는 개별 검증에 기록한다. 통합 검증은 시간·템포 적분·ID·구간·마디별 합계·SQLite 무결성을 검사한다. 독립 감사는 audit JSON에 별도로 보존한다.','',
        '래스터 기반의 관찰이며 운지·강제 한손·개인별 체감 난이도·난이도 순위의 검증 결과가 아니다. 직각후 사선 시작시점 모호성, 마지막 빈 마디의 전체 박자 미확인, 오디오 offset 미확인은 남아 있다. 주분류는 플레이 입력 구조로, 계단 모양과 트릴·리듬은 보조 특징으로 구분했다.']
    (OUTPUT/'analysis-report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

def main():
    OUTPUT.mkdir(exist_ok=True)
    destination=database_path(OUTPUT/'sdvx-patterns.sqlite')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary=destination.with_name('sdvx-patterns.build.sqlite')
    if temporary.exists():temporary.unlink()
    con=sqlite3.connect(temporary)
    con.executescript(SCHEMA)
    records=[];validation=[]
    for chart_id,key in enumerate(KEYS,1):
        root=PROJECT/'samples'/key
        chart=read(root/'full/chart-full.json');song=read(root/'song.json');analysis=read(root/'analysis.json')
        metrics=measure_metrics(chart)
        (root/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),encoding='utf-8')
        patterns=observations(analysis)
        errors=validate_chart(chart,metrics)
        if errors:raise ValueError(encoded({'chart':key,'errors':errors[:20]}))
        con.execute('INSERT INTO charts VALUES(?,?,?,?,?,?,?,?,?,?,?)',(chart_id,key,chart['song'],chart.get('artist',song.get('artist')),'MXM',chart.get('displayed_level',song.get('level')),chart['source_url'],chart['review_status'],encoded(song),encoded(analysis),encoded(chart)))
        for m in chart['measures']:
            con.execute('INSERT INTO measures VALUES(?,?,?,?,?,?)',(chart_id,m['measure'],m['quarter_beat_start'],m['beats_per_measure'],m.get('meter_status'),encoded(m)))
        for i,t in enumerate(chart['tempo_events']):
            con.execute('INSERT INTO tempo_events VALUES(?,?,?,?,?,?,?)',(chart_id,i,t['measure'],t['beat_offset'],t['quarter_beat'],t['bpm'],encoded(t)))
        for plural,kind in KINDS.items():
            for event in chart[plural]:
                a,z=event_points(kind,event)
                con.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(chart_id,event['id'],kind,event.get('lane'),event.get('knob'),a['measure'],a['beat_offset'],a['quarter_beat'],z['measure'],z['beat_offset'],z['quarter_beat'],event.get('direction'),encoded(event)))
                if kind=='knob_path':
                    for n,p in enumerate(event['points']):con.execute('INSERT INTO knob_points VALUES(?,?,?,?,?,?,?,?)',(chart_id,event['id'],n,p['measure'],p['beat_offset'],p['quarter_beat'],p['position'],encoded(p)))
        for row in metrics['per_measure']:
            fields=['measure','chip_count','hold_start_count','button_start_count','onset_count','slam_count','max_chord','button_start_rate','button_move_count','button_slam_count']
            con.execute('INSERT INTO measure_features VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(chart_id,*[row[k] for k in fields],encoded(row)))
        for p in patterns:con.execute('INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?)',(chart_id,p['id'],p['start_measure'],p['end_measure'],p['primary'],encoded(p['secondary']),encoded(p['raw']),p['status']))
        for p in sorted((root/'source').glob('*.png')):
            con.execute('INSERT INTO sources VALUES(?,?,?,?)',(chart_id,str(p.relative_to(PROJECT)).replace('\\','/'),hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_size))
        validation.append({'chart':key,'errors':errors,'counts':{k:len(chart[k]) for k in KINDS},
            'measures':len(chart['measures']),'full_chart_schema_compatibility':'time_fields_checked',
            'feature_partitions_match':True,'source_validation':'../samples/'+key+'/validation.json'})
        records.append({'key':key,'chart':chart,'analysis':analysis,'metrics':metrics,'patterns':patterns})
    con.commit()
    integrity=con.execute('PRAGMA integrity_check').fetchone()[0]
    foreign_keys=con.execute('PRAGMA foreign_key_check').fetchall()
    tables={table:con.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ['charts','measures','events','knob_points','patterns','sources','measure_features']}
    con.close()
    assert integrity=='ok' and not foreign_keys
    temporary.replace(destination)
    result={'schema_version':'1.0.0','date':'2026-10-24','sqlite_integrity':integrity,'foreign_key_errors':foreign_keys,'table_counts':tables,'charts':validation,'difficulty_prediction_validated':False}
    (OUTPUT/'validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    catalog={'schema_version':'1.0.0','collected_date':'2026-10-24','database':'sdvx-patterns.sqlite','charts':[
        {'key':r['key'],'title':r['chart']['song'],'difficulty':'MXM','source_level':r['chart'].get('displayed_level'),
         'primary_classification':primary(r['analysis']),'counts':{k:len(r['chart'][k]) for k in KINDS},
         'chart_json':'../samples/'+r['key']+'/full/chart-full.json','analysis_json':'../samples/'+r['key']+'/analysis.json',
         'status':'raster_transcribed_pending_user_review','source_url':r['chart']['source_url']} for r in records]}
    (OUTPUT/'catalog.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding='utf-8')
    make_report(records)
    manifest={'schema_version':'1.0.0','rebuild':'python tools/build_chart_db.py','files':[
        {'path':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size}
        for p in sorted(OUTPUT.iterdir()) if p.is_file() and p.name!='manifest.json' and p.suffix in ('.sqlite','.json','.html','.md','.sql')]}
    (OUTPUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(encoded({'integrity':integrity,'tables':tables,'charts':[{k:v for k,v in c.items() if k in ('chart','counts','errors')} for c in validation]}))

if __name__=='__main__':main()
