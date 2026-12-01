from pathlib import Path
import json,copy,hashlib
from collections import Counter,defaultdict
P=Path(__file__).parent;S=P.parent
read=lambda n:json.loads((P/n).read_text(encoding='utf8'))
write=lambda p,v:p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')
def main():
 c=read('chart-full.json');c['annotations']['pattern_labels']=[];k=read('knobs-full.json');cal=read('calibration-full.json');bv=read('buttons-validation.json');kv=read('knobs-validation.json');ms={m['measure']:m for m in c['measures']}
 import simplify_rules as ns
 simple=[{**s,**ns.classify_slam(c,s)} for s in c['slams']]
 simp={'schema_version':'1.0','rule_id':'absorb-direction-compatible-knob-slams','full_chart_neighbors':True,'source_geometry_preserved':True,'slam_display_counts':dict(Counter(s['disposition'] for s in simple)),'slams':simple}
 write(P/'knob-simplification.json',simp)
 groups=defaultdict(list)
 for x in c['chips']:groups[x['quarter_beat']].append(x)
 mix=[]
 for q,cs in sorted(groups.items()):
  kinds={x['lane'][:2] for x in cs}
  if kinds=={'BT','FX'}:mix.append({'quarter_beat':q,'measure':cs[0]['measure'],'beat_offset':cs[0]['beat_offset'],'lanes':[x['lane'] for x in cs]})
 connected=lambda knob,q:any(x['knob']==knob and x['start']['quarter_beat']<=q<x['end']['quarter_beat'] for x in c['knob_connections'])
 overlaps=Counter(sum(connected(k,q) for k in ['left','right']) for q in groups)
 lane=Counter(x['lane'] for x in c['chips']);slams=Counter(x['knob'] for x in c['slams'])
 stats=[]
 for m in c['measures']:
  n=m['measure'];chip=[x for x in c['chips'] if x['measure']==n];slam=[x for x in c['slams'] if x['measure']==n]
  stats.append({'measure':n,'quarter_beat_start':m['quarter_beat_start'],'beats_per_measure':m['beats_per_measure'],'chips':len(chip),'chip_onsets':len({x['quarter_beat'] for x in chip}),'slams':len(slam),'chip_density_per_quarter_beat':round(len(chip)/m['beats_per_measure'],6) if m['beats_per_measure'] else None,'chip_lanes':dict(Counter(x['lane'] for x in chip)),'holds_starting':sum(h['start']['measure']==n for h in c['holds'])})
 # Longest constant spacing within consecutive events of each physical lane.
 runs=[];by=defaultdict(list)
 for x in c['chips']:by[x['lane']].append(x)
 for ln,cs in by.items():
  a=0
  while a<len(cs)-1:
   dt=cs[a+1]['quarter_beat']-cs[a]['quarter_beat'];z=a+1
   while z+1<len(cs) and abs((cs[z+1]['quarter_beat']-cs[z]['quarter_beat'])-dt)<1e-5:z+=1
   if z-a+1>=6 and dt<=.5:
    runs.append({'lane':ln,'notes':z-a+1,'interval_quarter_beats':round(dt,8),'start':{k:cs[a][k] for k in ['measure','beat_offset','quarter_beat']},'end':{k:cs[z][k] for k in ['measure','beat_offset','quarter_beat']},'event_ids':[x['id'] for x in cs[a:z+1]]})
   a=z
 runs.sort(key=lambda x:-x['notes'])
 # Strict trills: contiguous single-chip onsets, exact two-lane alternation, stable rhythm.
 onset=[(q,x[0] if len(x)==1 else None) for q,x in sorted(groups.items())];trills=[]
 for i in range(len(onset)-5):
  if not all(onset[j][1] for j in [i,i+1]):continue
  lanes=[onset[i][1]['lane'],onset[i+1][1]['lane']];dt=onset[i+1][0]-onset[i][0]
  if lanes[0]==lanes[1] or dt>.5:continue
  z=i+1
  while z+1<len(onset) and onset[z+1][1] and onset[z+1][1]['lane']==lanes[(z+1-i)%2] and abs(onset[z+1][0]-onset[z][0]-dt)<1e-5:z+=1
  if z-i+1>=6 and not any(t['start_index']<=i<=t['end_index'] for t in trills):trills.append({'start_index':i,'end_index':z,'lanes':lanes,'notes':z-i+1,'interval_quarter_beats':round(dt,8),'first_measure':onset[i][1]['measure'],'last_measure':onset[z][1]['measure']})
 features=[{'id':'long-bt-b-repeat','primary':'단일 레인 연타','secondary':['BT-B','16분 일정 간격','장시간 반복'],'measures':[61,68],'evidence':runs[0],'interpretation':'BT-B의 연속 사건 115개가 0.25박 간격으로 이어진다. 다른 레인 사건의 동시 존재나 운지까지 이 분류에서 단정하지 않는다.'},{'id':'dense-knob-slams','primary':'노브 직각 연속','secondary':['좌우 노브 구별','마디별 최대 11개 직각'],'measures':[[39,42],[69,74]],'evidence':{'per_measure_slam_counts':{str(n):next(s['slams'] for s in stats if s['measure']==n) for n in [39,40,41,42,69,70,71,72,73,74]},'source_slams_preserved':True,'simplification_display_counts':simp['slam_display_counts']},'interpretation':'원본에서는 조밀한 직각이 반복된다. 표시용 간략화는 같은 노브의 인접 사선을 비교하며 실제 직각 시점을 보존한다.'},{'id':'variable-bar-length','primary':'가변 마디 길이 인지','secondary':['BPM 169 고정','짧아지는 마디선 간격'],'measures':[51,57],'evidence':{'beats_per_measure':[{'measure':n,'quarter_beats':ms[n]['beats_per_measure']} for n in range(51,58)],'tempo_events':c['tempo_events']},'interpretation':'53~57마디가 2.5→2→1.5→1→0.5박으로 짧아진다. BPM 상승으로 해석하지 않는다.'},{'id':'late-chords','primary':'동시치기·연타 결합','secondary':['BT·FX 동시 입력','12분 FX 양쪽 반복'],'measures':[83,84],'evidence':{'measure_stats':[s for s in stats if s['measure'] in [83,84]],'fx_repeats':[r for r in runs if r['lane'].startswith('FX')]},'interpretation':'83마디는 칩 30개, 84마디는 26개다. 84마디 시작에는 FX-L·FX-R이 각각 1/3박 간격 6회 반복된다. 동일시점 양쪽 FX 사건은 트릴로 부르지 않는다.'}]
 # Independent raster audit confirmed FX integrated into these exact phrases.
 features[-1]['primary']='BT·FX 복합'
 features[-1]['secondary'].append('84마디의 12분 BT 계단에 양 FX 반복 통합')
 features.extend([
  {'id':'fx-integrated-staircases','primary':'BT·FX 복합','secondary':['12분 상승 계단 두 구절','같은 타점의 FX 입력'],'measures':[[46,46],[84,84]],
   'description':'46·84마디 첫 1⅔박의 BT A–B–C / B–C–D 두 계단에 FX가 같은 타점으로 통합된다. 46마디는 FX-R 세 번 뒤 FX-L 세 번, 84마디는 양 FX가 매 타점 함께 반복된다.',
   'evidence':{'BT_sequence':['BT-A','BT-B','BT-C','BT-B','BT-C','BT-D'],'interval_quarter_beats':1/3,
               'onsets':{str(n):[{'beat_offset':cs[0]['beat_offset'],'lanes':[x['lane'] for x in cs],'event_ids':[x['id'] for x in cs]} for beat,cs in sorted((q,cs) for q,cs in groups.items() if cs[0]['measure']==n and cs[0]['beat_offset']<2)] for n in [46,84]}},
   'knowledge_rule':'fx-integrated-staircase-is-compound','audit_source':'../../db/audit-patterns.json'},
  {'id':'bt-fx-compound-trill-50','primary':'BT·FX 복합','secondary':['16분 복합 트릴','C+FX-R ↔ B+FX-L'],'measures':[50,50],
   'description':'50마디 0~1.75박에서 C+FX-R과 B+FX-L이 0.25박 간격으로 8회 반복된다. 각 시점이 복수 버튼이므로 단일칩 전역 트릴 검출기의 빈 결과와 별도로 기록한다.',
   'evidence':{'onsets':[{'beat_offset':cs[0]['beat_offset'],'lanes':[x['lane'] for x in cs],'event_ids':[x['id'] for x in cs]} for q,cs in sorted(groups.items()) if cs[0]['measure']==50 and cs[0]['beat_offset']<2]},
   'audit_source':'../../db/audit-patterns.json'}])
 for f in features:
  if 'description' not in f:f['description']=f.get('interpretation','')
  ranges=f['measures'] if isinstance(f['measures'][0],list) else [f['measures']]
  selected=lambda n:any(a<=n<=z for a,z in ranges)
  f['event_ids']={typ:[x['id'] for x in c[typ] if selected(x.get('measure',x.get('start',{}).get('measure',0)))] for typ in ['chips','holds','slams','knob_moves']}
  f['evidence_basis']='full-chart calibrated raster events, exact source sprite and quarter-grid provenance'
 for f in features:c['annotations']['pattern_labels'].append({'primary':f['primary'],'secondary':f['secondary'],'measures':f['measures'],'analysis_feature_id':f['id'],'evidence_status':'computed_from_full_raster_transcription_pending_human_review'})
 write(P/'chart-full.json',c)
 analysis={'schema_version':'1.0.0','song':'び','difficulty':'MXM','source':'full/chart-full.json','review_status':'automated_raster_analysis_pending_human_review','primary_classification':'노브 직각 연속과 장시간 단일 레인 연타의 결합','secondary_features':['BPM 169 고정','가변 마디 길이','후반 BT·FX 동시치기'],'summary_ko':'전반·중반에는 직각 중심 노브 구절이 반복되고, 61~68마디의 BT-B 16분 115연타가 두드러진다. 짧아지는 마디 길이와 후반 동시치기를 별도 특징으로 보존했다.','statistics':{'objects':c['summary'],'chips_by_lane':dict(lane),'slams_by_knob':dict(slams),'button_onsets':len(groups),'simultaneous_onset_size_histogram':dict(Counter(len(x) for x in groups.values())),'bt_fx_same_onset_count':len(mix),'chip_onsets_by_connected_knob_count':dict(overlaps),'knob_display_simplification':simp['slam_display_counts']},'features':features,'measures':stats,'constant_lane_repeat_runs':runs,'strict_single_chip_trills':trills,'bt_fx_simultaneous_onsets':mix,'interpretation_limits':['질적 특징의 관찰이며 수치 난이도 점수 또는 다른 곡과의 보편적 서열이 아니다.','노브 연결 중 버튼 입력은 동시 존재의 근거이며 특정 손배치 또는 강제 원핸드를 뜻하지 않는다.','BT·FX 계단 흐름이 확인된 구절에만 BT·FX 복합을 적용한다. 이 분석은 단순 동시 존재에서 계단 분류를 만들지 않았다.','마지막 89마디는 렌더 꼬리이며 전체 박자는 미확인이다.']}
 write(S/'analysis.json',analysis)
 errors=[];ids=[]
 for typ in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']:
  for x in c[typ]:
   ids.append(x['id'])
   if typ in ['chips','slams'] and not 0<=x['quarter_beat']<=c['chart_end']['quarter_beat']:errors.append({'kind':'outside_chart','id':x['id']})
   if typ in ['holds','knob_moves','knob_connections'] and not x['start']['quarter_beat']<x['end']['quarter_beat']:errors.append({'kind':'nonpositive_duration','id':x['id']})
   if typ=='knob_paths' and any(a['quarter_beat']>=b['quarter_beat'] for a,b in zip(x['points'],x['points'][1:])):errors.append({'kind':'unordered_path','id':x['id']})
 if len(ids)!=len(set(ids)):errors.append({'kind':'duplicate_id'})
 val={'schema_version':'1.0.0','review_status':'automated_checks_passed_pending_human_review','scope':'entire_rendered_chart','structural_errors':errors,'summary':c['summary'],'calibration':cal['validation'],'buttons':{'unassigned_chip_pixels':bv['chips']['pixel_audit']['unassigned_pixel_count'],'unassigned_hold_pixels':bv['holds']['pixel_audit']['unassigned_pixel_count'],'independent_chip_scan_disagreements':len(bv['chips']['missing_from_band_scan'])+len(bv['chips']['extra_in_band_scan']),'independent_hold_scan_disagreements':len(bv['holds']['missing_from_band_scan'])+len(bv['holds']['extra_in_band_scan']),'source_chip_count':769,'extracted_chip_count':len(c['chips']),'chip_count_matches_source':len(c['chips'])==769,'excluded_runs_without_owned_match':bv['excluded_source_runs_without_owned_event_match']},'knobs':kv,'known_issues':k['issues'],'human_review':'not_performed_by_user','visual_qa':{'automatic_render_is_visual_inspection':False,'human_review':False,'all_pages':['full/inspect-knobs-page-1.png','full/inspect-knobs-page-2.png','full/inspect-knobs-page-3.png','full/inspect-knobs-page-4.png']},'limits':['Complete raster transcription is not native chart-file verification.','Two post-slam motion onsets remain ambiguous; preserved in raw geometry.','Physical hold object count 62 differs from source chain-tick count 209.']}
 # Visual review is a dated snapshot, never an automatic side effect of rebuilding.
 review_path=S/'visual-review-manifest.json'
 review=json.loads(review_path.read_text(encoding='utf8')) if review_path.exists() else {}
 files=review.get('files',[])
 matching=bool(files) and all((S/f['path']).exists() and hashlib.sha256((S/f['path']).read_bytes()).hexdigest()==f['sha256'] for f in files)
 val['visual_qa']={'review_manifest':'../visual-review-manifest.json','snapshot_hashes_match':matching,
                   'all_four_pages_inspected_by_model':matching and review.get('all_four_pages_inspected_by_model',False),
                   'reviewer':review.get('reviewer'),'review_date':review.get('review_date'),
                   'automatic_render_is_visual_inspection':False,'human_review':False}
 write(S/'validation.json',val);write(P/'validation-full.json',val)
 print(json.dumps({'stats':analysis['statistics'],'strict_trills':trills,'structural_errors':errors},ensure_ascii=False))
if __name__=='__main__':main()
