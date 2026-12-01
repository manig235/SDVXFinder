"""Freeze the first qualitative difficulty hypothesis before new user feedback.

This is a reasoned assessment of one chart, not a calibrated grade model.
It intentionally does not alter the source transcription or learned user rules.
"""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).parent
TARGET=ROOT/'difficulty-prediction-v1.json'


def main():
    if TARGET.exists():
        raise FileExistsError('The frozen prediction already exists. Create a new version instead of rewriting it.')
    chart_bytes=(ROOT/'chart-full.json').read_bytes()
    chart=json.loads(chart_bytes)
    features=json.loads((ROOT/'workload-features.json').read_text(encoding='utf-8'))
    knowledge_path=ROOT.parents[2]/'pattern-knowledge.json'
    def window(a):
        return next(w for w in features['sliding_two_measure_windows'] if w['start_measure']==a)
    def evidence(a):
        w=window(a)
        return {'range':[a,w['end_measure']],'duration_seconds':w['duration_seconds'],
                'button_starts':w['inputs']['button_start_count'],'distinct_button_onsets':w['inputs']['distinct_onsets'],
                'button_starts_per_second':w['inputs']['button_starts_per_second'],
                'minimum_onset_gap_seconds':w['inputs']['minimum_onset_gap_seconds'],
                'chord_onsets':w['chords']['onset_count'],'slams':w['knobs']['slam_count'],
                'button_starts_during_existing_hold':w['holds']['button_starts_during_existing_hold'],
                'button_starts_during_knob_movement':w['knobs']['button_starts_during_movement'],
                'button_starts_coincident_with_slam':w['knobs']['button_starts_coincident_with_slam']}
    regions=[
        {'id':'entry-79-80','measures':[79,80],'peak_measures':[80],
         'primary':'BT·FX 복합과 직각 노브에 따른 손 전환',
         'secondary':['79마디 16분에서 80마디 24분으로 가속','양쪽 방향으로 되돌아오는 버튼열'],
         'clear_priority':1,'score_priority':1,'confidence':'medium',
         'measured_evidence':evidence(79),
         'reason':'80마디는 24개의 단일 버튼 입력이 1/6박 간격으로 이어지고 직각·FX가 매 박 겹친다. 최고속 부근의 버튼열 진입과 손을 되돌릴 여유가 주요 부담으로 예상된다.',
         'fingering_hypothesis':'일부 구간은 원핸드, 일부는 가변 처리 가능. 전 구간 한손 고정이라고 단정하지 않는다.'},
        {'id':'compound-116-119','measures':[116,119],'peak_measures':[117,118,119],
         'primary':'직각 노브와 트릴의 복합',
         'secondary':['117마디 12분 B–D 트릴','118마디 연타 및 FX 전환','119마디 후반 24분 C–B 트릴'],
         'clear_priority':2,'score_priority':2,'confidence':'medium',
         'measured_evidence':[evidence(117),evidence(118)],
         'reason':'117~118마디의 직각 18회가 버튼 입력과 함께 발생한다. 노브와 트릴의 동기화, 처리 손의 전환, 119마디의 빠른 트릴 진입이 연속된다.',
         'fingering_hypothesis':'117마디는 왼쪽 노브와 B–D 트릴의 동시성 때문에 오른손 원핸드 부담이 예상되며, 직각 사이 가변 처리의 여지는 남긴다. 119마디 후반 트릴은 양손 처리 가능성을 별도로 본다.'},
        {'id':'compound-55-58','measures':[55,58],
         'primary':'BT·FX 복합','secondary':['16분 왕복계단','직각 노브와 FX의 동시 입력'],
         'clear_priority':3,'score_priority':4,'confidence':'medium',
         'classification_basis':'User calibration at measure55; measure57 has the identical button phrase. This is not a new blind classification.',
         'measured_evidence':[evidence(55),evidence(57)],
         'reason':'16분 버튼 흐름 속 FX와 직각이 겹친다. 버튼 순서뿐 아니라 직각 처리 후 손을 돌려 쓰는 타이밍 때문에 지속적인 부담이 예상된다.'},
        {'id':'hold-96-99','measures':[96,99],'peak_measures':[97,98],
         'primary':'롱잡과 동시입력','secondary':['BT 롱노트 유지·교체','BT 동시입력에서 FX 롱노트로 연결'],
         'clear_priority':5,'score_priority':3,'confidence':'medium',
         'measured_evidence':[evidence(96),evidence(97),evidence(98)],
         'reason':'97~98마디에서는 기존 롱노트를 유지하는 동안 다른 입력 시작 24회가 발생한다. 손가락 유지와 해제 순서가 주요 부담이며, 입력 시점·롱노트 유지 정확도 때문에 스코어 난점 우선순위를 높인다.'},
        {'id':'chord-trill-126-127','measures':[126,127],
         'primary':'BT·FX 동시입력 트릴','secondary':['(C+FX-R) ↔ (B+FX-L)','16분 동시입력 반복'],
         'clear_priority':4,'score_priority':5,'confidence':'medium',
         'measured_evidence':evidence(126),
         'reason':'두 마디 입력 시작 수는 최고지만, 반복되는 두 조합을 양손에 나눠 처리할 수 있어 최고난도로 바로 연결하지 않는다. 반복 구간의 치기 시점은 16분이며, 각 손의 반복은 8분이 될 수 있다.',
         'fingering_hypothesis':'C+FX-R을 오른손, B+FX-L을 왼손에 배분하는 안정적인 후보 운지를 가정한다.'},
        {'id':'knob-93','measures':[93,93],
         'primary':'양 노브 방향 전환','secondary':['양 노브 직각과 사선의 연결','레인 밖으로 뻗는 표시'],
         'clear_priority':None,'score_priority':None,'confidence':'medium_low',
         'reason':'노브 방향을 아직 익히지 못했을 때는 위험한 구간이지만 버튼 입력이 없어 양손을 노브에 쓸 수 있다. 암기 후에는 80마디나 116~119마디보다 부담이 작아질 것으로 예상한다. 그림의 길이를 물리 회전량으로 직접 환산하지 않는다.'}
    ]
    beat_seconds=60/234
    result={'schema_version':'1.0.0','prediction_id':'bloomin-mxm-difficulty-v1',
            'frozen_at_utc':datetime.now(timezone.utc).isoformat(),
            'song':chart['song'],'difficulty':chart['difficulty'],
            'chart_sha256':hashlib.sha256(chart_bytes).hexdigest(),
            'workload_sha256':hashlib.sha256((ROOT/'workload-features.json').read_bytes()).hexdigest(),
            'knowledge_sha256':hashlib.sha256(knowledge_path.read_bytes()).hexdigest(),
            'status':'qualitative_prediction_pending_user_comparison',
            'new_human_difficulty_labels_received_for_this_prediction':False,
            'known_user_calibrations':['55마디의 BT·FX 복합 주분류','트릴 용어와 117·119마디 패턴 명칭'],
            'assessment_scope':'relative local difficulty inside this chart; no calibrated rating within level20',
            'overall_hypothesis':'고속 BT·FX 복합과 원핸드·가변 처리 전환이 중심. 80마디 및 116~119마디를 우선 난점으로 예상한다.',
            'regions':regions,
            'clear_priority_order':[r['id'] for r in sorted([r for r in regions if r['clear_priority']],key=lambda r:r['clear_priority'])],
            'score_priority_order':[r['id'] for r in sorted([r for r in regions if r['score_priority']],key=lambda r:r['score_priority'])],
            'cadence_reference_at_234_bpm':{'sixteenth_onsets_per_second':4/beat_seconds,
                                           'twenty_fourth_onsets_per_second':6/beat_seconds,
                                           'twelfth_onsets_per_second':3/beat_seconds},
            'uncertainty':['These priorities are an assessment, not validated difficulty measurements.',
                           'Clear and score priorities can change with the player and fingering.',
                           'Known user pattern calibrations are disclosed and are not blind test successes.',
                           'Knob stationary connectivity alone does not prove that a hand is occupied.'],
            'human_feedback':[],'accuracy_result':None}
    TARGET.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'path':str(TARGET),'regions':len(regions),'chart_hash_matches':features['source_sha256']==result['chart_sha256'],
                      'clear_priority_order':result['clear_priority_order'],'score_priority_order':result['score_priority_order']}))


if __name__=='__main__':main()
