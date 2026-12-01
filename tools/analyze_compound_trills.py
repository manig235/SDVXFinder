"""Compare measured button/hold structure without equating density to difficulty."""
from pathlib import Path
from collections import Counter, defaultdict
from fractions import Fraction
import json
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'tools'))
from chart_metrics import measure_metrics, uniform_lane_runs
from build_chart_db import validate_chart

EPS = 1e-5


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def button_inputs(chart):
    result = [{**e, 'input_kind': 'chip'} for e in chart['chips']]
    result += [{**h['start'], 'id': h['id'], 'lane': h['lane'], 'input_kind': 'hold_start'} for h in chart['holds']]
    return sorted(result, key=lambda e: (e['quarter_beat'], e['lane']))


def range_features(chart, first, last, first_offset=0, end_offset=None):
    measures = {m['measure']: m for m in chart['measures']}
    low = measures[first]['quarter_beat_start'] + first_offset
    high = measures[last]['quarter_beat_start'] + (measures[last]['beats_per_measure'] if end_offset is None else end_offset)
    inputs = [e for e in button_inputs(chart) if low - EPS <= e['quarter_beat'] < high - EPS]
    holds = [h for h in chart['holds'] if h['start']['quarter_beat'] < high - EPS and h['end']['quarter_beat'] > low + EPS]
    groups = defaultdict(list)
    for e in inputs:
        groups[round(e['quarter_beat'], 5)].append(e)
    rows = []
    for q, es in sorted(groups.items()):
        before = [h for h in chart['holds'] if h['start']['quarter_beat'] < q - EPS and h['end']['quarter_beat'] >= q - EPS]
        after = [h for h in chart['holds'] if h['start']['quarter_beat'] <= q + EPS and h['end']['quarter_beat'] > q + EPS]
        released = [h for h in before if abs(h['end']['quarter_beat'] - q) < EPS]
        rows.append({'quarter_beat': q, 'measure': es[0]['measure'], 'beat_offset': es[0]['beat_offset'],
            'seconds_from_chart_start': es[0]['seconds_from_chart_start'],
            'pressed': sorted(e['lane'] for e in es),
            'chips': sorted(e['lane'] for e in es if e['input_kind'] == 'chip'),
            'hold_starts': sorted(e['lane'] for e in es if e['input_kind'] == 'hold_start'),
            'held_before': sorted(h['lane'] for h in before),
            'held_after': sorted(h['lane'] for h in after),
            'released': sorted(h['lane'] for h in released), 'event_ids': [e['id'] for e in es]})
    intervals = Counter(str(Fraction(z['quarter_beat'] - a['quarter_beat']).limit_denominator(192)) for a, z in zip(rows, rows[1:]))
    boundaries = sorted({round(h[k]['quarter_beat'], 5) for h in holds for k in ['start', 'end'] if low - EPS <= h[k]['quarter_beat'] < high - EPS})
    held_states = []
    for q in [low] + boundaries:
        held_states.append(tuple(sorted(h['lane'] for h in holds if h['start']['quarter_beat'] <= q + EPS and h['end']['quarter_beat'] > q + EPS)))
    signatures = [tuple(row['pressed']) for row in rows]
    period_two = sum(a == b for a, b in zip(signatures, signatures[2:]))
    lane_intervals = {}
    for lane in ['BT-A', 'BT-B', 'BT-C', 'BT-D', 'FX-L', 'FX-R']:
        times = [e['seconds_from_chart_start'] for e in inputs if e['lane'] == lane]
        if len(times) >= 2:
            lane_intervals[lane] = round(min(z-a for a, z in zip(times, times[1:])) * 1000, 4)
    return {'measures': [first, last], 'first_beat_offset': first_offset, 'end_beat_offset_exclusive': end_offset,
        'input_start_count': len(inputs), 'onset_count': len(rows),
        'inter_onset_quarter_beats': dict(intervals), 'distinct_pressed_sets': len(set(signatures)),
        'two_step_pressed_set_matches': period_two, 'two_step_comparisons': max(0, len(rows)-2),
        'two_step_definition': 'Compare new chip/hold-head lane sets with the set two onsets earlier; this is descriptive, not a difficulty score.',
        'overlapping_hold_objects': len(holds), 'hold_boundary_instants': len(boundaries),
        'distinct_held_lane_sets': len(set(held_states)),
        'maximum_simultaneous_holds': max(map(len, held_states), default=0),
        'onsets_with_hold_release': sum(bool(row['released']) for row in rows),
        'minimum_same_lane_reinput_ms': lane_intervals,
        'same_lane_repetitions': uniform_lane_runs(inputs), 'onset_states': rows,
        'interpretation_limits': ['Release timing denotes raster hold endpoints, not measured player finger releases.',
            'Pressed-set repetition excludes sustain; keep the held-state series alongside it.',
            'No hand partition, fingering, failure cause, or difficulty weight has been confirmed.']}


