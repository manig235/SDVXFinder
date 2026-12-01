"""Common measurements, never weighted difficulty or inferred hand allocation."""
from collections import Counter, defaultdict
from fractions import Fraction
import math

EPS = 1e-5

def q(point):
    return point['quarter_beat']

def clean_point(point):
    return {key:point[key] for key in ['measure','beat_offset','quarter_beat','seconds_from_chart_start']}

def uniform_lane_runs(taps):
    """Other-lane inputs do not interrupt a measured same-lane repeat sequence."""
    by_lane = defaultdict(list)
    for tap in taps:
        by_lane[tap['lane']].append(tap)
    result = []
    for lane, events in by_lane.items():
        i = 0
        while i+3 < len(events):
            gap = q(events[i+1])-q(events[i])
            if gap <= EPS or gap > 1+EPS:
                i += 1
                continue
            j = i+2
            while j < len(events) and abs(q(events[j])-q(events[j-1])-gap) < EPS:
                j += 1
            if j-i >= 4:
                start,end=events[i],events[j-1]
                seconds=end['seconds_from_chart_start']-start['seconds_from_chart_start']
                result.append({'primary':'동일 레인 반복','secondary':[lane], 'lane':lane,
                    'count':j-i,'start':clean_point(start),'end':clean_point(end),
                    'interval_quarter_beats':round(gap,8),'interval_notation':str(Fraction(gap).limit_denominator(192)),
                    'observed_repeats_per_second':round((j-i-1)/seconds,6) if seconds else None,
                    'event_ids':[e['id'] for e in events[i:j]],
                    'interpretation':'Other lanes may have concurrent or intervening inputs; this does not select a hand.'})
            i = max(i+1,j-1)
    return sorted(result,key=lambda r:(-r['count'],q(r['start']),r['lane']))

def singleton_trills(taps):
    by_time = defaultdict(list)
    for tap in taps:
        by_time[round(q(tap),6)].append(tap)
    rows = list(sorted(by_time.items()))
    result=[]
    i=0
    while i+5<len(rows):
        a,ea=rows[i];b,eb=rows[i+1]
        if len(ea)!=1 or len(eb)!=1 or ea[0]['lane']==eb[0]['lane']:
            i+=1;continue
        gap=b-a
        if gap<=EPS or gap>1:
            i+=1;continue
        lanes=[ea[0]['lane'],eb[0]['lane']]
        j=i+2
        while j<len(rows):
            beat,events=rows[j]
            if len(events)!=1 or events[0]['lane']!=lanes[(j-i)%2] or abs(beat-rows[j-1][0]-gap)>EPS:
                break
            j+=1
        if j-i>=6:
            events=[r[1][0] for r in rows[i:j]]
            result.append({'primary':'트릴','secondary':['–'.join(lanes)],'lanes':lanes,'count':j-i,
                           'start':clean_point(events[0]),'end':clean_point(events[-1]),
                           'interval_quarter_beats':round(gap,8),'event_ids':[e['id'] for e in events]})
        i=max(i+1,j-1)
    return sorted(result,key=lambda r:(-r['count'],q(r['start'])))

