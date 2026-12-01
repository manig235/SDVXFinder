"""Measured event features and explicitly scoped Korean pattern observations."""
from pathlib import Path
from collections import Counter,defaultdict
from fractions import Fraction
import hashlib
import importlib.util
import json

ROOT=Path(__file__).parent
FULL=ROOT/'full'
def read(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')

def main():
    raw=read(ROOT/'source/song-detail.json');meta=next(d for d in raw['difficulties'] if d['type']=='maximum')
    song={'schema_version':'1.0','id':'dyscontrolled-galaxy-mxm','title':raw['title'],'artist':raw['artist'],'difficulty':'MXM','difficulty_type':'maximum','level':meta['level'],'displayed_level':meta['level'],'bpm_text':raw['bpm'],'release_date':raw['date'],'version':raw['version'],'effector':meta['effectorName'],'illustrator':meta['illustratorName'],'source_url':'https://sdvxindex.com/s/1103/5/','source_metadata_url':'https://sdvxindex.com/song-data/1103xa.json','source_layer_base':'https://sdvxindexasset.com/img/1103_dyscontrolled_galaxy_kameria/1103_dyscontrolled_galaxy_kameria_5m_xl_columns/','retrieved_date':'2026-10-24','source_counts':{k:int(meta[k]) for k in ['chip_count','hold_count','tsumami_count','max_chain','max_exscore']},'source_radar':meta['radar'],'count_semantics':'Source hold_count and tsumami_count are chain contributions; extracted holds/slams/paths are physical or raster objects. Do not compare these directly.','review_status':'raster_automatically_validated_pending_human_review'}
    save(ROOT/'song.json',song)
    chart=read(FULL/'chart-full.json');chips=chart['chips'];holds=chart['holds'];slams=chart['slams']
    from rebuild_connections import connections_from_raster
    cal=read(FULL/'calibration-full.json')
    chart['knob_connections']=connections_from_raster(chart,cal,ROOT/'source')
    chart['summary']['knob_connections']=len(chart['knob_connections'])
    save(FULL/'connection-alpha-evidence.json',{'method':'uninterrupted original same-knob alpha rows; endpoints use existing musical timestamps','connections':chart['knob_connections']})
    all_times=[e['quarter_beat'] for e in chips+slams]+[h['end']['quarter_beat'] for h in holds]+[p['points'][-1]['quarter_beat'] for p in chart['knob_paths']]
    last=max(all_times);last_measure=int(last//4)+1;last_offset=last%4
    chart['last_observed_action']={'measure':last_measure,'beat_offset':last_offset,'quarter_beat':last,'seconds_from_chart_start':round(last*60/161,6),'quality':'maximum_extracted_object_endpoint_not_audio_sync'}
    chart['summary']['last_observed_action_seconds']=chart['last_observed_action']['seconds_from_chart_start']
    chart['retrieved_date']='2026-10-24';chart['source_counts']=song['source_counts']
    by_onset=defaultdict(list)
    for c in chips:by_onset[c['quarter_beat']].append(c)
    onsets=sorted(by_onset)
    interval_hist=Counter()
    for a,b in zip(onsets,onsets[1:]):
        dt=b-a;f=Fraction(dt).limit_denominator(192)
        interval_hist[str(f) if abs(float(f)-dt)<2e-6 else str(round(dt,6))]+=1
    one_second=161/60
    windows=[]
    for c in chips:
        q=c['quarter_beat'];local=[e for e in chips if q-1e-8<=e['quarter_beat']<q+one_second-1e-8]
        windows.append((len(local),q))
    peak=max(n for n,q in windows)
    peak_starts=sorted({q for n,q in windows if n==peak})
    hold_overlap=[c for c in chips if c['lane'].startswith('BT') and any(h['lane'].startswith('FX') and h['start']['quarter_beat']<=c['quarter_beat']<h['end']['quarter_beat'] for h in holds)]
    compound_onsets=[{'quarter_beat':q,'measure':int(q//4)+1,'beat_offset':q%4,'lanes':[e['lane'] for e in es],'event_ids':[e['id'] for e in es]} for q,es in sorted(by_onset.items()) if any(e['lane'].startswith('BT') for e in es) and any(e['lane'].startswith('FX') for e in es)]
    simultaneous=[{'quarter_beat':q,'chip_ids':[e['id'] for e in es],'slam_ids':[s['id'] for s in slams if abs(s['quarter_beat']-q)<1e-7]} for q,es in sorted(by_onset.items()) if any(abs(s['quarter_beat']-q)<1e-7 for s in slams)]
    per=[]
    for m in chart['measures']:
        n=m['measure'];q=m['quarter_beat_start'];z=q+m['beats_per_measure']
        cs=[c for c in chips if c['measure']==n];ss=[s for s in slams if s['measure']==n]
        hs=[h for h in holds if h['start']['quarter_beat']<z and h['end']['quarter_beat']>q]
        per.append({'measure':n,'chips':len(cs),'bt_chips':sum(c['lane'].startswith('BT') for c in cs),'fx_chips':sum(c['lane'].startswith('FX') for c in cs),'holds_starting':sum(h['start']['measure']==n for h in holds),'holds_active':len(hs),'slams':len(ss),'simultaneous_bt_fx_chip_onsets':sum(e['measure']==n for e in compound_onsets)})

    # Strict same-lane runs: equal spacing <=1/2 beat, >=3 chips; other lanes may coexist.
    jacks=[]
    for lane in ['BT-A','BT-B','BT-C','BT-D','FX-L','FX-R']:
        events=sorted([e for e in chips if e['lane']==lane],key=lambda e:e['quarter_beat']);i=0
        while i<len(events)-2:
            dt=events[i+1]['quarter_beat']-events[i]['quarter_beat'];j=i+1
            if dt<=.5+1e-7:
                while j+1<len(events) and abs(events[j+1]['quarter_beat']-events[j]['quarter_beat']-dt)<1e-6:j+=1
            if j-i>=2:
                es=events[i:j+1];jacks.append({'lane':lane,'start':{k:es[0][k] for k in ['measure','beat_offset','quarter_beat']},'end':{k:es[-1][k] for k in ['measure','beat_offset','quarter_beat']},'chip_count':len(es),'interval_beats':round(dt,6),'event_ids':[e['id'] for e in es]});i=j
            else:i+=1
    # Strict BT two-lane trills: one BT at every onset, constant interval, >=6.
    bt_onsets=defaultdict(list)
    for e in chips:
        if e['lane'].startswith('BT'):bt_onsets[e['quarter_beat']].append(e)
    rows=sorted(bt_onsets.items());trills=[];i=0
    while i<len(rows)-5:
        a,aa=rows[i];b,bb=rows[i+1];dt=b-a
        if len(aa)!=1 or len(bb)!=1 or aa[0]['lane']==bb[0]['lane'] or dt>.5+1e-7:i+=1;continue
        lanes=[aa[0]['lane'],bb[0]['lane']];j=i+1
        while j+1<len(rows):
            q,es=rows[j+1]
            if len(es)!=1 or es[0]['lane']!=lanes[(j+1-i)%2] or abs(q-rows[j][0]-dt)>1e-6:break
            j+=1
        if j-i+1>=6:
            es=[rows[k][1][0] for k in range(i,j+1)];trills.append({'primary':'트릴','lanes':lanes,'start':{k:es[0][k] for k in ['measure','beat_offset','quarter_beat']},'end':{k:es[-1][k] for k in ['measure','beat_offset','quarter_beat']},'chip_count':len(es),'interval_beats':round(dt,6),'event_ids':[e['id'] for e in es]});i=j
        else:i+=1
    patterns=[]
    def label(identifier,primary,secondary,measures,description,ids):
        patterns.append({'id':identifier,'primary':primary,'secondary':secondary,'measures':measures,'description':description,'evidence_event_ids':ids,'basis':'direct_computation_from_raster_transcription','review_status':'pending_human_review','difficulty_numeric_weight':None,'fingering':None})
    for n in [16,54]:
        cs=[c for c in chips if c['measure']==n and c['beat_offset']<2]
        hs=[h for h in holds if h['start']['measure']==n and h['lane'].startswith('FX') and h['start']['beat_offset']==0]
        assert len(cs)==16 and len(hs)==2
        label(f'fx-hold-staircase-{n}','BT·FX 복합',['32분 왕복계단','양 FX 홀드 병행'],[n],f'{n}마디 첫 2박 동안 FX-L·FX-R 홀드를 유지하는 구절에 BT 16개가 0.125박 간격으로 놓인다. BT 배열 C–B–A–B–C–D–C–B–A–B–C–D–C–B–A–B. FX가 같은 구절에 포함되므로 주분류는 BT·FX 복합으로 둔다.',[e['id'] for e in cs+hs])
    t18=next(t for t in trills if t['start']['measure']==18)
    label('trill-m18','트릴',['16분 B–C 트릴'],[18],'18마디 0~2박에 BT-B와 BT-C가 0.25박 간격으로 9개 반복된다. 운지는 추정하지 않는다.',t18['event_ids'])
    for n in [81,82,83,84]:
        cs=[c for c in chips if c['measure']==n];bt=[c for c in cs if c['lane'].startswith('BT')];fx=[c for c in cs if c['lane'].startswith('FX') and abs(c['beat_offset']*8-round(c['beat_offset']*8))<1e-6 and abs(c['beat_offset']*4-round(c['beat_offset']*4))>1e-6]
        assert fx
        label(f'jack-insert-{n}','BT·FX 복합',['16분 BT 연타','32분 위치 FX 끼워넣기','BT 동시치기' if n>=83 else '단일 BT'],[n],f'{n}마디의 BT 연타/동시치기 사이에 FX가 16분 격자의 중간인 0.125박 위치로 들어간다. 이 마디에서 해당 FX는 {len(fx)}개이며, 각 삽입 전후에는 0.125박 간격이 생긴다.',[e['id'] for e in bt+fx])
    for a,z in [(10,15),(48,53)]:
        cs=[c for c in chips if a<=c['measure']<=z]
        ss=[s for s in slams if a<=s['measure']<=z]
        label(f'knob-buttons-{a}-{z}','노브·버튼 복합',['32분 BT 계단','FX 리듬','직각 노브 병행'],list(range(a,z+1)),f'{a}~{z}마디에는 0.125박 간격 BT 계단, FX 단타와 노브 직각 {len(ss)}개가 같은 구간에 배치된다. 정확한 동시성은 이벤트 시각으로 확인하고 손 배치는 추정하지 않는다.',[e['id'] for e in cs+ss])
    n=33;ss=[s for s in slams if s['measure']==n]
    label('slams-m33','노브·버튼 복합',['12개 직각 노브','짧은 32분 BT 계단'],[33],'33마디에는 노브 직각이 12개이며, BT A–B–C 및 D–C–B 세 음 묶음이 각각 0.125박 간격으로 나온다.',[s['id'] for s in ss]+[c['id'] for c in chips if c['measure']==n])
    chart['annotations']['pattern_labels']=patterns
    save(FULL/'chart-full.json',chart)

    # Use the shared full-chart, same-knob contextual simplification rule unchanged.
    spec=importlib.util.spec_from_file_location('simplify',ROOT/'simplify_rule.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    classified=[{k:s[k] for k in ['id','knob','measure','beat_offset','quarter_beat','direction']}|mod.classify_slam(chart,s) for s in slams]
    simplification={'schema_version':'1.0','rule_id':'absorb-direction-compatible-knob-slams','source_file':'full/chart-full.json','source_sha256':hashlib.sha256((FULL/'chart-full.json').read_bytes()).hexdigest(),'preserves_original_geometry':True,'neighbor_scope':'full_chart_same_knob_same_connection_no_intervening_slam','display':'sloping_line_diagram; only retain_counter_slam stays horizontal; short_diagonal has no musical duration','counts':dict(Counter(s['disposition'] for s in classified)),'slams':classified}
    simplification['knowledge_sha256']=hashlib.sha256((ROOT.parents[1]/'pattern-knowledge.json').read_bytes()).hexdigest()
    save(ROOT/'knob-simplification.json',simplification)
    analysis={'schema_version':'1.0','song':song['title'],'difficulty':'MXM','level':song['level'],'analysis_date':'2026-10-24','status':'computed_raster_features_pending_human_review','coverage':{'complete_rendered_source':True,'rendered_measures':90,'full_measures_with_confirmed_grid':89,'partial_empty_tail_measure':90,'last_extracted_action':chart['last_observed_action'],'audio_synchronized':False},'summary_ko':'BPM 161의 32분 BT 계단, FX 홀드를 포함한 BT·FX 복합, 후반 16분 BT 연타 사이의 32분 FX 삽입, 직각 노브와 버튼의 병행이 관찰된다. 이 수치는 입력 구조의 기록이며 체감 난이도 순위나 운지의 판정은 포함하지 않는다.','statistics':{'object_counts':chart['summary'],'chips_by_lane':dict(Counter(e['lane'] for e in chips)),'holds_by_lane':dict(Counter(e['lane'] for e in holds)),'slams_by_knob':dict(Counter(e['knob'] for e in slams)),'bt_chip_count':sum(c['lane'].startswith('BT') for c in chips),'fx_chip_count':sum(c['lane'].startswith('FX') for c in chips),'distinct_chip_onsets':len(onsets),'max_chip_chord_size':max(map(len,by_onset.values())),'adjacent_chip_onset_intervals_quarter_beats':dict(interval_hist),'bt_chips_during_fx_holds':len(hold_overlap),'simultaneous_bt_fx_chip_onsets':len(compound_onsets),'chip_onsets_coincident_with_slam':len(simultaneous),'peak_one_second_chip_count':peak,'peak_one_second_window_start_quarter_beats':peak_starts,'peak_window_definition':'half-open [chip onset, onset + 1 second); physical chip objects only; chords count each lane','knob_simplification_dispositions':simplification['counts']},'patterns':patterns,'computed_detections':{'same_lane_equal_interval_runs':jacks,'strict_two_lane_bt_trills':trills,'simultaneous_bt_fx_chip_onsets':compound_onsets,'chip_slam_same_time':simultaneous},'per_measure':per,'interpretation_limits':['No official playable chart file was obtained; this is a complete transcription of the retrieved PNG layers.','Final empty tail full meter and audio synchronization are unconfirmed.','Source chain count differs from physical hold/path object counts.','No hand assignment, numerical difficulty weight, or universal chart ranking was inferred.','Only listed pattern observations have concrete event evidence; automated detections may not capture musical phrase boundaries.']}
    analysis['primary_classification']='BT·FX 및 노브 복합'
    analysis['secondary_features']=['32분 왕복계단','16분 BT 연타와 32분 FX 삽입','직각 노브와 버튼의 병행']
    save(ROOT/'analysis.json',analysis)
    bval=read(FULL/'buttons-validation.json');kval=read(FULL/'knobs-validation.json');cal=read(FULL/'calibration-full.json');struct=read(FULL/'validation-full.json')
    validation={'schema_version':'1.0','status':'automatically_validated_pending_human_review','source_coverage':'entire_rendered_chart','source_chip_count':song['source_counts']['chip_count'],'extracted_chip_count':len(chips),'source_chip_count_matches':song['source_counts']['chip_count']==len(chips),'calibration':cal['validation'],'button_checks':{'chip_template_scan_matches':not bval['chips']['missing_from_band_scan'] and not bval['chips']['extra_in_band_scan'],'hold_template_scan_matches':not bval['holds']['missing_from_band_scan'] and not bval['holds']['extra_in_band_scan'],'unassigned_chip_pixels':bval['chips']['pixel_audit']['unassigned_pixel_count'],'unassigned_hold_pixels':bval['holds']['pixel_audit']['unassigned_pixel_count'],'excluded_source_runs_without_owned_event_match':bval['excluded_source_runs_without_owned_event_match']},'knob_checks':kval,'structural_errors':struct['structural_errors'],'summary':chart['summary'],'human_review_required':[{'kind':issue['kind'],'measure':issue.get('measure'),'beat_offset':issue.get('beat_offset'),'knob':issue.get('knob'),'detail':issue.get('detail')} for issue in read(FULL/'knobs-full.json')['issues']],'limitations':analysis['interpretation_limits'],'source_files':[{'path':'source/'+p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in sorted((ROOT/'source').glob('*.png'))]}
    save(ROOT/'validation.json',validation)
    print(json.dumps({'summary':chart['summary'],'peak1sec':peak,'trills':trills,'jack_runs':len(jacks),'compound_onsets':len(compound_onsets),'bt_under_fx_hold':len(hold_overlap),'simplification':simplification['counts']},ensure_ascii=True))

if __name__=='__main__':main()