SECTIONS = {
 'kamui-mxm': [
    {'id': 'staggered-hold-replacement', 'measures': [113, 116], 'primary': '롱잡·BT·FX 복합',
     'secondary': ['8분 간격의 BT 롱노트 교체', '4분 간격 FX-L·R 트릴', '엇갈리는 롱노트 종료'],
     'description': '113마디에서 B는 0~1박, D는 0~1.5박이며 A가 1~1.5박에 들어온다. 이후 B·C를 각각 1.5~2.5박, 1.5~3박 유지하고 A를 2.5~3박에 추가한다. FX는 0·1·2·3박 R·L·R·L로 반복된다.',
     'difficulty_hypothesis': '새로 누르는 키뿐 아니라 유지할 키와 뗄 키를 구별해야 한다. 주로 8분 간격이라는 이유만으로 단순한 두 조합 반복과 같다고 보기는 어렵다.'},
    {'id': 'hold-role-reassignment', 'measures': [117, 120], 'primary': '롱잡·BT·FX 복합',
     'secondary': ['BT와 FX의 유지 역할 전환', '긴 홀드 위의 다른 홀드 교체'],
     'description': '117~118마디는 FX-L 홀드가 BT 롱잡 사이에 들어온다. 119마디부터 FX-R은 120마디 2박까지 유지되며 BT 롱노트 교체와 FX-L 단타가 이어진다.',
     'difficulty_hypothesis': '구절마다 유지할 버튼의 종류가 바뀌므로 고정된 두 입력 조합만 기억하는 처리로는 부족할 수 있다.'},
    {'id': 'knob-and-hold-transition', 'measures': [121, 124], 'primary': '노브·롱노트 복합',
     'secondary': ['노브 곡선·직각', 'BT·FX 홀드 교체'],
     'description': '125마디의 버튼 구간 직전에 노브 경로와 BT·FX 홀드가 겹친다.',
     'difficulty_hypothesis': '직전 구간의 노브와 버튼 사이 전환 부담이 후속 버튼 패턴 진입에 영향을 줄 가능성이 있다. 정확한 손 복귀 시점은 확정하지 않았다.'},
    {'id': 'hold-constrained-stairs-and-trills', 'measures': [125, 128], 'primary': '롱잡·BT·FX 복합',
     'secondary': ['16분 계단·트릴 연결', 'BT 끝 레인과 FX 홀드 교체', '128마디 후반 24분 계단'],
     'description': '125마디는 A 롱→FX-L 롱→D 롱→FX-R 롱으로 유지 대상이 바뀌며, 그 사이 C-D-C-B-A 등의 16분 BT 입력이 이어진다. 128마디 3박부터 D-C-B-A-B-C가 24분 간격으로 나온다.',
     'difficulty_hypothesis': '트릴 조합과 계단 방향이 바뀌는 동시에 유지 대상도 바뀐다. 고정된 운지로 반복할 수 있는지와 손가락 재배치 여유가 난점 후보이다.'}
 ],
 'everlasting-message-ult': [
    {'id': 'early-fast-trill-with-sustain', 'measures': [8, 12], 'primary': '롱잡·BT·FX 복합',
     'secondary': ['8마디 후반 16분 FX-L·R 트릴', 'BT 홀드 계단', '11마디 후반 16분 B–C 트릴'],
     'description': '8마디 2~3.75박은 FX-L·R 16분 트릴에 A→B→C→D 롱노트가 8분 간격으로 붙는다. 11마디 2~3.75박의 B–C 8타에는 A와 FX-R 홀드가 겹친다. 같은 구간의 노브 이벤트도 별도 보존했다.',
     'difficulty_hypothesis': '양쪽 FX의 빠른 반복과 BT 유지 대상의 이동이 독립적으로 진행된다. 11마디는 빠른 BT 트릴을 유지 제약과 함께 처리해야 한다.'},
    {'id': 'changing-chords-and-holds', 'measures': [17, 20], 'primary': '롱잡·BT·FX 복합',
     'secondary': ['8분 간격', 'BT 동시치기 조합 변화', '유지 BT 교체'],
     'description': 'D 또는 B·C·A의 BT 홀드를 유지하면서 AC·AB·AD·BD 등 BT 조합과 FX 입력이 바뀐다.',
     'difficulty_hypothesis': '일정한 리듬 안에서도 누를 조합과 유지할 버튼이 바뀌므로 단순 두 조합의 반복으로 환원되지 않는다.'},
    {'id': 'both-fx-sustain-with-moving-bt-holds', 'measures': [25, 32], 'primary': '양 FX 유지·BT 롱잡 복합',
     'secondary': ['25~31마디 주로 8분 BT', 'BT 롱노트 교체', '32마디 리듬 전환'],
     'description': 'FX-L은 25마디 시작~32마디 시작, FX-R은 25마디 시작~32마디 1.5박까지 유지한다. 그 위에서 BT 홀드 위치가 바뀌고 다른 BT 단타가 이어진다.',
     'difficulty_hypothesis': '양 FX를 계속 유지해야 하는 동안 BT 홀드의 교체와 단타를 처리한다. 속도 외에 지속되는 제약과 해제·재입력 구분이 난점 후보이다.'},
    {'id': 'same-lane-load-and-changing-compound-chords', 'measures': [33, 36], 'primary': '동일 레인 연타·BT·FX 복합',
     'secondary': ['12분 간격', '33마디 C 11연타', '35마디 B 11연타', '34·36마디 BT 동시치기와 FX 연결'],
     'description': '33마디 1/3~11/3박은 C가 12분 간격으로 11번 연속 재입력된다. 35마디는 같은 구조가 B로 옮겨간다. 34·36마디는 AB·BC·CD 및 FX 조합이 같은 12분 간격으로 이어진다.',
     'difficulty_hypothesis': '전체 입력을 양손으로 균등하게 나눌 수 있다고 가정하면 동일 버튼의 연타 부담을 놓친다. 빠른 반복을 유지하면서 다른 동시치기 성분도 바뀐다.'}
 ]
}


