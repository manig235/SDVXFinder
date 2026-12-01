"""Record user feedback separately from the frozen first prediction."""
from pathlib import Path
import json

ROOT=Path(__file__).parent
KNOWLEDGE=ROOT.parents[2]/'pattern-knowledge.json'
FEEDBACK=ROOT/'difficulty-feedback.json'
DATE='2026-10-24'

lessons=[
    {'id':'simple-trill-density-is-not-difficulty','recorded_date':DATE,'source':'explicit_user_feedback',
     'observation':"Bl∞min' MXM 126~127마디는 밀도가 높지만 단순 트릴이라 난이도가 그리 높지 않다고 사용자가 확인했다.",
     'reusable_rule':'입력 밀도를 바로 난도로 환산하지 않는다. 반복 구조의 단순성과 안정적으로 나눠 처리할 수 있는지를 함께 평가한다.',
     'application_boundary':'모든 트릴이 쉽다는 규칙이 아니다. 속도·지속 시간·배치 폭·원핸드 여부·노브 동시 처리 조건이 달라지면 별도로 판단한다. 특정 운지나 수치 가중치는 이 피드백으로 확정하지 않는다.',
     'classification':{'primary':'단순 트릴','secondary':['BT·FX 동시입력']},
     'reference_cases':[{'song':"Bl∞min'",'difficulty':'MXM','measures':[126,127],
                         'qualitative_difficulty':'high_density_but_not_correspondingly_high_difficulty',
                         'status':'user_confirmed_reference_case'}]},
    {'id':'bloomin-96-99-difficulty-needs-reassessment','recorded_date':DATE,'source':'explicit_user_feedback',
     'observation':"사용자는 Bl∞min' MXM 96~99마디가 예상보다 어렵지는 않을 것 같다고 말했으며, 더 숙련된 플레이어에게 확인한 후 알려주기로 했다.",
     'reusable_rule':'96~99마디의 롱잡 난점 예측은 과대평가 가능성을 표시하고 추가 의견이 오기 전까지 잠정 판단으로 둔다.',
     'application_boundary':'아직 전문가 합의나 확정 난도 정답이 아니다. 클리어·스코어 중 어느 관점인지도 미지정이다. 롱노트 중 다른 입력 횟수만으로 어려움을 확정하거나 모든 롱잡에 일반화하지 않는다.',
     'reference_cases':[{'song':"Bl∞min'",'difficulty':'MXM','measures':[96,99],
                         'status':'tentative_user_assessment_expert_feedback_pending',
                         'clear_vs_score':None,'follow_up_owner':'user'}]}
]


def main():
    knowledge=json.loads(KNOWLEDGE.read_text(encoding='utf-8'))
    ids={entry['id'] for entry in knowledge['lessons']}
    knowledge['lessons'].extend(lesson for lesson in lessons if lesson['id'] not in ids)
    KNOWLEDGE.write_text(json.dumps(knowledge,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    feedback=json.loads(FEEDBACK.read_text(encoding='utf-8')) if FEEDBACK.exists() else {
        'schema_version':'1.0.0','prediction_file':'difficulty-prediction-v1.json',
        'prediction_kept_unchanged':True,'accuracy_result':None,'feedback':[]}
    existing={entry['id'] for entry in feedback['feedback']}
    for lesson in lessons:
        if lesson['id'] in existing:continue
        case=lesson['reference_cases'][0]
        feedback['feedback'].append({'id':lesson['id'],'recorded_date':DATE,'source':'explicit_user_feedback',
            'observation':lesson['observation'],'measures':case['measures'],'status':case['status'],
            'clear_vs_score':None,'machine_candidates_seen_before_label':True,
            'expert_consensus_received':False,
            'assessment_update':'support_relative_ease_despite_density' if case['measures']==[126,127] else 'reduce_confidence_in_previous_difficulty_hypothesis',
            'new_hardness_rank':None})
    FEEDBACK.write_text(json.dumps(feedback,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'new_lesson_ids':[lesson['id'] for lesson in lessons],'feedback_records':len(feedback['feedback']),
                      'prediction_file_changed':False,'expert_feedback_pending':[96,99]}))


if __name__=='__main__':main()
