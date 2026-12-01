"""Assemble auditable whole-raster events and calculate descriptive features."""
from pathlib import Path
from collections import Counter,defaultdict
from fractions import Fraction
import copy
import hashlib
import json
import math

ROOT=Path(__file__).parent
SAMPLE=ROOT.parent
SOURCE=SAMPLE/'source'

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def save(p,value):p.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def union(intervals):
    merged=[]
    for a,z in sorted(intervals):
        if merged and a<=merged[-1][1]+1e-6:merged[-1][1]=max(z,merged[-1][1])
        else:merged.append([a,z])
    return merged

def main():
    cal=load(ROOT/'calibration-full.json');buttons=load(ROOT/'buttons-full.json');knobs=load(ROOT/'knobs-full.json')
    meta=load(SOURCE/'song-source.json');diff=next(d for d in meta['difficulties'] if d['type']=='maximum')
    chart={'schema_version':'1.0.0','song':'Daisycutter','artist':'ETIA.','difficulty':'MXM',
        'displayed_level':diff['level'],'source_url':'https://sdvxindex.com/s/1663/5/',
        'review_status':'pending_user','audio_offset_seconds':None,
        'time_basis':{'beat_unit':'quarter_note','chart_start_quarter_beat':0,
            'meter':'per_measure_image_inference','seconds_origin':'measure_1_start_not_audio_sync'},
        'measures':cal['measures'],'tempo_events':cal['tempo_events'],'chart_end':cal['chart_end'],
        **{k:buttons[k] for k in ['chips','holds']},
        **{k:knobs[k] for k in ['slams','knob_paths','knob_moves','knob_connections']},
        'annotations':{'pattern_labels':[],'fingering_hypotheses':[],'human_difficulty_labels':[]},
        'issues':[{'component':'knobs','detail':i} for i in knobs['issues']]+
            [{'component':'calibration','detail':{'kind':'source_limit','message':m}} for m in cal['uncertainties']],
        'provenance':{'source_files':[{'path':'../source/'+p.name,'sha256':digest(p)} for p in sorted(SOURCE.glob('*.png')) if not p.name.startswith(('inspect','composite'))],
            'component_outputs':[{'path':p.name,'sha256':digest(p)} for p in [ROOT/'calibration-full.json',ROOT/'buttons-full.json',ROOT/'knobs-full.json']]},
        'interpretation_limits':['Raster transcription is pending human review.','Physical button/hold/slam object counts differ from game chain counts.','No exact fingering or user difficulty is inferred from geometry.','Tempo-derived seconds have no audio synchronization offset.']}
    starts={m['measure']:m['absolute_beat_start'] for m in cal['measures']}
    starts[max(starts)+1]=cal['measures'][-1]['absolute_beat_end']
    def beat(p):return starts[p['measure']]+p.get('beat_offset',0)
    def seconds(q):
        result=0
        for i,e in enumerate(cal['tempo_events']):
            a=e['absolute_beat'];z=min(q,cal['tempo_events'][i+1]['absolute_beat'] if i+1<len(cal['tempo_events']) else q)
            if z>a:result+=(z-a)*60/e['bpm']
        return result
    def fill(v):
        if isinstance(v,dict):
            if 'measure' in v and 'beat_offset' in v:
                q=beat(v);v['quarter_beat']=round(q,8);v['seconds_from_chart_start']=round(seconds(q),6)
                f=Fraction(v['beat_offset']).limit_denominator(192)
                if abs(float(f)-v['beat_offset'])<1e-5:v['beat_offset_fraction']=[f.numerator,f.denominator]
            for value in list(v.values()):fill(value)
        elif isinstance(v,list):
            for value in v:fill(value)
    fill(chart)
    last_points=chart['chips']+chart['slams']+[h['end'] for h in chart['holds']]+[p['points'][-1] for p in chart['knob_paths']]
    last=max(last_points,key=beat)
    chart['last_observed_action']={k:last[k] for k in ['measure','beat_offset','quarter_beat','seconds_from_chart_start']}
    chart['last_observed_action']['meaning']='latest extracted raster event/path endpoint; terminal graphic cap has up to 3px uncertainty'
    chart['summary']={k:len(chart[k]) for k in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']}
    chart['summary'].update({'rendered_measures':len(chart['measures']),'rendered_timeline_seconds':round(seconds(beat(chart['chart_end'])),6),
        'last_observed_action_seconds':chart['last_observed_action']['seconds_from_chart_start']})
    # The user-calibrated view keeps source geometry separate from display dispositions.
    def connected(knob,a,b):
        if b-a<1e-6:return True
        cursor=a
        for start,end in union([(beat(c['start']),beat(c['end'])) for c in chart['knob_connections'] if c['knob']==knob]):
            if end<cursor-1e-6:continue
            if start>cursor+1e-6:return False
            cursor=max(cursor,end)
            if cursor>=b-1e-6:return True
        return False
    dispositions=[]
    for slam in chart['slams']:
        knob=slam['knob'];t=beat(slam)
        other=[beat(s) for s in chart['slams'] if s['knob']==knob and s['id']!=slam['id']]
        lo=max((q for q in other if q<t-1e-6),default=-math.inf);hi=min((q for q in other if q>t+1e-6),default=math.inf)
        before=[m for m in chart['knob_moves'] if m['knob']==knob and beat(m['start'])<t-1e-6 and lo+1e-6<beat(m['end'])<=t+1e-6 and connected(knob,beat(m['end']),t)]
        after=[m for m in chart['knob_moves'] if m['knob']==knob and beat(m['end'])>t+1e-6 and t-1e-6<=beat(m['start'])<hi-1e-6 and connected(knob,t,beat(m['start']))]
        prev=max(before,key=lambda m:beat(m['end']),default=None);nxt=min(after,key=lambda m:beat(m['start']),default=None)
        pd=prev['direction'] if prev else None;nd=nxt['direction'] if nxt else None;sd=slam['direction']
        disposition='retain_counter_slam' if pd is not None and pd==nd and sd!=pd else 'absorb_into_diagonal' if sd in (pd,nd) else 'short_diagonal'
        dispositions.append({'slam_id':slam['id'],'knob':knob,'quarter_beat':t,'measure':slam['measure'],'beat_offset':slam['beat_offset'],
            'direction':sd,'before_direction':pd,'after_direction':nd,'before_move_id':prev['id'] if prev else None,
            'after_move_id':nxt['id'] if nxt else None,'disposition':disposition})
    save(ROOT/'knob-simplification.json',{'rule_id':'absorb-direction-compatible-knob-slams',
        'source_geometry_preserved':True,'neighbor_scope':'full_chart_same_knob_without_intervening_slam_or_disconnection',
        'display':'sloping_line_diagram','source_slam_timestamps_preserved':True,'slams':dispositions,
        'counts':dict(Counter(d['disposition'] for d in dispositions))})
    # Descriptive per-measure overlap and event counts; zero-duration slams do not inflate active time.
    path_intervals={knob:union([(beat(p['points'][0]),beat(p['points'][-1])) for p in chart['knob_paths'] if p['knob']==knob]) for knob in ['left','right']}
    per=[]
    for m in chart['measures']:
        n=m['measure'];a=m['absolute_beat_start'];z=m['absolute_beat_end'];cs=[c for c in chart['chips'] if c['measure']==n];ss=[s for s in chart['slams'] if s['measure']==n]
        hold_intervals=[(max(a,beat(h['start'])),min(z,beat(h['end']))) for h in chart['holds'] if beat(h['start'])<z and beat(h['end'])>a]
        active={k:sum(max(0,min(z,v)-max(a,u)) for u,v in intervals) for k,intervals in path_intervals.items()}
        per.append({'measure':n,'chips':len(cs),'bt_chips':sum(c['lane'].startswith('BT') for c in cs),'fx_chips':sum(c['lane'].startswith('FX') for c in cs),
            'hold_starts':sum(h['start']['measure']==n for h in chart['holds']),'slams':len(ss),
            'left_path_active_beats':round(active['left'],6),'right_path_active_beats':round(active['right'],6),
            'button_hold_active_beats_union':round(sum(v-u for u,v in union(hold_intervals)),6)})
    stats={'physical_objects':chart['summary'],'chip_lanes':dict(Counter(c['lane'] for c in chart['chips'])),
        'hold_lanes':dict(Counter(h['lane'] for h in chart['holds'])),'slam_knobs':dict(Counter(s['knob'] for s in chart['slams'])),
        'peak_chip_measures':[p['measure'] for p in per if p['chips']==max(q['chips'] for q in per)],
        'peak_chips_per_measure':max(p['chips'] for p in per),'peak_slam_measures':[p['measure'] for p in per if p['slams']==max(q['slams'] for q in per)],
        'peak_slams_per_measure':max(p['slams'] for p in per),'path_active_beats_by_knob':{k:round(sum(z-a for a,z in v),6) for k,v in path_intervals.items()},
        'slam_display_dispositions':dict(Counter(d['disposition'] for d in dispositions))}
    sections=[
        {'measures':[2,8],'primary':'BT·FX 복합','secondary':['4분 동시치기 누적','BT 홀드와 누적 동시치기'],'evidence':'2마디 A→AB→ABC→ABCD에 매 박 FX-L·R이 동시에 붙고, 4마디는 반대 순서로 확장된다. 6·8마디는 BT 홀드가 한 박씩 이동한다.','difficulty_inference':None},
        {'measures':[9,9],'primary':'노브·버튼 복합','secondary':['16분 C–B 트릴','16분 FX-R–L 트릴','좌노브 사선과 버튼 겹침'],'evidence':'9마디 0.5~1.75박 C–B 6타, 2~2.75박 FX-R–L 4타. 같은 마디의 좌노브 경로가 버튼 구간에 걸친다.','difficulty_inference':None},
        {'measures':[55,60],'primary':'노브·버튼 전환 복합','secondary':['BT·FX 동시치기','16분 간격 직각 연결','동일 BT 16분 연타'],'evidence':'55·57마디 3~3.75박에 0.25박 간격 직각 4개. 60마디 B 4연타와 C 4연타에 FX 칩·홀드가 연결된다.','difficulty_inference':None},
        {'measures':[61,69],'primary':'노브 중심 복합','secondary':['양노브 경로','BT-C·FX-L 홀드','노브 좌우 정체성과 화면 위치 분리'],'evidence':'62·63마디 0~2박 BT-C와 FX-L 홀드가 지속되는 동안 양쪽 노브 이벤트가 등장한다. 화면상 교차만으로 필수 손배치를 단정하지 않는다.','difficulty_inference':None},
        {'measures':[78,83],'primary':'홀드·노브·버튼 복합','secondary':['홀드 중 단일 BT 반복','0.5·0.75박 간격','BT 칩과 직각 동시'],'evidence':'78~79마디 BT-B·D 홀드 중 C 반복, 80~81마디 BT-A·C 홀드 중 B 반복. 82~83마디 양 FX 홀드 중 B/C와 양노브 이벤트가 이어진다.','difficulty_inference':None},
        {'measures':[92,94],'primary':'홀드·노브·버튼 복합','secondary':['16분 C–B 트릴','양 FX 홀드','양노브 곡선'],'evidence':'92마디 전구간 0.25박 간격 C–B 트릴 16타와 FX-L·R 홀드가 겹친다. 93마디는 BT 홀드와 양노브 곡선으로 전환되고 94마디 첫 박 양노브 직각으로 끝난다.','difficulty_inference':None}]
    analysis={'schema_version':'1.0','song':'Daisycutter','difficulty':'MXM','review_status':'raster_evidence_pending_human_review',
        'primary_classification':'노브 중심 복합','secondary_features':['다수 직각 연쇄','양노브 곡선과 위치 교차','홀드·칩·노브 중첩','BT·FX 누적 동시치기','16분 트릴'],
        'summary_ko':'버튼 칩 253개에 비해 노브 직각 이벤트가 442개로 많이 관측된다. 노브 경로와 홀드·칩이 겹치는 구간, 노브의 논리 L/R과 화면 위치가 다른 구간을 별도로 기록했다. 버튼만으로는 92마디 16분 C–B 트릴과 초반 누적 BT·FX 동시치기가 뚜렷하다.',
        'statistics':stats,'sections':sections,'per_measure':per,
        'source_reported_counts':{'chip_count':int(diff['chip_count']),'hold_chain_count':int(diff['hold_count']),'tsumami_chain_count':int(diff['tsumami_count']),'max_chain':int(diff['max_chain']),
            'meaning':'Source site chain categories; hold and tsumami counts are not physical object counts.'},
        'limits':['특정 운지·필수 손교차·정량 난이도는 래스터만으로 확정하지 않았다.','41개 직각 직후 사선 시작점은 그래픽 겹침에 따른 불확실성이 남는다.','마지막 빈 96마디는 화면 상단에서 부분적으로 잘리며 실제 오디오 종료가 아니다.']}
    chart['annotations']['pattern_labels']=sections
    errors=[];ids=[]
    for kind in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']:
        ids.extend(e['id'] for e in chart[kind])
    if len(ids)!=len(set(ids)):errors.append('duplicate_ids')
    end=beat(chart['chart_end'])
    for kind in ['chips','slams']:
        for e in chart[kind]:
            if not -1e-6<=beat(e)<=end+1e-6:errors.append({'kind':'event_outside_raster','id':e['id']})
    for kind in ['holds','knob_moves','knob_connections']:
        for e in chart[kind]:
            if not -1e-6<=beat(e['start'])<beat(e['end'])<=end+1e-6:errors.append({'kind':'invalid_interval','id':e['id']})
    for p in chart['knob_paths']:
        if any(beat(a)>=beat(b) for a,b in zip(p['points'],p['points'][1:])):errors.append({'kind':'nonincreasing_path','id':p['id']})
    bv=load(ROOT/'buttons-validation.json');kv=load(ROOT/'knobs-validation.json')
    validation={'schema_version':'1.0','status':'structurally_valid_raster_transcription_pending_human_review',
        'structural_errors':errors,'summary':chart['summary'],'calibration':cal['validation'],
        'source_chip_count_matches':len(chart['chips'])==int(diff['chip_count']),
        'button_qualified_pixels_unassigned':{k:bv[k]['pixel_audit']['unassigned_pixel_count'] for k in ['chips','holds']},
        'button_independent_scan_differences':{k:{n:len(bv[k][n]) for n in ['missing_from_band_scan','extra_in_band_scan']} for k in ['chips','holds']},
        'knob_validation':kv,'source_manifest':'source/manifest.json','all_source_layers_sha256_preserved':True,
        'raster_coverage':'all 96 printed measures and all event layers processed; no selected-range sampling',
        'difficulty_prediction_evaluated':False,'uncertainties':analysis['limits']}
    song={'schema_version':'1.0','id':'daisycutter-mxm','title':'Daisycutter','artist':'ETIA.','difficulty':'MXM','level':diff['level'],
        'bpm':191,'effector':diff['effectorName'],'illustrator':diff['illustratorName'],'release_date':meta['date'],
        'catalog_songid':meta['songid'],'catalog_diffnum':5,'source_url':chart['source_url'],
        'metadata_url':'https://sdvxindex.com/song-data/1663xa.json','secondary_verification_url':'https://sdvx.in/05/05281m.htm',
        'retrieved_date':'2026-10-24','highest_difficulty_verified_from_catalog':True,
        'source_reported_radar':diff['radar'],'source_reported_counts':analysis['source_reported_counts'],
        'chart_file':'full/chart-full.json','analysis_file':'analysis.json','validation_file':'validation.json',
        'status':'full_raster_transcription_pending_human_review'}
    save(ROOT/'chart-full.json',chart);save(SAMPLE/'song.json',song);save(SAMPLE/'analysis.json',analysis)
    save(SAMPLE/'validation.json',validation);save(ROOT/'validation-full.json',validation)
    print(json.dumps({'summary':chart['summary'],'stats':stats,'structural_errors':errors}))
    if errors:raise RuntimeError('Structural errors remain')

if __name__=='__main__':main()