def main():
    charts = {key: read(PROJECT / 'samples' / key / 'full/chart-full.json') for key in
              ['bloomin-mxm', 'kamui-mxm', 'everlasting-message-ult']}
    comparison = {'schema_version': '1.0.0', 'recorded_date': '2026-10-24',
        'review_status': 'assistant_hypotheses_pending_user_review',
        'user_hint_seen_before_analysis': True, 'expert_consensus_received': False,
        'human_difficulty_labels': [], 'difficulty_ranking': None,
        'user_feedback': '보통 저런 복합 트릴 자체는 어렵지 않지만 神威 113마디 이후와 Everlasting Message ULT 초반의 복합 트릴은 어렵다고 들었다.',
        'reference': {'chart': 'bloomin-mxm', 'measures': [126, 127],
            'status': 'user_confirmed_relative_ease_despite_density',
            'features': range_features(charts['bloomin-mxm'], 126, 127),
            'repeated_phrase_features': range_features(charts['bloomin-mxm'], 126, 127, 1, 2)},
        'charts': [], 'proposed_features': [
            'Actual input intervals together with same-lane re-input intervals',
            'Pressed-key sequence together with held-key state and release boundaries',
            'Persistent FX holds and changing BT holds, represented separately',
            'Repetition of fixed input sets versus changes between trill and stair phrases'],
        'limits': ['The user supplied the difficult locations; this is not a blind prediction.',
            'The exact portion intended by ULT early section is not user-confirmed; several early structures are included.',
            'Measured differences support hypotheses, not validated causal explanations or numerical weights.',
            'Source raster endpoints do not establish exact player release timing or mandatory fingering.']}
    for key, sections in SECTIONS.items():
        chart = charts[key]
        metrics = measure_metrics(chart)
        errors = validate_chart(chart, metrics)
        assert not errors, errors[:10]
        save(PROJECT / 'samples' / key / 'metrics.json', metrics)
        enriched = []
        for section in sections:
            enriched.append({**section, 'status': 'assistant_hypothesis_pending_user_review',
                'features': range_features(chart, *section['measures'])})
        analysis = {'schema_version': '1.0.0', 'song': chart['song'], 'difficulty': chart['difficulty'],
            'source_url': chart['source_url'], 'review_status': 'assistant_hypotheses_pending_user_review',
            'primary_classification': '롱잡·BT·FX 복합',
            'summary_ko': '고정된 두 조합의 반복과 달리 유지 대상·입력 배열·동일 레인 재입력 속도가 달라지는 구간을 구분했다.',
            'user_hint_seen_before_analysis': True, 'sections': enriched,
            'human_difficulty_labels': [], 'difficulty_ranking': None,
            'limits': comparison['limits']}
        save(PROJECT / 'samples' / key / 'analysis.json', analysis)
        comparison['charts'].append({'chart': key, 'source_url': chart['source_url'], 'summary': chart['summary'], 'sections': enriched})
    # Independent, concrete checks for the central comparison claims.
    ultimate = charts['everlasting-message-ult']
    for measure, lane in [(33, 'BT-C'), (35, 'BT-B')]:
        events = [e for e in ultimate['chips'] if e['measure'] == measure and e['lane'] == lane]
        assert len(events) == 11
        assert all(abs((z['quarter_beat'] - a['quarter_beat']) - 1/3) < EPS for a,z in zip(events, events[1:]))
    fx_holds = [h for h in ultimate['holds'] if h['start']['measure'] == 25 and h['lane'].startswith('FX')]
    assert sorted((h['lane'], h['end']['measure'], h['end']['beat_offset']) for h in fx_holds) == [('FX-L',32,0), ('FX-R',32,1.5)]
    comparison['verified_examples'] = {'C_11_repeats_measure_33': True, 'B_11_repeats_measure_35': True,
        'persistent_FX_holds_from_measure_25': [{'lane': h['lane'],
            'duration_seconds': round(h['end']['seconds_from_chart_start'] - h['start']['seconds_from_chart_start'],6),
            'start': h['start'], 'end': h['end']} for h in fx_holds],
        'time_and_feature_validation': 'passed_for_both_new_charts'}
    core = comparison['reference']['repeated_phrase_features']
    assert core['onset_count'] == 20 and core['distinct_pressed_sets'] == 2
    assert core['two_step_pressed_set_matches'] == core['two_step_comparisons'] == 18
    assert core['overlapping_hold_objects'] == 0
    comparison['verified_examples']['baseline_20_onset_fixed_two_chord_phrase'] = True
    timing_feedback = PROJECT / 'samples/user-feedback/2026-10-24/near-timing-feedback.json'
    if timing_feedback.exists():
        comparison['timing_discrimination_feedback'] = 'user-feedback/2026-10-24/near-timing-feedback.json'
        comparison['proposed_features'].append(
            'Signed time offsets between hold boundaries and nearby inputs, relative to the local pattern interval; no numeric difficulty threshold has been established.')
    save(PROJECT / 'samples/compound-trill-comparison.json', comparison)
    print(json.dumps({'reference': {k:v for k,v in comparison['reference']['features'].items() if k not in ['onset_states','same_lane_repetitions','interpretation_limits']},
        'examples': comparison['verified_examples'], 'sections': [
            {'chart': chart['chart'], 'measures': s['measures'],
             'onsets': s['features']['onset_count'], 'held_sets': s['features']['distinct_held_lane_sets'],
             'period2': [s['features']['two_step_pressed_set_matches'],s['features']['two_step_comparisons']],
             'intervals': s['features']['inter_onset_quarter_beats']}
            for chart in comparison['charts'] for s in chart['sections']]}, ensure_ascii=True))


if __name__ == '__main__':
    main()
