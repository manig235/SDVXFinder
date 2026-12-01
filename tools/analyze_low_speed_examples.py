"""Preserve the user's clarified examples and distinguish input from readability."""
from pathlib import Path
import hashlib
import json

PROJECT=Path(__file__).resolve().parents[1]
EPS=1e-5

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def bpm_at(chart,point):
    return max((e for e in chart['tempo_events'] if e['quarter_beat']<=point['quarter_beat']+EPS),key=lambda e:e['quarter_beat'])['bpm']

def main():
    akasha=read(PROJECT/'samples/akasha-mxm/full/chart-full.json')
    feels=read(PROJECT/'samples/feels-seasickness-mxm/full/chart-full.json')
    assert {e['bpm'] for e in akasha['tempo_events']}=={180}
    fx=[e for e in akasha['chips'] if e['measure']==86 and e['lane'].startswith('FX')]
    fx += [{**h['start'],'lane':h['lane'],'id':h['id'],'kind':'hold_start'} for h in akasha['holds'] if h['start']['measure']==86 and h['lane'].startswith('FX')]
    fx.sort(key=lambda e:e['quarter_beat'])
    phrases=[]
    for a,z in [(0,4/3),(2,10/3)]:
        events=[e for e in fx if a-EPS<=e['beat_offset']<=z+EPS]
        assert len(events)==9
        assert all(abs(y['quarter_beat']-x['quarter_beat']-1/6)<EPS for x,y in zip(events,events[1:]))
        assert all(x['lane']!=y['lane'] for x,y in zip(events,events[1:]))
        phrases.append({'start_offset':a,'end_offset':z,'FX_input_count_including_terminal_hold_head':9,'event_ids':[e['id'] for e in events]})
    slams=sorted([s for s in feels['slams'] if s['measure']==42],key=lambda e:e['quarter_beat'])
    assert len(slams)==12 and abs(slams[0]['beat_offset'])<EPS
    assert abs(slams[-1]['beat_offset']-11/6)<EPS
    assert all(abs(y['quarter_beat']-x['quarter_beat']-1/6)<EPS for x,y in zip(slams,slams[1:]))
    assert bpm_at(feels,slams[0])==124
    assert any(t['measure']==43 and t['beat_offset']==0 and t['bpm']==248 for t in feels['tempo_events'])
    attachment=PROJECT/'samples/user-feedback/2026-10-24/low-speed-example.png'
    original=Path('C:/Users/Manig/AppData/Local/Temp/codex-clipboard-adf1cbfa-1cd4-4e77-b428-b8bbb5ebb309.png')
    assert hashlib.sha256(attachment.read_bytes()).digest()==hashlib.sha256(original.read_bytes()).digest()
    result={'schema_version':'1.0.0','recorded_date':'2026-10-24',
        'source':'user_relayed_feedback_then_explicit_scope_clarification',
        'user_statement':'Akasha 86~88마디, Feels sickness의42번 마디가 저속이라 인식이 어렵다는 얘기도 헀어',
        'user_clarification':'저속은 Feels 42마디, 아카샤는 복합 처리 사례',
        'difficulty_selection':'MXM selected from ongoing highest-chart context',
        'expert_consensus_received':False,'blind_prediction':False,
        'personal_weakness_reported':False,'difficulty_ranking':None,
        'attachment':{'path':'user-feedback/2026-10-24/low-speed-example.png',
            'sha256':hashlib.sha256(attachment.read_bytes()).hexdigest(),
            'matches':'Feels Seasickness MXM context around measures 40~44, including the printed 248 at measure 43'},
        'examples':[
            {'chart':'akasha-mxm','song':akasha['song'],'difficulty':'MXM','measures':[86,88],
             'source_url':akasha['source_url'],'chart_file':'akasha-mxm/full/chart-full.json',
             'user_classification':'복합 처리 사례','low_speed_reading_reported':False,
             'primary':'롱잡·BT·FX 복합 및 노브 전환',
             'secondary':['86마디 24분 FX-L·R 트릴','BT 롱노트 D→C→B / A→B→C 이동','트릴 끝 FX 롱 전환','87~88마디 노브·BT 홀드 복합'],
             'measured_evidence':{'bpm':180,'FX_interval_quarter_beats':1/6,
                 'FX_interval_ms':round(60000/180/6,6),'phrases':phrases,
                 'measure_86_BT_holds':[h for h in akasha['holds'] if h['start']['measure']==86 and h['lane'].startswith('BT')],
                 'tempo_changes_in_range':[]},
             'difficulty_hypothesis':'빠른 FX 트릴을 이어가는 동안 BT 유지 대상이 이동하고 마지막 FX 입력이 홀드로 바뀐다. 다음 마디는 노브와 BT 홀드를 함께 처리하는 형태로 전환된다.',
             'hypothesis_status':'assistant_raster_analysis_pending_user_review'},
            {'chart':'feels-seasickness-mxm','song':feels['song'],'difficulty':'MXM','measures':[42,42],
             'source_url':feels['source_url'],'chart_file':'feels-seasickness-mxm/full/chart-full.json',
             'user_classification':'저속 인식 난점 사례','low_speed_reading_reported':True,
             'primary':'저속 인식·양노브 직각 연쇄',
             'secondary':['전반 24분 직각 12개','후반 BT 롱·FX 복합','43마디 시작 248 BPM 복귀'],
             'measured_evidence':{'bpm':124,'low_tempo_region':[40,42],
                 'return_to_248':{'measure':43,'beat_offset':0},
                 'slam_count':len(slams),'slam_offsets':[s['beat_offset'] for s in slams],
                 'slam_interval_quarter_beats':1/6,'slam_interval_ms':round(60000/124/6,6),
                 'slam_ids':[s['id'] for s in slams],
                 'BT_hold_starts':[h['id'] for h in feels['holds'] if h['start']['measure']==42]},
             'display_context':{'hi_speed_multiplier':None,'scroll_mode':None,
                 'game_scroll_events':None,'actual_screen_spacing':None,
                 'conditional_relative_scroll_speed':{'ratio':124/248,
                     'condition':'Only if the same multiplier is retained and game scroll speed is proportional to chart BPM. This is not an observed player setting.'},
                 'source_raster_pixels_per_quarter':96,
                 'raster_warning':'SDVX INDEX expands raster resolution independently; this pixel spacing does not measure in-game visibility.'},
             'difficulty_hypothesis':'사용자가 전해 준 저속 판독의 어려움을 기록한다. 전반 직각은 약 81ms 간격이며, 낮은 BPM만으로 입력 부담이 작다고 판단할 수 없다. 표시 속도와 실제 입력 간격을 별도 축으로 다룬다.',
             'hypothesis_status':'reading_difficulty_reported_by_user_motor_and_display_mechanisms_pending_review'}],
        'model_design':{'separate_axes':['motor_input_structure','visual_readability','tempo_or_control_transition'],
            'preserve':['music_time_in_beats_and_seconds','button_and_knob_events','tempo_events','scroll_events_if_available','player_display_settings_if_available'],
            'practice_selection':'Distinguish reduced input-speed practice from low-scroll reading practice; the user goal determines which should be matched.'},
        'limits':['No numerical difficulty score or player-wide agreement was inferred.',
            'The user relayed opinions; neither example is a newly reported personal weakness.',
            'Actual visual spacing cannot be inferred from BPM or SDVX INDEX raster spacing alone.',
            'Source-transcribed knob continuity and post-slam onset uncertainties remain documented in each validation file.']}
    timing_feedback=PROJECT/'samples/user-feedback/2026-10-24/near-timing-feedback.json'
    if timing_feedback.exists():
        timing=read(timing_feedback)
        result['model_design']['timing_discrimination']={
            'main_point':timing['main_point'],
            'feedback_file':str(timing_feedback.relative_to(PROJECT)).replace('\\','/'),
            'proposed_measurements':timing['proposed_measurements'],
            'numeric_threshold_ms':None,'difficulty_weight':None,
            'implementation_status':timing['implementation_status'],
            'specific_event_pairs_confirmed':False}
    save(PROJECT/'samples/low-speed-and-compound-examples.json',result)
    for example in result['examples']:
        key=example['chart']
        analysis={'schema_version':'1.0.0','song':example['song'],'difficulty':'MXM',
            'source_url':example['source_url'],'review_status':'assistant_hypotheses_pending_user_review',
            'primary_classification':example['primary'],'user_hint_seen_before_analysis':True,
            'summary_ko':example['difficulty_hypothesis'],'sections':[{
                'id':key+'-user-reference','measures':example['measures'],'primary':example['primary'],
                'secondary':example['secondary'],'description':example['difficulty_hypothesis'],
                'evidence':example['measured_evidence'],'status':example['hypothesis_status']}],
            'human_difficulty_labels':[],'difficulty_ranking':None,'limits':result['limits']}
        save(PROJECT/'samples'/key/'analysis.json',analysis)
    knowledge_path=PROJECT/'pattern-knowledge.json'
    knowledge=read(knowledge_path)
    lesson={'id':'separate-low-scroll-reading-from-compound-input-load',
        'recorded_date':'2026-10-24','source':'explicit_user_clarification_and_relayed_feedback',
        'observation':'사용자는 Λkasha 86~88마디는 복합 처리 사례이며, 저속으로 인식하기 어렵다는 설명은 Feels Seasickness MXM 42마디에 해당한다고 명확히 구분했다.',
        'reusable_rule':'처리 배열의 난도와 저속 판독 부담을 분리한다. 음악적 BPM, 실제 입력 간격, 게임 스크롤·배속 설정, 분석용 이미지의 픽셀 간격을 서로 다른 정보로 보존한다.',
        'application_boundary':'Λkasha 86~88을 저속 사례로 기록하지 않는다. 전달받은 의견을 전문가 합의나 사용자 본인의 실패 원인으로 바꾸지 않는다. 게임의 화면상 밀도는 실제 스크롤·배속 정보 없이 확정하지 않는다. SDVX INDEX의 확대 비율은 게임 스크롤 속도가 아니다.',
        'evidence_file':'samples/low-speed-and-compound-examples.json'}
    existing={x['id'] for x in knowledge['lessons']}
    if lesson['id'] not in existing:knowledge['lessons'].append(lesson)
    save(knowledge_path,knowledge)
    print(json.dumps({'user_clarification_preserved':True,'akasha_FX_ms':round(60000/180/6,3),
        'feels_42_BPM':124,'feels_42_slams':12,'feels_42_slam_ms':round(60000/124/6,3),
        'actual_display_settings':'unknown','checks':'passed'}))

if __name__=='__main__':main()
