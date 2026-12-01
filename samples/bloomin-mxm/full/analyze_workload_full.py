"""Observable chart workload, separated from human difficulty judgements.

Run after assemble_chart.py. Uses quarter-note time and the complete tempo map.
No weighted difficulty score or hand allocation is inferred. Candidate lists are
ranked independently by one measured feature and are not difficulty predictions.
"""
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
import hashlib
import json
import math

ROOT = Path(__file__).parent
KNOWLEDGE = ROOT.parents[2] / 'pattern-knowledge.json'
EPS = 0.00001
COINCIDENCE_BEATS = 1 / 24  # 2 source pixels at 48 px per quarter note.
REVERSAL_JOIN_BEATS = 1 / 4  # Small visual gaps around a slam are tolerated.
MIN_MOVE_DISTANCE = 3 / 46  # Suppress changes smaller than raster stroke width.


def load(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))


def rounded(n):
    return round(n, 6)


def q(p):
    return p['quarter_beat']


def stamp(p):
    return {k: p[k] for k in ('measure', 'beat_offset', 'quarter_beat', 'seconds_from_chart_start')}


class Time:
    def __init__(self, chart):
        self.measures = chart['measures']
        self.tempos = sorted((q(t), t['bpm']) for t in chart['tempo_events'])
        self.start = {m['measure']: m['quarter_beat_start'] for m in self.measures}
        self.length = {m['measure']: m['beats_per_measure'] for m in self.measures}
        self.final_measure = max(self.start)
        self.end = self.start[self.final_measure] + self.length[self.final_measure]

    def seconds(self, beat):
        total = 0
        for i, (start, bpm) in enumerate(self.tempos):
            if beat <= start:
                break
            end = min(beat, self.tempos[i + 1][0] if i + 1 < len(self.tempos) else beat)
            total += max(0, end - start) * 60 / bpm
        return total

    def point(self, beat):
        measure = max(m for m, start in self.start.items() if start <= beat + EPS)
        return {'measure': measure, 'beat_offset': rounded(beat - self.start[measure]),
                'quarter_beat': rounded(beat), 'seconds_from_chart_start': rounded(self.seconds(beat))}


def groups(items):
    out = defaultdict(list)
    for item in items:
        out[rounded(q(item))].append(item)
    return dict(sorted(out.items()))


def regular_runs(onsets, kind):
    """Global consecutive single input onsets; FX/chords interrupt BT alternation."""
    seq = [(beat, events[0] if len(events) == 1 else None) for beat, events in onsets.items()]
    out = []
    i = 0
    minimum = 4 if kind == 'repeat' else 6
    while i + 1 < len(seq):
        a, ea = seq[i]
        b, eb = seq[i + 1]
        if ea is None or eb is None:
            i += 1
            continue
        lanes = [ea['lane'], eb['lane']]
        if kind == 'repeat':
            valid = lanes[0] == lanes[1]
        else:
            valid = lanes[0] != lanes[1] and all(lane.startswith('BT-') for lane in lanes)
        if not valid:
            i += 1
            continue
        gap = b - a
        j = i + 2
        while j < len(seq):
            beat, event = seq[j]
            expected = lanes[0] if kind == 'repeat' else lanes[(j - i) % 2]
            if event is None or event['lane'] != expected or abs(beat - seq[j - 1][0] - gap) > EPS:
                break
            j += 1
        if j - i >= minimum:
            out.append({'lanes': sorted(set(lanes)), 'count': j - i,
                        'start': stamp(ea), 'end': stamp(seq[j - 1][1]),
                        'interval_quarter_beats': rounded(gap),
                        'event_ids': [event['id'] for _, event in seq[i:j]]})
            i = j - 1
        else:
            i += 1
    return out


def overlap_duration(intervals, low, high, minimum=1):
    """Union time above a concurrency threshold, with equal-time boundaries merged."""
    delta = defaultdict(int)
    for a, z in intervals:
        a, z = max(a, low), min(z, high)
        if z > a:
            delta[a] += 1
            delta[z] -= 1
    active = 0
    prev = low
    total = 0
    maximum = 0
    for at, change in sorted(delta.items()):
        if active >= minimum:
            total += at - prev
        active += change
        maximum = max(maximum, active)
        prev = at
    return total, maximum


