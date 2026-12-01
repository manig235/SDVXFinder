# Chrono Diver -PENDULUMs- MXM

출처: [SDVX INDEX 1260/5](https://sdvxindex.com/s/1260/5/), 조회 2026-10-24. 원 카탈로그 레벨 **19.3**, BPM **196**. 원문과 PNG, SHA256 근거를 보존했다.

`full/chart-full.json`에 전곡 버튼·홀드·노브·마디·박 데이터를 저장했다. 단타 1100개는 출처 chip_count1100과 일치한다. 물리적 홀드109개, 직각106개, 노브 경로76개, 이동구간26개, 연결27개다. 이 객체 수는 게임의 체인2612와 단위가 다르다.

주분류는 **BT·FX 복합**이다. 42~47마디는 이동하는 BT 동시치기 사이 FX가 끼며, 46마디는 버튼시작28개/22.867입력·초다. 85~92마디는 16분 계단 안에 FX와 BT 동시치기가 통합된다. 53~55마디는 노브 사선 중 12분 트릴 구절과 반복 입력이 겹친다. 95~98마디는 간격 확대 뒤 압축된 계단이 나타난다. 각 근거와 event ID는 `analysis.json`, 공통 정의와 마디별 지표는 `metrics.json`에 있다.

재생성: Python3.12+Pillow로 `python build_dataset.py` 다음 `python analyze_chart.py`. 처음 수집할 때는 `python download_source.py`를 사용한다. `build_dataset.py`는 프로젝트 기존 `samples/bloomin-mxm/full`의 글리프·노브 추출기를 치수와 소스 이름만 맞추어 재사용한다.

검증: 인쇄 마디번호104개 exact glyph 대조, 전체 48px/quarter 그리드 검사, 단타수 출처 대조, 버튼/홀드 색상픽셀 잔차0, 노브 유효행 미대표0, 독립 아이콘43개 전부 매칭. 구조·전체 DB 검증은 루트 `db/validation.json`에 별도로 기록한다.

사람 검토 전 래스터 전사다. 노브 시작점 모호성2건을 보존했고 마지막104마디는 다음 경계선이 없어 전체 박자를 미확인으로 표기했다. 음악·오디오 동기화, 강제 운지나 정량 난이도 예측을 확정하지 않았다.
