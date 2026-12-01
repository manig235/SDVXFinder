# SDVX Helper

GitHub 저장소 이름은 **SDVXFinder**입니다. SQLite DB, 전체 corpus 수집 파일,
로컬 검토 스냅샷과 배포 압축 파일은 Git에서 제외합니다. 소스 코드, 샘플,
수집 메타데이터와 검증 결과는 저장소에 보존합니다.

DB를 외부/네트워크 폴더에 두려면 `database-paths.example.json`을
`database-paths.local.json`으로 복사하고 `database_root`를 실제 저장 위치로
설정합니다. 이 로컬 설정은 Git에 올라가지 않습니다.
`SDVX_DATABASE_ROOT` 환경 변수를 지정하면 로컬 설정보다 우선합니다.
설정이 없으면 기존 프로젝트 내부 경로를 사용합니다. 별도로 지정한
`--db` 경로는 그대로 사용합니다.

저장 위치 아래에는 `db/sdvx-patterns.sqlite`, `search_index/index.sqlite`,
`pattern_taxonomy/catalog.sqlite`, `corpus/corpus.sqlite` 구조를 유지합니다.
기존 파일을 옮길 때는 로컬 웹 서버와 DB 빌더를 종료한 뒤
`python tools/migrate_databases.py <저장위치>`를 실행합니다. 이 도구는
SHA-256 일치와 SQLite `quick_check`를 확인하고 로컬 설정을 만듭니다.
앱 실행을 확인한 후 같은 명령에 `--remove-originals`를 추가하면
양쪽 체크섬을 다시 확인하고 원본을 정리합니다. DB가 변경되면 정리를
중단합니다. 네트워크 DB 쓰기는 WAL 대신 DELETE 저널을 사용합니다.
공유 폴더 연결이 필요하며, 빌드는 한 컴퓨터에서 한 번에 하나씩 실행합니다.
OCI 배포 번들은 공유 DB를 읽어 서버용 독립 스냅샷으로 패키징합니다.

SDVX 채보의 원본 래스터와 픽셀 근거를 보존하면서 버튼·홀드·노브를 마디/박 단위로 전사하고, 플레이 주분류와 모양·리듬을 분리해 분석한다.

현재 새로 DB화한 최고 난도 채보는 Daisycutter, Dyscontrolled Galaxy, び, Chrono Diver -PENDULUMs-의 MXM 4개다. 출처 메타데이터와 PNG는 2026-10-24에 수집했다. 소수 레벨은 SDVX INDEX 카탈로그의 원값이며 이 프로젝트가 추정한 난이도가 아니다.

- [비교 뷰어](db/report.html): 곡 선택, 마디별 입력 지표, 주요 구절, 반복·트릴 탐색.
- 전체 채보 구절 검색 화면: `python -m search_index.web` 실행 후 Chrome에서 `http://127.0.0.1:18766/` 접속. 카드형 곡 목록에서 제목이나 난이도를 누르면 채보 선택 오버레이가 열립니다. 제목·난이도 배지·BPM을 한 줄에 표시하며 채보의 두 지점 클릭으로 구간을 선택하고 드래그로 이동합니다. 숫자 범위 입력과 직접 배열 입력 UI는 제외했습니다. 검색 결과와 원본/결과 비교는 오버레이 안에서 표시합니다. [실행 안내](search_index/README.md#chrome에서-사용하기).
- [분석 보고서](db/analysis-report.md): 한국어 주분류·보조 특징·마디별 근거.
- SQLite DB `db/sdvx-patterns.sqlite`(위에서 설정한 DB 저장 위치 기준): 원본 JSON과 정규화된 이벤트·경로·마디 지표.
- [목록](db/catalog.json), [통합 검증](db/validation.json), [SQL 예제](db/queries.sql).

DB 재생성은 프로젝트 루트에서 `python tools/build_chart_db.py`를 실행한다. Python 3.9 이상이면 통합 DB를 만들 수 있고, 원본 이미지부터 다시 전사하는 개별 파이프라인은 Python 3.12와 Pillow를 권장한다. 각 채보의 `samples/<곡>/README.md`에 재현 명령이 있다.

버튼·홀드 색상 검출은 NumPy가 있으면 `tools/fast_button_raster.py`의 배열 연산을 사용한다. Bl∞min', Dyscontrolled Galaxy, び, Daisycutter 및 Daisycutter 추출기를 재사용하는 연속형 채보에 적용되며, NumPy가 없으면 기존 Pillow 방식으로 동작한다. 기존 픽셀 잔여 감사와 독립 검증은 유지한다. `python tools/benchmark_button_extraction.py`로 전사 파일을 덮어쓰지 않고 두 방식의 전체 출력 일치 여부와 처리 시간을 비교할 수 있다. 이 측정은 버튼·홀드 처리만 포함하며 노브 전사·다운로드·보고서 생성은 제외한다.

[18·19레벨 무작위 6채보 속도 평가](benchmarks/2026-10-24-random-18-19/report.md)는 별도 수집한 6채보의 전체 전사·자동 검증·기초 특징 계산과 다운로드 시간을 기록한다. `tools/benchmark_random_charts.py collect`로 동결된 추첨 목록을 수집하고 `analyze`로 재측정한다. Python 3.12·Pillow·NumPy 환경을 사용했으며 전사 속도와 사람 검토 전 정확도 상태를 구분했다.

`pattern-knowledge.json`은 사용자 용어와 분류 보정의 공통 기준이다. 기존 Bl∞min' MXM 분석은 `samples/bloomin-mxm`에 보존되어 있다.

[1~20레벨 전체 corpus](corpus/README.md)는 동결된 SDVX INDEX 카탈로그의 2,320곡·8,658채보를 수집·전사한다. 기존 17~20레벨 1,922채보에 1~16레벨 6,736채보를 추가했으며 기존 성공 자료를 재사용한다. 완료 마커와 SHA256가 일치한 자료만 검색에 사용할 수 있다. `tools/start_full_corpus_build.ps1`으로 수집·재시도·DB 병합·깊은 검증·검색 색인 갱신을 이어 실행한다. 통합 진행은 `corpus/progress-all.json`, 실행 상태와 최종 결과는 `corpus/build-summary-all.json`에서 확인한다. `running`은 구축 중이며 전체 완료를 뜻하지 않는다.

노브 간략화는 추출과 분리한 [별도 파이프라인](pipelines/README.md)으로 다룬다. 사이트가 제공하는 간략화 레이어를 직접 사용하며, DaisyCutter는 `python -m pipelines.sdvxindex_simplified --sample samples/daisycutter-mxm`으로 수집·비교한다. 결과는 `samples/daisycutter-mxm/site-simplified/`에 저장한다.

전사 결과는 사람 검토 전이다. 객체 수와 게임 체인 수를 구별하며, 물리적 손 배치·개인 체감 난이도·정량 난이도 순위는 이 데이터에서 확정하지 않는다.