def rhythm_description(onsets):
    beats = sorted(onsets)
    gaps = [rounded(b - a) for a, b in zip(beats, beats[1:])]
    fractions = Counter(str(Fraction(gap).limit_denominator(192)) for gap in gaps)
    # This describes inter-onset spacing, not a claimed rhythmic transcription.
    changes = sum(abs(a - b) > EPS for a, b in zip(gaps, gaps[1:]))
    return {'inter_onset_interval_histogram_quarter_beats': dict(fractions),
            'consecutive_interval_changes': changes,
            'distinct_interval_count': len(fractions),
            'contains_third_or_sixth_beat_spacing': any(Fraction(x).denominator % 3 == 0 for x in fractions)}


def calibrated_classes(chart, knowledge):
    signatures = defaultdict(list)
    for item in sorted(chart['chips'], key=lambda c: (c['measure'], c['beat_offset'], c['lane'])):
        signatures[item['measure']].append((rounded(item['beat_offset']), item['lane']))
    result = {}
    for lesson in knowledge['lessons']:
        for example in lesson['examples']:
            if example.get('song') != chart['song'] or example.get('difficulty') != chart['difficulty']:
                continue
            ref = example['measure']
            expected = signatures.get(ref)
            if not expected:
                continue
            for measure, sig in signatures.items():
                if measure != ref and not example.get('propagate_to_identical_button_sequences'):
                    continue
                if sig != expected:
                    continue
                result[measure] = {**lesson['classification'], 'reference_measure': ref,
                                   'rule_id': lesson['id'],
                                   'basis': 'explicit_user_feedback' if measure == ref else 'identical_button_sequence_to_user_example',
                                   'difficulty_observation': lesson['observation']}
    return result


def reversals(chart):
    by_knob = defaultdict(list)
    for item in chart['knob_moves']:
        distance = abs(item['end']['position'] - item['start']['position'])
        if distance >= MIN_MOVE_DISTANCE:
            by_knob[item['knob']].append({'start_q': q(item['start']), 'end_q': q(item['end']),
                                          'direction': item['direction'], 'id': item['id'], 'kind': 'move'})
    for item in chart['slams']:
        if abs(item['to_position'] - item['from_position']) >= MIN_MOVE_DISTANCE:
            by_knob[item['knob']].append({'start_q': q(item), 'end_q': q(item),
                                          'direction': item['direction'], 'id': item['id'], 'kind': 'slam'})
    out = []
    for knob, items in by_knob.items():
        items.sort(key=lambda item: (item['start_q'], item['end_q'], item['id']))
        for prev, current in zip(items, items[1:]):
            gap = current['start_q'] - prev['end_q']
            if -COINCIDENCE_BEATS <= gap <= REVERSAL_JOIN_BEATS and current['direction'] != prev['direction']:
                out.append({'knob': knob, 'quarter_beat': current['start_q'],
                            'event_ids': [prev['id'], current['id']],
                            'from_kind': prev['kind'], 'to_kind': current['kind'],
                            'gap_quarter_beats': rounded(gap),
                            'interpretation': 'observable_direction_change_candidate_pending_raster_review'})
    return out


