# 1~20레벨 전체 corpus

2026-10-24에 확보한 SDVX INDEX 카탈로그의 **2,320곡, 8,658채보(1~20레벨)**를 대상으로 구축한다. 2026-10-25에 기존 17~20레벨 1,922채보를 그대로 보존하고 1~16레벨 6,736채보를 추가했다. 이 수는 동결 카탈로그의 전체 범위이며 이후 사이트 갱신분을 포함한다고 보장하지 않는다. 출처 소수 레벨은 난도 예측값이 아니며 그대로 보존한다.

레벨별 채보 수: 1=25, 2=102, 3=268, 4=413, 5=619, 6=697, 7=253, 8=171, 9=200, 10=354, 11=431, 12=608, 13=713, 14=563, 15=567, 16=752, 17=859, 18=793, 19=234, 20=36.

`expansion-all-levels.json`은 확장 내역이며, 이전 manifest와 완료 보고서는 `history/before-all-levels-*/`에 보존한다. 기존 채보 레코드·출력 경로·샤드 배정·성공 파일은 변경하지 않았다. 목록에 들어간 것과 전사·DB 구축이 끝난 것은 구별한다.

- `manifest.json`: 동결된 전체 목록과 프로젝트 루트 기준 입력·출력 경로, 3개 샤드 배정.
- `status/<chart_key>.json`: 개별 처리 결과. **`status: success`이며 `chart_sha256`가 맞는 채보만 사용한다.** JSON 존재만으로 완료를 판단하지 않는다.
- `charts/<chart_key>/`: 새로 수집한 원본 PNG, 메타데이터, 전사, 검증, 특징. 기존 성공 자료는 manifest가 `samples/...`를 가리키며 수정하지 않는다.
- `progress.json`: 백그라운드 감독 프로세스와 3개 worker의 PID, 진행 상태, 성공·실패·대기 수.
- `progress-all.json`: 1~20레벨 전체의 최신 통합 진행 상태. 전체 진행은 이 파일을 기준으로 확인한다. 개수는 기록된 상태이며 깊은 검증 결과와 구별한다.
- `build-summary.json`: 감독 프로세스 종료 결과. 실패가 남으면 `finished_with_failures`로 표시한다.
- `build-summary-all.json`: 전체 실행 상태. `running`은 진행 중이며, 재시도·DB 병합·원본 SHA256와 모든 사건 시점 검증·검색 색인·재킷 수집까지 통과한 경우만 `complete`가 된다.
- `failure-queue-all-levels.json`: 현재 미완료·실패 목록과 단계·예외 요약. 실패 자료는 성공으로 간주하지 않는다.
- `search-audit-all-levels.json`: 최종 검색 DB의 manifest 키별 포함 여부·전사 SHA256 일치와 SQLite 검사.
- `corpus.sqlite`, `catalog.json`, `build-report.json`: 성공 자료를 병합한 DB snapshot. 구축 중에는 일부 완료분만 들어 있을 수 있다. 종료 시 자동으로 다시 병합한다.
- `verification.json`: manifest와 성공 자료 검증 결과.
- `logs/`: worker와 감독·병합·검증 로그.

`tools/start_full_corpus_build.ps1`은 Python 3.12와 Pillow·NumPy가 포함된 런타임으로 전체 감독 프로세스를 숨김 실행한다. 3개의 독립 프로세스가 각 샤드 안에서는 순차적으로 전사하므로 추출기의 전역 상태가 다른 채보와 섞이지 않는다. SHA256가 일치하는 성공 자료를 건너뛰며 첫 처리 뒤 실패·미완료를 한 차례 더 시도한다. 이후 성공 자료 DB 병합, 깊은 원본 검증, 검색 색인 증분 갱신·최적화, 로컬 재킷 수집을 차례로 수행한다. 수집에는 네트워크 접근이 필요하다. OS 잠금으로 감독 프로세스와 샤드 중복 실행을 막는다.

```powershell
& .\tools\start_full_corpus_build.ps1
```

수집 중 기존 검색 DB를 계속 사용할 수 있다. 전체 처리 후 감독 프로세스가 `search_index/`의 증분 import를 실행한다. 외부 운영 서버 배포는 이 로컬 구축 과정에 포함하지 않는다. 예전 17~20레벨용 `start_corpus_build.ps1`, `finalize_corpus_build.py`는 기록·재현용이며 전체 확장 실행에는 위 명령을 사용한다.

2026-10-25 후속 복구: 8곡의 NOV·ADV·EXH 24채보에서 발생한 마디/BPM 글자 겹침과 격자 문제는 `tools/repair_all_levels_calibration.py`로 복구했다. 별도 보존한 공식 render JSON을 기존 보조 타이밍 대조 경로에 넣었으며, 원본 PNG·메타데이터 체크섬과 모든 버튼 경계·사건 시점 검증을 유지했다. `ゆうしゃのふゆやすみ`의 1/1 박자 구간은 온음표 단위의 native beat 내부에도 4분 격자가 있으므로 보조 격자 대조 목록에 그 위치를 추가했다. 좌표/시점 변환이나 허용 오차는 변경하지 않았다. 기존 보조 교정 7채보와 일반 벤치마크 6채보의 calibration JSON은 동일했다. 근거는 `qa/all-levels-calibration-repair/repair-report.json`, `grid-regression.json`에 있다.

복구와 기존 DB 병합이 겹쳤으므로 `tools/finish_full_corpus_repairs.py`를 단발 후속 작업으로 실행했다. 현재 감독 프로세스가 끝난 다음 완료 보고서를 확인하고, 복구 자료가 병합에서 빠졌으면 성공 자료를 재전사하지 않고 DB·검증·검색 반영을 다시 마무리한다. 로그는 `logs/all-levels/repair-finalization.*.log`이며, 이전 보고서는 `history/before-repair-finalization-*/`에 보존한다.

기본 성공은 원본 단타 수·색상 픽셀 잔여·시간 스키마 등의 자동 검사를 통과했다는 뜻이다. 모든 전사는 사람 검토 전이며 노브 경계·아이콘 등 잔여 검토 항목과 실패 로그를 그대로 보존한다. 전체 구축은 개인별 난도나 연습 효과 검증을 뜻하지 않는다. 사이트의 간략화 노브 표현 수집은 `pipelines/sdvxindex_simplified.py` 별도 파이프라인이며 이번 정상 원본 전사와 구별한다.
