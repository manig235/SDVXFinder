# 2GB 호스팅을 위한 검색 메모리 평가

Windows에서 검색 프로세스의 private commit을 **1,024 MiB로 강제 제한**했다. 2 GiB 서버 중 나머지 1 GiB는 OS·웹 서버·파일 캐시 예산으로 남기는 가정이다. 실제 2GB Linux VM 전체 메모리 제한 실험은 아니다.

64 MiB 제한 프로세스의 128 MiB 할당이 MemoryError로 거부되는지 먼저 검사했다. SQLite cache는 연결당 16 MiB, mmap은 0, temp_store는 FILE로 설정했다. 동시 검색은 1개, 결과는 20개이며 UTF-8 JSON 직렬화도 측정에 포함했다.

## 데이터와 검증

- snapshot: `snapshot.sqlite`, 533,020,672바이트.
- SHA256: `14bbf08abb11bab0cc7690a35e07c57911ff1e293e3adcba9e4550cb8c58f61c`.
- 1,904채보 / 1,307,715입력 타점 / generation 2291. 전체 corpus 1,922개와 구분한다.
- Python 3.9.7, SQLite 3.36.0.
- 일반 검색 3종의 제한 유무 결과 동일: True. 3회 반복 결과 동일: True.

## 관측 결과

메모리는 OS native lifetime peak 값이다. 일반 검색은 같은 프로세스로 3회씩 반복했다. 나머지는 검색별 새 프로세스로 실행했고 설정된 시간 제한을 넘으면 종료했다. 시간 제한으로 끝난 검색의 메모리 값은 중단 시점까지 관측된 값이다.

| 검색 | 상태 | 시간(초) | 최대 private commit(MiB) | 최대 working set(MiB) |
|---|---|---:|---:|---:|
| source-3beats (3회 중앙값) | 완료 | 0.045 | 60.4 | 70.5 |
| source-2beats-mirror (3회 중앙값) | 완료 | 0.240 | 61.7 | 71.4 |
| explicit-6inputs (3회 중앙값) | 완료 | 0.865 | 61.7 | 71.4 |
| single-input-speed-filter | 완료 | 0.961 | 161.2 | 172.1 |
| stairs-4inputs | 완료 | 37.115 | 98.7 | 108.6 |
| repeat-4inputs-relaxed | 완료 | 23.947 | 76.1 | 86.1 |
| pair-2inputs-relaxed | 완료 | 55.231 | 123.9 | 134.0 |
| single-input-relaxed | 시간 제한으로 중단 | 60.109 | 207.8 | 217.7 |

최대 private commit: **207.8 MiB**, working set: **217.7 MiB**.

## 해석과 운영 조건

- 관측한 검색 프로세스 메모리는 2GB 구성에서 시험할 여유가 있다. OS·HTTP 서버를 포함한 전체 적합성과 모든 검색의 완주는 미검증이다.
- 짧고 흔한 배열의 처리 시간은 별개다. 결과 20개여도 후보 전체를 검사하므로 결과 개수 제한만으로 처리 시간을 제한할 수 없다.
- 검색 worker 1개, 동시 검색 1개로 시작하고 대기 수와 검색 시간에 상한을 둔다. 프로세스 증가 시 메모리 사용량은 미측정이다.
- OS 파일 캐시는 프로세스 제한 바깥이다. OS 캐시를 비우지 않았고, 저가 공유 CPU·ARM·Linux의 속도는 이 PC와 다를 수 있다.
- 실제 2GB Linux VM/cgroup에서는 HTTP 부하와 총메모리를 측정해야 한다. 데이터 수집·갱신·DB 구축은 이번 측정 범위 밖이다.

원시값: `report.json`과 각 `*.jsonl`. 재현 스크립트: `tools/benchmark_hosting_memory.py`. 원래 검색 DB와 검색 알고리즘은 변경하지 않았다.

재실행: `python tools/benchmark_hosting_memory.py --output benchmarks/hosting-memory-new-run`. 출력 폴더가 이미 있으면 덮어쓰지 않는다. `--timeout` 기본값은 검색별 프로세스 60초다.