def make_features(chart, time, taps, all_groups, repeated, alternating, reverse, first, last, classifications):
    low = time.start[first]
    high = time.start[last] + time.length[last]
    start_seconds, end_seconds = time.seconds(low), time.seconds(high)
    duration = end_seconds - start_seconds
    selected = [item for item in taps if low - EPS <= q(item) < high - EPS]
    local_groups = {beat: events for beat, events in all_groups.items() if low - EPS <= beat < high - EPS}
    chips = [item for item in selected if item['input_kind'] == 'chip']
    hold_starts = [item for item in selected if item['input_kind'] == 'hold_start']
    overlapping_holds = [item for item in chart['holds'] if q(item['start']) < high - EPS and q(item['end']) > low + EPS]
    hold_intervals = [(item['start']['seconds_from_chart_start'], item['end']['seconds_from_chart_start']) for item in overlapping_holds]
    hold_any, hold_maximum = overlap_duration(hold_intervals, start_seconds, end_seconds)
    hold_two, _ = overlap_duration(hold_intervals, start_seconds, end_seconds, minimum=2)
    held_lane_seconds = sum(max(0, min(z, end_seconds) - max(a, start_seconds)) for a, z in hold_intervals)
    held_at_tap, held_evidence = 0, []
    max_pressed_at_onset = 0
    for beat, items in local_groups.items():
        # Already-held inputs: do not count a new hold start twice.
        active = [h for h in overlapping_holds if q(h['start']) < beat - EPS and q(h['end']) > beat + EPS]
        held_lanes = {h['lane'] for h in active}
        new_lanes = {item['lane'] for item in items}
        max_pressed_at_onset = max(max_pressed_at_onset, len(held_lanes | new_lanes))
        if held_lanes:
            held_at_tap += len(items)
            held_evidence.append({'quarter_beat': beat, 'held_lanes': sorted(held_lanes),
                                  'input_lanes': sorted(new_lanes),
                                  'event_ids': [item['id'] for item in items],
                                  'hold_ids': [item['id'] for item in active]})
    slams = [item for item in chart['slams'] if low - EPS <= q(item) < high - EPS]
    moves = [item for item in chart['knob_moves'] if q(item['start']) < high - EPS and q(item['end']) > low + EPS]
    move_intervals = [(item['start']['seconds_from_chart_start'], item['end']['seconds_from_chart_start']) for item in moves]
    move_any, _ = overlap_duration(move_intervals, start_seconds, end_seconds)
    both_move, _ = overlap_duration(move_intervals, start_seconds, end_seconds, minimum=2)
    during_move, near_slam = [], []
    for item in selected:
        beat = q(item)
        moving = [m for m in moves if q(m['start']) - EPS <= beat <= q(m['end']) + EPS]
        nearby = [s for s in chart['slams'] if abs(q(s) - beat) <= COINCIDENCE_BEATS + EPS]
        if moving:
            during_move.append({'input_id': item['id'], 'quarter_beat': beat,
                                'lane': item['lane'], 'move_ids': [m['id'] for m in moving],
                                'knobs': sorted({m['knob'] for m in moving})})
        if nearby:
            near_slam.append({'input_id': item['id'], 'quarter_beat': beat, 'lane': item['lane'],
                              'slam_ids': [s['id'] for s in nearby],
                              'maximum_delta_quarter_beats': rounded(max(abs(q(s) - beat) for s in nearby))})
    onset_times = [time.seconds(beat) for beat in local_groups]
    intervals = [b - a for a, b in zip(onset_times, onset_times[1:])]
    chords = [{'quarter_beat': beat, 'lanes': sorted(item['lane'] for item in items),
               'event_ids': [item['id'] for item in items]}
              for beat, items in local_groups.items() if len(items) > 1]
    # A regular run is reported with its complete global context even if it
    # crosses a measure boundary. The local overlap count prevents double totals.
    def local_runs(runs):
        result = []
        ids = {item['id'] for item in selected}
        for run in runs:
            local_ids = [event_id for event_id in run['event_ids'] if event_id in ids]
            if local_ids:
                result.append({**run, 'inputs_in_window': len(local_ids)})
        return result
    local_repeat, local_alternating = local_runs(repeated), local_runs(alternating)
    local_reverse = [r for r in reverse if low - EPS <= r['quarter_beat'] < high - EPS]
    bpms = sorted({bpm for i, (beat, bpm) in enumerate(time.tempos)
                   if beat < high and (time.tempos[i + 1][0] if i + 1 < len(time.tempos) else time.end) > low})
    return {'start_measure': first, 'end_measure': last,
            'start': time.point(low), 'end': time.point(high),
            'duration_quarter_beats': rounded(high - low), 'duration_seconds': rounded(duration), 'bpms': bpms,
            'ranking_eligible': first <= chart['_last_action_measure'] and last <= chart['_last_action_measure'],
            'inputs': {'chip_count': len(chips), 'hold_start_count': len(hold_starts),
                       'button_start_count': len(selected), 'distinct_onsets': len(local_groups),
                       'button_starts_per_second': rounded(len(selected) / duration),
                       'onsets_per_second': rounded(len(local_groups) / duration),
                       'minimum_onset_gap_seconds': rounded(min(intervals)) if intervals else None,
                       'shortest_gap_repetitions': sum(abs(gap - min(intervals)) < EPS for gap in intervals) if intervals else 0,
                       'lane_start_counts': dict(Counter(item['lane'] for item in selected)),
                       'FX_starts': sum(item['lane'].startswith('FX-') for item in selected)},
            'chords': {'onset_count': len(chords), 'maximum_simultaneous_starts': max((len(items) for items in local_groups.values()), default=0),
                       'maximum_distinct_pressed_lanes_at_onset': max_pressed_at_onset, 'evidence': chords},
            'holds': {'overlapping_objects': len(overlapping_holds), 'active_union_seconds': rounded(hold_any),
                      'two_or_more_active_seconds': rounded(hold_two), 'held_lane_seconds': rounded(held_lane_seconds),
                      'maximum_concurrent_holds': hold_maximum, 'button_starts_during_existing_hold': held_at_tap,
                      'evidence': held_evidence},
            'knobs': {'slam_count': len(slams), 'moving_intervals_overlapping': len(moves),
                      'movement_union_seconds': rounded(move_any), 'two_knob_movement_seconds': rounded(both_move),
                      'button_starts_during_movement': len(during_move),
                      'button_starts_coincident_with_slam': len(near_slam),
                      'direction_change_candidates': len(local_reverse),
                      'slam_ids': [s['id'] for s in slams], 'move_ids': [m['id'] for m in moves],
                      'movement_button_evidence': during_move, 'slam_button_evidence': near_slam,
                      'direction_change_evidence': local_reverse},
            'rhythm': rhythm_description(local_groups),
            'repeated_single_button_runs': local_repeat,
            'alternating_single_BT_runs': local_alternating,
            'pattern_classifications': [{'measure': measure, **classification} for measure, classification in classifications.items()
                                        if first <= measure <= last]}


