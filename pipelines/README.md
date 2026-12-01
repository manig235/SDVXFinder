# 간략화 노브 수집 파이프라인

기본 경로는 SDVX INDEX가 직접 제공하는 `simplified.normal` PNG 레이어를 수집하는 것이다. 로컬에서 사이트의 간략화 알고리즘을 재구현하지 않는다.

프로젝트 루트에서 실행한다.

```powershell
python -m pipelines.sdvxindex_simplified --sample samples/daisycutter-mxm
```

이미 수집한 파일만으로 비교 화면을 다시 만들려면 다음을 실행한다.

```powershell
python -m pipelines.sdvxindex_simplified --sample samples/daisycutter-mxm --offline
```

입력은 기존 `source/song-source.json` 또는 `source/song-detail.json`의 원본 메타데이터와 `full/calibration-full.json`이다. `xlChartLayers.horizontal.simplified.normal`의 인덱스로 레이어 URL을 선택한다. 일반·간략화 양쪽이 사용하는 PNG를 받아 `site-simplified/source/`에 보관하며, 기존 일반 레이어는 SHA-256이 원본 manifest와 일치하면 복사해서 사용한다.

출력은 추출 결과 `full/`과 분리한 `samples/<곡>/site-simplified/`에 저장한다.

- `source/*.png`, `source/song-metadata.json`: 사이트가 제공한 파일 그대로.
- `normal-composite.png`, `simplified-composite.png`: 비교용 합성 이미지.
- `review.html`: 전곡을 2마디씩 확인하는 오프라인 비교 화면.
- `manifest.json`: 실제 URL·사이트 선택 인덱스·파일 해시·구현 버전.
- `validation.json`: PNG 형식·크기 일치·전 마디 수록·원본 입력 불변 검증.

체인 틱과 PUC 페이스 텍스트는 선택적 오버레이이므로 합성 미리보기에서는 숨기고 원본 파일은 보관한다. 미리보기의 JPEG는 표시용이며 원본 PNG를 대신하지 않는다.

이 단계는 기존 추출 파이프라인이나 DB를 재생성하지 않고, `full/chart-full.json`도 수정하지 않는다. 사이트의 간략화가 사용자 휴리스틱과 완전히 동일하다고 가정하지 않으며, 이 단계에서 이벤트 재전사나 난이도 점수 계산을 수행하지 않는다. 과거 `full/knob-simplification.json`은 예전 로컬 규칙으로 만든 결과이므로 이 수집 단계의 입력으로 사용하지 않는다.