def measure_metrics(chart):
    taps=[{**clean_point(c),'lane':c['lane'],'id':c['id'],'kind':'chip'} for c in chart['chips']]
    taps += [{**clean_point(h['start']),'lane':h['lane'],'id':h['id'],'kind':'hold_start'} for h in chart['holds']]
    taps.sort(key=lambda x:(q(x),x['lane']))
    tempos=sorted(chart['tempo_events'],key=q)
    def seconds(beat):
        total=0
        for i,tempo in enumerate(tempos):
            end=min(beat,q(tempos[i+1]) if i+1<len(tempos) else beat)
            total+=max(0,end-q(tempo))*60/tempo['bpm']
        return total
    rows=[]
    for measure in chart['measures']:
        number=measure['measure']
        low=measure['quarter_beat_start']
        high=low+measure['beats_per_measure']
        local=[t for t in taps if low-EPS<=q(t)<high-EPS]
        groups=defaultdict(list)
        for t in local:groups[round(q(t),6)].append(t)
        slams=[s for s in chart['slams'] if low-EPS<=q(s)<high-EPS]
        moves=[m for m in chart['knob_moves'] if q(m['start'])<high-EPS and q(m['end'])>low+EPS]
        moving=[];coincident=[]
        for t in local:
            active=[m['id'] for m in moves if q(m['start'])-EPS<=q(t)<=q(m['end'])+EPS]
            nearby=[s['id'] for s in chart['slams'] if abs(q(s)-q(t))<=1/24+EPS]
            if active:moving.append({'input_id':t['id'],'move_ids':active})
            if nearby:coincident.append({'input_id':t['id'],'slam_ids':nearby})
        gaps=Counter(str(Fraction(b-a).limit_denominator(192)) for a,b in zip(sorted(groups),sorted(groups)[1:]))
        duration=seconds(high)-seconds(low)
        rows.append({'measure':number,'duration_seconds':round(duration,6),
            'chip_count':sum(t['kind']=='chip' for t in local),'hold_start_count':sum(t['kind']=='hold_start' for t in local),
            'button_start_count':len(local),'onset_count':len(groups),'slam_count':len(slams),
            'max_chord':max((len(v) for v in groups.values()),default=0),
            'button_start_rate':round(len(local)/duration,6) if duration else None,
            'button_move_count':len(moving),'button_slam_count':len(coincident),
            'BT_starts':sum(t['lane'].startswith('BT-') for t in local),'FX_starts':sum(t['lane'].startswith('FX-') for t in local),
            'lane_counts':dict(Counter(t['lane'] for t in local)),'inter_onset_gaps_quarter_beats':dict(gaps),
            'event_ids':[t['id'] for t in local],'slam_ids':[s['id'] for s in slams],
            'movement_evidence':moving,'slam_coincidence_evidence':coincident})
    repeated=uniform_lane_runs(taps)
    trills=singleton_trills(taps)
    last=max([q(t) for t in taps]+[q(s) for s in chart['slams']]+[q(h['end']) for h in chart['holds']]+[q(p['points'][-1]) for p in chart['knob_paths']])
    return {'schema_version':'1.0.0','status':'measured_raster_features_pending_human_review',
        'definitions':{'button_start':'chip or hold head, excluding hold ticks and releases',
            'button_start_rate':'per printed measure, divided by tempo-integrated seconds',
            'repeat':'at least 4 equal-interval starts in the same lane, other lanes allowed',
            'trill':'at least 6 equal-interval global singleton starts on two lanes',
            'slam_coincidence':'within 1/24 quarter beat (2 source pixels at 48px/quarter)',
            'motion_overlap':'geometric moving intervals, independent of hand use',
            'source_level':'unmodified source catalog value, never an inferred difficulty'},
        'totals':{'button_starts':len(taps),'BT_starts':sum(t['lane'].startswith('BT-') for t in taps),
            'FX_starts':sum(t['lane'].startswith('FX-') for t in taps),
            'button_move_count':sum(r['button_move_count'] for r in rows),
            'button_slam_count':sum(r['button_slam_count'] for r in rows),
            'last_observed_action_quarter_beat':round(last,8),'last_observed_action_seconds':round(seconds(last),6)},
        'per_measure':rows,'same_lane_repetitions':repeated,'singleton_trills':trills,
        'peaks':{axis:sorted(rows,key=lambda r:(-r[axis],r['measure']))[:8] for axis in ['button_start_rate','slam_count','button_move_count','button_slam_count']},
        'limitations':['Rates and geometric overlaps are observations, not a difficulty ranking.',
            'Lane repetition alone does not establish a forced hand or fingering.',
            'Short local motifs below detector minima remain available in raw events.']}