def candidate_lists(rows):
    axes = [('tapping_rate', '초당 버튼 입력 시작', lambda r: r['inputs']['button_starts_per_second'], 'inputs.button_starts_per_second', 'inputs/s'),
            ('chord_frequency', '초당 동시입력 발생', lambda r: r['chords']['onset_count'] / r['duration_seconds'], 'chords.onset_count / duration_seconds', 'onsets/s'),
            ('hold_and_tapping', '롱노트 유지 중 버튼 입력 시작', lambda r: r['holds']['button_starts_during_existing_hold'] / r['duration_seconds'], 'holds.button_starts_during_existing_hold / duration_seconds', 'inputs/s'),
            ('movement_and_tapping', '노브 이동 중 버튼 입력 시작', lambda r: r['knobs']['button_starts_during_movement'] / r['duration_seconds'], 'knobs.button_starts_during_movement / duration_seconds', 'inputs/s'),
            ('slam_and_tapping', '직각과 동시인 버튼 입력 시작', lambda r: r['knobs']['button_starts_coincident_with_slam'] / r['duration_seconds'], 'knobs.button_starts_coincident_with_slam / duration_seconds', 'inputs/s'),
            ('slam_rate', '초당 직각', lambda r: r['knobs']['slam_count'] / r['duration_seconds'], 'knobs.slam_count / duration_seconds', 'slams/s'),
            ('knob_direction_changes', '초당 노브 방향 전환 후보', lambda r: r['knobs']['direction_change_candidates'] / r['duration_seconds'], 'knobs.direction_change_candidates / duration_seconds', 'changes/s'),
            ('two_knob_movement', '두 노브 동시 이동 시간 비율', lambda r: r['knobs']['two_knob_movement_seconds'] / r['duration_seconds'], 'knobs.two_knob_movement_seconds / duration_seconds', 'fraction'),
            ('regular_alternation', '동일 간격 BT 교대 입력 수', lambda r: max((v['inputs_in_window'] for v in r['alternating_single_BT_runs'] if v['inputs_in_window'] >= 6), default=0), 'alternating_single_BT_runs.inputs_in_window maximum (minimum 6)', 'inputs'),
            ('repetition', '연속 단일 버튼 반복 입력 수', lambda r: max((v['inputs_in_window'] for v in r['repeated_single_button_runs'] if v['inputs_in_window'] >= 4), default=0), 'repeated_single_button_runs.inputs_in_window maximum (minimum 4)', 'inputs')]
    result = {}
    for name, title, key, field, unit in axes:
        eligible = [row for row in rows if row['ranking_eligible'] and key(row) > 0]
        ranked = sorted(eligible, key=lambda row: (-key(row), row['start_measure']))
        # Ranked overlapping windows can hide other regions. Retain the complete
        # top windows while also offering non-overlapping representatives.
        representatives = []
        for row in ranked:
            if not any(row['start_measure'] <= other['end_measure'] and row['end_measure'] >= other['start_measure']
                       for other in representatives):
                representatives.append(row)
            if len(representatives) >= 5:
                break
        def evidence(row):
            return {'start_measure': row['start_measure'], 'end_measure': row['end_measure'],
                    'value': rounded(key(row)), 'unit': unit, 'metric': field,
                    'description': title, 'duration_seconds': row['duration_seconds'],
                    'button_start_count': row['inputs']['button_start_count'],
                    'slam_count': row['knobs']['slam_count'],
                    'maximum_simultaneous_starts': row['chords']['maximum_simultaneous_starts'],
                    'interpretation': 'high_observed_load_on_this_axis_not_validated_difficulty'}
        result[name] = {'description': title, 'ranking_basis': field,
                        'top_windows': [evidence(row) for row in ranked[:8]],
                        'nonoverlapping_representatives': [evidence(row) for row in representatives]}
    return result


