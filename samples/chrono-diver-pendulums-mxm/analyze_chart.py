from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[1] / 'tools'))
from chart_metrics import measure_metrics

def main():
    path=ROOT/'full/chart-full.json'
    chart=json.loads(path.read_text(encoding='utf-8'))
    metrics=measure_metrics(chart)
    def evidence(a,z):
        ids=[c['id'] for c in chart['chips'] if a<=c['measure']<=z]
        ids += [h['id'] for h in chart['holds'] if a<=h['start']['measure']<=z]
        return ids
    observations=[
        {'id':'chord-fx-42-47','start_measure':42,'end_measure':47,'primary':'BT·FX 복합',
         'secondary':['이동하는 BT 2동시치기','동일 구절의 FX 삽입','16분 위치의 입력'],
         'description':'BT 2동시치기가 이동하는 사이에 FX가 끼며, 46마디는 BT+FX 동시입력과 BT 2동시치기가 이어진다.',
         'evidence':{'event_ids':evidence(42,47),'measure46_button_starts':28,'measure46_button_starts_per_second':22.866667},
         'status':'raster_supported_analysis_pending_user'},
        {'id':'trill-motion-53-55','start_measure':53,'end_measure':55,'primary':'노브·버튼 복합',
         'secondary':['12분 C–B 트릴 구절','12분 FX-R–FX-L 트릴 구절','같은 버튼 반복으로 구절 분리'],
         'description':'53~54마디의 C–B, 55마디의 FX-R–FX-L 입력은 1/3박 간격이다. 중간에 같은 버튼 반복이 있어 전 구간을 하나의 연속 트릴로 묶지 않는다. 노브 사선과 버튼 입력이 겹친다.',
         'evidence':{'event_ids':evidence(53,55),'moving_button_starts_by_measure':{str(r['measure']):r['button_move_count'] for r in metrics['per_measure'] if 53<=r['measure']<=55},
                     'detected_trill_runs':[r for r in metrics['singleton_trills'] if 53<=r['start']['measure']<=55]},
         'status':'raster_supported_analysis_pending_user'},
        {'id':'staircase-fx-85-92','start_measure':85,'end_measure':92,'primary':'BT·FX 복합',
         'secondary':['16분 계단·역방향 계단','BT 동시입력','구절 안의 FX 동시입력'],
         'description':'BT 계단의 진행 안에 FX와 BT 동시입력이 직접 통합된다. 모양인 계단보다 BT·FX 복합을 주분류로 둔다.',
         'evidence':{'event_ids':evidence(85,92),'example_measure':85,
                     'example_onsets':[{'beat_offset':c['beat_offset'],'lane':c['lane']} for c in chart['chips'] if c['measure']==85]},
         'knowledge_rule':'fx-integrated-staircase-is-compound','status':'raster_supported_analysis_pending_user'},
        {'id':'ending-interval-95-98','start_measure':95,'end_measure':98,'primary':'불규칙 리듬',
         'secondary':['입력 간격 확대','끝의 압축된 A→B→C→D 계단'],
         'description':'95~97마디는 래스터상 입력 간격이 대체로 확대되는 경향이 있고, 98마디의 네 BT는 4픽셀 간격으로 압축된다. 간격이 매번 커지는 것은 아니다. BPM196 표기는 유지되므로 별도 BPM 변화로 기록하지 않는다.',
         'evidence':{'event_ids':evidence(95,98),'measure98_source_event_y':[c['source_event_y'] for c in chart['chips'] if c['measure']==98],
                     'measure98_interval_quarter_beats':1/12},
         'status':'raster_supported_timing_needs_human_review'}
    ]
    analysis={'schema_version':'1.0.0','song':chart['song'],'difficulty':'MXM',
        'primary':'BT·FX 복합','secondary':['이동 동시치기','계단 구절','노브와 12분 트릴의 겹침','종반 불규칙 리듬'],
        'summary':'BPM196에서 BT 동시치기와 FX 입력이 촘촘하게 결합되는 버튼 복합 중심 채보. 중반의 노브+12분 트릴과 종반의 불규칙 간격이 별도 관찰 포인트다.',
        'observations':observations,'measured_summary':metrics['totals'],
        'limits':['주분류는 채보 배열 해석이며 검증된 난이도 점수가 아니다.','특정 손 배치, 강제 한손 여부, 보편적 난도 순위는 확정하지 않았다.',
                  '직각후 사선 시작점 모호성 2건과 끝 빈 마디의 전체 박자는 검토 대기다.']}
    chart['annotations']['pattern_labels']=observations
    for name,data in [('analysis.json',analysis),('metrics.json',metrics),('full/chart-full.json',chart)]:
        (ROOT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    readme='''# Chrono Diver -PENDULUMs- MXM

출처: [SDVX INDEX 1260/5](https://sdvxindex.com/s/1260/5/), 조회 2026-10-24. 원 카탈로그 레벨 **19.3**, BPM **196**. 원문과 PNG, SHA256 근거를 보존했다.

`full/chart-full.json`에 전곡 버튼·홀드·노브·마디·박 데이터를 저장했다. 단타 1100개는 출처 chip_count1100과 일치한다. 물리적 홀드109개, 직각106개, 노브 경로76개, 이동구간26개, 연결27개다. 이 객체 수는 게임의 체인2612와 단위가 다르다.

주분류는 **BT·FX 복합**이다. 42~47마디는 이동하는 BT 동시치기 사이 FX가 끼며, 46마디는 버튼시작28개/22.867입력·초다. 85~92마디는 16분 계단 안에 FX와 BT 동시치기가 통합된다. 53~55마디는 노브 사선 중 12분 트릴 구절과 반복 입력이 겹친다. 95~98마디는 간격 확대 뒤 압축된 계단이 나타난다. 각 근거와 event ID는 `analysis.json`, 공통 정의와 마디별 지표는 `metrics.json`에 있다.

재생성: Python3.12+Pillow로 `python build_dataset.py` 다음 `python analyze_chart.py`. 처음 수집할 때는 `python download_source.py`를 사용한다. `build_dataset.py`는 프로젝트 기존 `samples/bloomin-mxm/full`의 글리프·노브 추출기를 치수와 소스 이름만 맞추어 재사용한다.

검증: 인쇄 마디번호104개 exact glyph 대조, 전체 48px/quarter 그리드 검사, 단타수 출처 대조, 버튼/홀드 색상픽셀 잔차0, 노브 유효행 미대표0, 독립 아이콘43개 전부 매칭. 구조·전체 DB 검증은 루트 `db/validation.json`에 별도로 기록한다.

사람 검토 전 래스터 전사다. 노브 시작점 모호성2건을 보존했고 마지막104마디는 다음 경계선이 없어 전체 박자를 미확인으로 표기했다. 음악·오디오 동기화, 강제 운지나 정량 난이도 예측을 확정하지 않았다.
'''
    (ROOT/'README.md').write_text(readme,encoding='utf-8')

if __name__=='__main__':main()
