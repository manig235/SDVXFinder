"""Validate the final joined dataset with native Python only."""
from collections import Counter
from pathlib import Path
import hashlib
import json
from assemble_chart import ChartTime

ROOT=Path(__file__).parent


def main():
    load=lambda name:json.loads((ROOT/name).read_text(encoding='utf-8'))
    chart=load('chart-full.json');cal=load('calibration-full.json');clock=ChartTime(cal)
    errors=[];checks=0
    def check(ok,message):
        nonlocal checks
        checks+=1
        if not ok:errors.append(message)
    lanes={'BT-A','BT-B','BT-C','BT-D','FX-L','FX-R'}
    def point(p):
        check(isinstance(p['measure'],int) and p['measure'] in clock.lengths,'unknown measure')
        check(0<=p['beat_offset']<clock.lengths[p['measure']]+1e-7,'beat offset outside meter')
        check(abs(clock.beat(p)-p['quarter_beat'])<1e-5,'global beat disagrees with meter')
        check(abs(clock.seconds(p)-p['seconds_from_chart_start'])<1e-5,'seconds disagree with BPM')
    all_ids=[]
    for name in ['chips','holds','slams','knob_paths','knob_moves','knob_connections']:
        for item in chart[name]:
            all_ids.append(item['id'])
            check(item['review_status']=='pending_user','event review status unexpectedly promoted')
            if name in ['chips','holds']:check(item['lane'] in lanes,'unknown button lane')
            else:check(item['knob'] in ['left','right'],'unknown knob identity')
            if name in ['chips','slams']:point(item)
            elif name=='knob_paths':
                for p in item['points']:point(p)
            else:
                point(item['start']);point(item['end'])
                check(item['end']['quarter_beat']>item['start']['quarter_beat'],'nonpositive duration')
            if name=='knob_moves':check(item['direction'] in ['left','right'],'stationary movement event')
            if name=='slams':check((item['to_position']>item['from_position'])==(item['direction']=='right'),'slam direction contradicts positions')
    check(len(all_ids)==len(set(all_ids)),'duplicate event IDs')
    check(len(chart['measures'])==135,'missing rendered measure')
    check(len(chart['tempo_events'])==7,'tempo label count changed')
    buttons=load('buttons-validation.json');knobs=load('knobs-validation.json')
    check(knobs['unrepresented_source_rows']==0,'unassigned knob source rows')
    check(knobs['unresolved_slam_directions']==0,'unresolved slam direction')
    check(not buttons['excluded_source_runs_without_owned_event_match'],'unmatched excluded button overdraw')
    structural=load('validation-full.json')
    check(not structural['structural_errors'],'structural errors')
    check(all(not r['previous_only'] and not r['current_only'] for r in structural['previous_sample_regressions']),'previous sample regression')
    features=load('workload-features.json');feature_validation=load('workload-validation.json')
    sha=hashlib.sha256((ROOT/'chart-full.json').read_bytes()).hexdigest()
    check(features['source_sha256']==sha,'workload analysis is stale')
    check(not feature_validation['errors'],'workload feature errors')
    check(features['difficulty_prediction_evaluated'] is False,'unearned difficulty accuracy claim')
    statuses={}
    for file in sorted(ROOT.glob('audit-*.json')):
        audit=json.loads(file.read_text(encoding='utf-8'))
        statuses[file.name]=dict(Counter(i.get('status','unresolved') for i in audit.get('issues',[])))
        check(all(i.get('status','').startswith(('fixed','mitigated')) for i in audit.get('issues',[])),f'unresolved audit issue: {file.name}')
    result={'schema_version':'1.0.0','chart_sha256':sha,'checks':checks,'errors':errors,
            'component_validation_files':['buttons-validation.json','knobs-validation.json','workload-validation.json'],
            'independent_audit_statuses':statuses,'ambiguities_retained':knobs['ambiguous_post_slam_motion_onsets'],
            'human_review_status':'pending_user','difficulty_prediction_accuracy':'not_evaluated'}
    (ROOT/'validation-final.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'checks':checks,'errors':errors,'ambiguities_retained':result['ambiguities_retained']}))
    if errors:raise ValueError('Final validation failed; see validation-final.json')


if __name__=='__main__':main()