def algorithm_checks():
    def event(beat, lane, i):
        return {'id': str(i), 'lane': lane, 'measure': 1, 'beat_offset': beat,
                'quarter_beat': beat, 'seconds_from_chart_start': beat / 4}
    alternating = [event(i / 4, 'BT-A' if i % 2 == 0 else 'BT-B', i) for i in range(8)]
    assert regular_runs(groups(alternating), 'alternating')[0]['count'] == 8
    interrupted = alternating[:4] + [event(1, 'FX-L', 100)] + alternating[5:]
    assert not regular_runs(groups(interrupted), 'alternating')
    chord = alternating + [event(1, 'BT-C', 100)]
    assert not regular_runs(groups(chord), 'alternating')
    jack = [event(i / 4, 'BT-D', i) for i in range(12)]
    assert regular_runs(groups(jack), 'repeat')[0]['count'] == 12
    assert overlap_duration([(0, 1), (1, 2)], 0, 2, 2)[0] == 0
    assert overlap_duration([(0, 2), (1, 3)], 0, 3, 2)[0] == 1
    return ['ABAB regular single BT sequence retained', 'FX interrupts ABAB', 'chord interrupts ABAB',
            'sustained equal-interval single-lane repetition retained',
            'touching hold intervals do not create false concurrency', 'overlapping hold duration is integrated']


