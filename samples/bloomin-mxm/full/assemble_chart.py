"""Join audited image transcriptions into one chart with variable-meter time.

No fingering or difficulty score is inferred here. All source evidence and
component validation reports are kept beside the resulting chart-full.json.
"""
from collections import Counter
from fractions import Fraction
from pathlib import Path
import copy
import hashlib
import json

ROOT=Path(__file__).parent
SAMPLE=ROOT.parent


def read(name):
    return json.loads((ROOT/name).read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ChartTime:
    def __init__(self,cal):
        self.cal=cal
        self.measures=cal['measures']
        self.starts={};self.lengths={};total=0
        for m in sorted(self.measures,key=lambda x:x['measure']):
            n=m['measure'];length=m['beats_per_measure']
            self.starts[n]=total;self.lengths[n]=length;total+=length
        self.starts[max(self.starts)+1]=total
        self.tempos=[]
        for t in cal['tempo_events']:
            self.tempos.append((self.beat(t),t['bpm']))
        self.tempos.sort()
        if not self.tempos or self.tempos[0][0]>1e-6:
            raise ValueError('Tempo at chart start is required for seconds conversion')

    def beat(self,p):
        return self.starts[p['measure']]+p['beat_offset']

    def point(self,b):
        n=max(m for m,q in self.starts.items() if q<=b+1e-7)
        return {'measure':n,'beat_offset':round(b-self.starts[n],6)}

    def seconds(self,p):
        target=self.beat(p);seconds=0
        for i,(q,bpm) in enumerate(self.tempos):
            if q>=target:break
            end=min(target,self.tempos[i+1][0] if i+1<len(self.tempos) else target)
            if end>q:seconds+=(end-q)*60/bpm
        return round(seconds,6)

    def fill(self,p):
        p['quarter_beat']=round(self.beat(p),6)
        p['seconds_from_chart_start']=self.seconds(p)
        f=Fraction(p['beat_offset']).limit_denominator(192)
        if abs(float(f)-p['beat_offset'])<1e-5:
            p['beat_offset_fraction']=[f.numerator,f.denominator]


def annotate_times(value,time):
    if isinstance(value,dict):
        if 'measure' in value and 'beat_offset' in value:
            time.fill(value)
        for item in list(value.values()):annotate_times(item,time)
    elif isinstance(value,list):
        for item in value:annotate_times(item,time)


def main():
    cal=read('calibration-full.json');buttons=read('buttons-full.json');knobs=read('knobs-full.json')
    time=ChartTime(cal)
    chart={'schema_version':'1.0.0','song':"Bl∞min'",'artist':'MisoilePunch♪ -Forever-',
           'difficulty':'MXM','displayed_level':20,'source_url':'https://sdvxindex.com/s/1889/5/',
           'review_status':'pending_user','audio_offset_seconds':None,
           'time_basis':{'beat_unit':'quarter_note','chart_start_quarter_beat':0,
                         'meter':'per_measure_image_inference','seconds_origin':'measure_1_start_not_audio_sync'},
           'measures':copy.deepcopy(cal['measures']),'tempo_events':copy.deepcopy(cal['tempo_events']),
           'chart_end':copy.deepcopy(cal['chart_end']),
           'last_observed_action':copy.deepcopy(cal.get('last_observed_action')),
           'chips':copy.deepcopy(buttons['chips']),'holds':copy.deepcopy(buttons['holds']),
           'slams':copy.deepcopy(knobs['slams']),'knob_paths':copy.deepcopy(knobs['knob_paths']),
           'knob_moves':copy.deepcopy(knobs['knob_moves']),'knob_connections':copy.deepcopy(knobs['knob_connections']),
           'issues':[],'annotations':{'pattern_labels':[],'fingering_hypotheses':[],'human_difficulty_labels':[]},
           'provenance':{'source_files':[],'component_outputs':[],'calibration_file':'calibration-full.json'},
           'interpretation_limits':['Image conversion remains pending human review.',
                                    'A pattern shape does not determine the hand placement.',
                                    'Stationary knob geometry preserves connectivity and is not a movement event.',
                                    'Object count is not the game chain count.',
                                    'Local workload features are observations, not validated difficulty predictions.']}
    for source in ('calibration-full.json','buttons-full.json','knobs-full.json'):
        chart['provenance']['component_outputs'].append({'path':source,'sha256':digest(ROOT/source)})
    for p in sorted((SAMPLE/'source').glob('*.png')):
        chart['provenance']['source_files'].append({'path':'../source/'+p.name,'sha256':digest(p)})
    for name,value in [('calibration',cal),('buttons',buttons),('knobs',knobs)]:
        for issue in value.get('issues',[]):chart['issues'].append({'component':name,'detail':copy.deepcopy(issue)})
    for message in cal.get('uncertainties',[]):
        chart['issues'].append({'component':'calibration','detail':{'kind':'source_limit','message':message}})
    annotate_times(chart,time)
    for m in chart['measures']:
        m['quarter_beat_start']=time.starts[m['measure']]
    summary={key:len(chart[key]) for key in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']}
    chart['summary']={**summary,'rendered_measures':len(chart['measures']),
                      'rendered_timeline_seconds':time.seconds(chart['chart_end']),
                      'last_observed_action_seconds':time.seconds(chart['last_observed_action']) if chart['last_observed_action'] else None}
    previous=json.loads((SAMPLE/'ranges-reviewed.json').read_text(encoding='utf-8'))
    regressions=[]
    for r in previous['ranges']:
        a,z=r['start_measure'],r['end_measure']
        key=lambda c:(c['measure'],round(c['beat_offset'],5),c['lane'])
        expected={key(c) for c in r['chips']};actual={key(c) for c in chart['chips'] if a<=c['measure']<=z}
        regressions.append({'measures':[a,z],'previous_chips':len(expected),'current_chips':len(actual),
                            'previous_only':sorted(expected-actual),'current_only':sorted(actual-expected)})
    structural=[]
    ids=[]
    for kind in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']:
        for i,item in enumerate(chart[kind]):
            if not item.get('id'):item['id']=f'{kind}-{i+1:05d}'
            ids.append(item['id'])
    duplicate_ids=[k for k,n in Counter(ids).items() if n>1]
    if duplicate_ids:structural.append({'kind':'duplicate_ids','ids':duplicate_ids})
    end=time.beat(chart['chart_end'])
    for kind in ['chips','slams']:
        for item in chart[kind]:
            q=time.beat(item)
            if q < -1e-5 or q>end+1e-5:structural.append({'kind':'event_outside_chart','event_id':item['id']})
    for kind in ['holds','knob_moves','knob_connections']:
        for item in chart[kind]:
            a,z=time.beat(item['start']),time.beat(item['end'])
            if z<=a:structural.append({'kind':'nonpositive_interval','event_id':item['id']})
            if a < -1e-5 or z>end+1e-5:structural.append({'kind':'interval_outside_chart','event_id':item['id']})
    for path in chart['knob_paths']:
        qs=[time.beat(p) for p in path['points']]
        if len(qs)<2 or any(b<=a for a,b in zip(qs,qs[1:])):structural.append({'kind':'unordered_path','event_id':path['id']})
    validation={'schema_version':'1.0.0','review_status':'pending_user','structural_errors':structural,
                'previous_sample_regressions':regressions,'component_validation_files':
                ['buttons-validation.json','knobs-validation.json'],'summary':chart['summary'],
                'difficulty_prediction_evaluated':False}
    (ROOT/'chart-full.json').write_text(json.dumps(chart,ensure_ascii=False,indent=2),encoding='utf-8')
    (ROOT/'validation-full.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'summary':chart['summary'],'structural_errors':len(structural),
                      'regression_changed_ranges':sum(bool(r['previous_only'] or r['current_only']) for r in regressions)}))
    if structural:raise ValueError('See validation-full.json for structural errors')


if __name__=='__main__':main()
