from pathlib import Path
import json,copy,hashlib
from fractions import Fraction
from collections import Counter,defaultdict
P=Path(__file__).parent;S=P.parent
read=lambda name:json.loads((P/name).read_text(encoding='utf8'))
def write(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 cal=read('calibration-full.json');b=read('buttons-full.json');k=read('knobs-full.json');song=json.loads((S/'source/song-detail.json').read_text(encoding='utf8'));meta=song['difficulties'][-1]
 chart={'schema_version':'1.0.0','song':song['title'],'artist':song['artist'],'difficulty':'MXM','displayed_level':meta['level'],'integer_part_of_source_level':18,'source_url':'https://sdvxindex.com/s/1389/5/','review_status':'pending_user','audio_offset_seconds':None,'time_basis':{'beat_unit':'quarter_note','chart_start_quarter_beat':0,'meter':'image_inferred_variable_measure_lengths','seconds_origin':'measure_1_start_not_audio_sync'},'measures':copy.deepcopy(cal['measures']),'tempo_events':copy.deepcopy(cal['tempo_events']),'chart_end':copy.deepcopy(cal['chart_end']),'chips':b['chips'],'holds':b['holds'],'slams':k['slams'],'knob_paths':k['knob_paths'],'knob_moves':k['knob_moves'],'knob_connections':k['knob_connections'],'issues':[{'component':'knob','detail':i} for i in k['issues']],'annotations':{'pattern_labels':[],'fingering_hypotheses':[],'human_difficulty_labels':[]},'provenance':{'source_files':[{'path':'../source/'+p.name,'sha256':digest(p)} for p in sorted((S/'source').glob('*.png'))],'component_outputs':[{'path':n,'sha256':digest(P/n)} for n in ['calibration-full.json','buttons-full.json','knobs-full.json']]},'interpretation_limits':['Raster transcription is pending human review.','Game chain counts differ from physical object counts.','BPM 169 alone does not capture changing printed measure lengths.','Fingerings and difficulty ratings are not inferred.','Final measure 89 is a partial rendered tail.']}
 starts={m['measure']:m['absolute_beat_start'] for m in chart['measures']};starts[90]=chart['measures'][-1]['absolute_beat_end']
 def fill(v):
  if isinstance(v,dict):
   if 'measure' in v and 'beat_offset' in v:
    q=starts[v['measure']]+v['beat_offset'];v['quarter_beat']=round(q,8);v['absolute_beat']=round(q,8);v['seconds_from_chart_start']=round(q*60/169,8);f=Fraction(v['beat_offset']).limit_denominator(192);v['beat_offset_fraction']=[f.numerator,f.denominator]
   for x in list(v.values()):fill(x)
  elif isinstance(v,list):
   for x in v:fill(x)
 fill(chart)
 for m in chart['measures']:m['quarter_beat_start']=m['absolute_beat_start']
 chart['summary']={n:len(chart[n]) for n in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']};chart['summary'].update({'rendered_measures':len(chart['measures']),'rendered_timeline_seconds':chart['chart_end']['seconds_from_chart_start']})
 last=max([c['quarter_beat'] for c in chart['chips']]+[h['end']['quarter_beat'] for h in chart['holds']]+[s['quarter_beat'] for s in chart['slams']]+[p['points'][-1]['quarter_beat'] for p in chart['knob_paths']]);lastm=max(n for n,q in starts.items() if q<=last);chart['last_observed_action']={'measure':lastm,'beat_offset':round(last-starts[lastm],8),'absolute_beat':last,'quarter_beat':last,'seconds_from_chart_start':round(last*60/169,8),'quality':'image_inferred_endpoint_boundaries_pending_review'};chart['summary']['last_observed_action_seconds']=chart['last_observed_action']['seconds_from_chart_start']
 write(P/'chart-full.json',chart)
 metadata={'schema_version':'1.0.0','id':'bi-mxm','song':song['title'],'title':song['title'],'artist':song['artist'],'difficulty':'MXM','source_chart_id':'1389/5','displayed_level':meta['level'],'integer_part_of_source_level':18,'bpm':169,'effector':meta['effectorName'],'release_date':song['date'],'source_url':chart['source_url'],'source_layer_base':'https://sdvxindexasset.com/img/1389_bi_risshu/1389_bi_risshu_5m_xl_columns/','retrieved_date':'2026-10-24','source_metadata_raw':meta,'source_counts_semantics':{'chip_count':'game button chips; directly comparable to 769 extracted chips','hold_count':'209 source chain ticks; not 62 physical hold objects','tsumami_count':'953 source knob chain ticks; not number of geometric slams or paths'},'source_pages':['https://sdvxindex.com/songsv1.4.7.json','https://sdvxindex.com/song-data/1389xa.json'],'coverage':{'scope':'full_rendered_chart','measures':[1,89],'last_measure':'partially rendered tail','events_status':'automated_full_raster_transcription_pending_human_review'},'files':{'chart':'full/chart-full.json','analysis':'analysis.json','validation':'validation.json'}}
 write(S/'song.json',metadata)
 print(json.dumps(chart['summary']));print('lanes',Counter(c['lane'] for c in chart['chips']));print('hold lanes',Counter(h['lane'] for h in chart['holds']))
 by=defaultdict(list)
 for c in chart['chips']:by[c['lane']].append(c)
 candidates=[]
 for lane,cs in by.items():
  a=0
  while a<len(cs)-1:
   dt=cs[a+1]['quarter_beat']-cs[a]['quarter_beat'];z=a+1
   while z+1<len(cs) and abs((cs[z+1]['quarter_beat']-cs[z]['quarter_beat'])-dt)<1e-5:z+=1
   if z-a+1>=6 and dt<=.5:candidates.append({'lane':lane,'notes':z-a+1,'interval_quarter_beats':round(dt,6),'first':cs[a]['measure'],'last':cs[z]['measure'],'first_beat':cs[a]['beat_offset'],'last_beat':cs[z]['beat_offset']})
   a=z
 print('repeats',json.dumps(sorted(candidates,key=lambda x:-x['notes']),ensure_ascii=False))
 print('dense chips',Counter(c['measure'] for c in chart['chips']).most_common(10));print('dense slams',Counter(s['measure'] for s in chart['slams']).most_common(12))
if __name__=='__main__':main()