def main():
    source = (ROOT / 'chart-full.json').read_bytes()
    knowledge_bytes = KNOWLEDGE.read_bytes()
    chart = json.loads(source)
    knowledge = json.loads(knowledge_bytes)
    calibration = load('calibration-full.json')
    chart['_last_action_measure'] = calibration['last_observed_action']['measure']
    time = Time(chart)
    # Raw object count is intentionally separate from the in-game chain count.
    taps = [{**stamp(c), 'lane': c['lane'], 'id': c['id'], 'input_kind': 'chip'} for c in chart['chips']]
    taps += [{**stamp(h['start']), 'lane': h['lane'], 'id': h['id'], 'input_kind': 'hold_start'} for h in chart['holds']]
    taps.sort(key=lambda t: (q(t), t['lane'], t['id']))
    all_groups = groups(taps)
    repeated = regular_runs(all_groups, 'repeat')
    alternating = regular_runs(all_groups, 'alternating')
    reverse = reversals(chart)
    classifications = calibrated_classes(chart, knowledge)
    per_measure = [make_features(chart, time, taps, all_groups, repeated, alternating, reverse, m, m, classifications)
                   for m in sorted(time.start)]
    windows = [make_features(chart, time, taps, all_groups, repeated, alternating, reverse, m, m + 1, classifications)
               for m in sorted(time.start) if m + 1 in time.start]
    candidates = candidate_lists(windows)
    result = {'schema_version': '1.0.0', 'song': chart['song'], 'difficulty': chart['difficulty'],
              'source_file': 'chart-full.json', 'source_sha256': hashlib.sha256(source).hexdigest(),
              'knowledge_file': str(KNOWLEDGE.relative_to(ROOT.parents[2])).replace('\\', '/'),
              'knowledge_sha256': hashlib.sha256(knowledge_bytes).hexdigest(),
              'review_status': 'objective_features_pending_human_review',
              'difficulty_prediction_evaluated': False,
              'definitions': {'input': 'chip or hold start; hold releases and ticks excluded',
                              'onset': 'one or more button starts at the same quarter-beat time',
                              'quarter_beat': 'quarter note; per-measure lengths and BPM map respected',
                              'stationary_knob': 'connectivity retained in chart; no assumed hand occupancy',
                              'slam_button_coincidence_tolerance_quarter_beats': COINCIDENCE_BEATS,
                              'direction_change_join_gap_max_quarter_beats': REVERSAL_JOIN_BEATS,
                              'direction_change_min_normalized_distance': MIN_MOVE_DISTANCE,
                              'regular_run_interval_tolerance_quarter_beats': EPS,
                              'ABAB': 'minimum six equal-interval consecutive single BT starts; FX/chords interrupt',
                              'repeat': 'minimum four equal-interval consecutive single inputs in one lane',
                              'laser_community_term': 'sustained button repetition; never an alias for all knob geometry',
                              'end_interval': 'half-open measure windows; full global runs included with a local count'},
              'limitations': ['Workload is not a validated difficulty estimate or universal ranking.',
                              'A single chart cannot measure cross-chart difficulty prediction accuracy.',
                              'Clear difficulty, score difficulty and individual weaknesses require separate human labels.',
                              'ABAB evidence does not select one-handed or variable fingering.',
                              'Knob movement/button coincidence suggests a coordination demand without proving hand allocation.',
                              'Raster timing and slam direction remain subject to source/user review.',
                              'Minimum onset gap alone is not sustained speed; count and interval histogram are also retained.',
                              'Adjacent-window metrics differ in duration under changing meter and tempo; rates use actual seconds.'],
              'ranking_scope': {'last_observed_action': calibration['last_observed_action'],
                                'empty_rendered_tail_excluded_after_measure': chart['_last_action_measure'],
                                'ranking_is_independent_per_axis': True},
              'summary': {'button_starts': len(taps), 'chips': len(chart['chips']), 'hold_starts': len(chart['holds']),
                          'measures': len(per_measure), 'sliding_two_measure_windows': len(windows),
                          'repeated_single_button_runs': len(repeated), 'alternating_single_BT_runs': len(alternating),
                          'direction_change_candidates': len(reverse), 'user_calibrated_label_measures': sorted(classifications)},
              'per_measure': per_measure, 'sliding_two_measure_windows': windows,
              'candidates': candidates, 'global_repeated_single_button_runs': repeated,
              'global_alternating_single_BT_runs': alternating}
    errors = []
    if sum(row['inputs']['chip_count'] for row in per_measure) != len(chart['chips']):
        errors.append('chip_count_partition_mismatch')
    if sum(row['inputs']['hold_start_count'] for row in per_measure) != len(chart['holds']):
        errors.append('hold_start_partition_mismatch')
    if sum(row['knobs']['slam_count'] for row in per_measure) != len(chart['slams']):
        errors.append('slam_partition_mismatch')
    start_keys = Counter((q(tap), tap['lane']) for tap in taps)
    duplicate_input_starts = [key for key, count in start_keys.items() if count > 1]
    if duplicate_input_starts:
        errors.append('same_lane_duplicate_input_starts')
    for row in per_measure + windows:
        if row['duration_seconds'] <= 0 or not row['bpms']:
            errors.append('invalid_window_time')
        for name, value in row['inputs'].items():
            if isinstance(value, (int, float)) and (not math.isfinite(value) or value < 0):
                errors.append('invalid_input_metric:' + name)
        for subtree in ('holds', 'knobs'):
            for name, value in row[subtree].items():
                if name.endswith('_seconds') and not 0 <= value <= row['duration_seconds'] + EPS and name != 'held_lane_seconds':
                    errors.append('union_duration_outside_window:' + name)
    typed_points = [c for c in chart['chips']] + [s for s in chart['slams']]
    typed_points += [i[k] for kind in ('holds', 'knob_moves') for i in chart[kind] for k in ('start', 'end')]
    typed_points += chart['tempo_events']
    maximum_seconds_error = max(abs(time.seconds(q(point)) - point['seconds_from_chart_start']) for point in typed_points)
    if maximum_seconds_error > 0.000002:
        errors.append('canonical_seconds_vs_tempo_integral_mismatch')
    if not any(row['inputs']['button_start_count'] > 0 for row in per_measure):
        errors.append('no_button_features')
    if not any(row['knobs']['button_starts_during_movement'] > 0 for row in per_measure):
        errors.append('no_movement_button_features')
    if not any(row['holds']['button_starts_during_existing_hold'] > 0 for row in per_measure):
        errors.append('no_hold_button_features')
    if not classifications.get(55, {}).get('primary') == 'BT·FX 복합':
        errors.append('user_calibration_measure55_missing')
    tests = algorithm_checks()
    template = {'schema_version': '1.0.0', 'chart_source': 'chart-full.json',
                'chart_sha256': result['source_sha256'], 'measurement_status': 'not_yet_evaluated',
                'accuracy_result': None, 'predictions_frozen_at': None,
                'instructions': ['Freeze machine candidate ranges/reasons before collecting evaluation labels.',
                                 'Ask for difficult ranges without showing machine candidates first, to reduce anchoring.',
                                 'Evaluate clear and score goals separately; record skill level and individual weaknesses.',
                                 'Compare range overlap and reason agreement, not agreement on an arbitrary numeric score.',
                                 'Use additional unseen charts for generalization; this single chart is a calibration example.'],
                'evaluation_dimensions': {'range_localization': 'measure-range overlap and hit rate within a stated tolerance',
                                          'reason_agreement': 'human-reviewed main gameplay classification plus secondary shape/rhythm',
                                          'false_positives': 'machine candidate not judged difficult for the chosen goal/player',
                                          'false_negatives': 'human difficult region absent from candidates',
                                          'personalization': 'repeat separately by player skill and weakness'},
                'human_labels': [], 'blind_predictions': [],
                'new_human_label_template': {'reviewer': None, 'date': None,
                                             'clear_vs_score': None, 'player_skill_context': None,
                                             'personal_weaknesses': [], 'start_measure': None, 'end_measure': None,
                                             'difficulty_judgement': None, 'reason': None,
                                             'reviewed_pattern': {'primary': None, 'secondary': []},
                                             'fingering_observation': None, 'machine_candidates_seen_before_label': None},
                'new_blind_prediction_template': {'created_at': None, 'model_or_rule_version': None,
                                                  'goal_clear_vs_score': None, 'start_measure': None, 'end_measure': None,
                                                  'reason': None, 'evidence_metric_paths': [], 'user_labels_seen': False}}
    validation = {'schema_version': '1.0.0', 'source_sha256': result['source_sha256'],
                  'errors': errors, 'algorithm_checks_passed': tests,
                  'maximum_canonical_seconds_error': rounded(maximum_seconds_error),
                  'partition_totals': {'chips': sum(r['inputs']['chip_count'] for r in per_measure),
                                       'holds': sum(r['inputs']['hold_start_count'] for r in per_measure),
                                       'slams': sum(r['knobs']['slam_count'] for r in per_measure)},
                  'tempo_events': len(chart['tempo_events']),
                  'same_lane_duplicate_input_starts': duplicate_input_starts,
                  'non_four_beat_measures': [m['measure'] for m in chart['measures'] if m['beats_per_measure'] != 4],
                  'empty_tail_after_measure': chart['_last_action_measure'],
                  'human_difficulty_labels': 0, 'prediction_accuracy_measured': False}
    if (ROOT / 'chart-full.json').read_bytes() != source or KNOWLEDGE.read_bytes() != knowledge_bytes:
        raise RuntimeError('Source or knowledge changed during analysis; rerun')
    for name, data in [('workload-features.json', result), ('workload-validation.json', validation),
                       ('difficulty-evaluation-template.json', template)]:
        (ROOT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'summary': result['summary'], 'validation_errors': errors,
                      'candidate_representatives': {k: v['nonoverlapping_representatives'][:3] for k, v in candidates.items()}}, ensure_ascii=False))
    if errors:
        raise ValueError('See workload-validation.json')


if __name__ == '__main__':
    main()
