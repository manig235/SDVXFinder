"""Compare the accepted entry marker with an opt-in horizontal arrowhead."""
import argparse
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default='benchmarks/slam-arrow-preview-2026-10-25')
    args = parser.parse_args()
    out = ROOT/args.out
    out.mkdir(parents=True, exist_ok=True)
    # Saved API snapshot: exact same events used for the entry-marker review.
    data = json.loads((ROOT/'benchmarks/slam-direction-preview-2026-10-25/pure-ruby-48.json').read_text(encoding='utf-8'))['columns'][0]
    mirror = copy.deepcopy(data)
    mirror['slams'] = [[1-k, q, 1-a, 1-b] for k, q, a, b in data['slams']]
    mirror['chips'], mirror['paths'] = [], []
    fixture = {'original': data, 'mirror': mirror}
    (out/'fixtures.json').write_text(json.dumps(fixture, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    script = (ROOT/'tools/json-chart-renderer.js').read_text(encoding='utf-8')
    page = '''<!doctype html><html lang="ko"><meta charset="utf-8"><title>직각 노브 화살촉 비교</title>
<style>*{box-sizing:border-box}body{background:#101216;color:#edf1f7;font:15px/1.6 "Malgun Gothic",sans-serif;margin:0;padding:24px}main{max-width:910px;margin:auto}h1{font-size:23px;margin:0 0 8px}p{color:#bac8d6;font-size:13px;margin:5px 0 20px}.row{display:flex;gap:18px;align-items:start;margin:20px 0}section{background:#17202a;border:1px solid #34404e;border-radius:8px;padding:16px;flex:1}h2{font-size:16px;margin:0 0 8px}.pair{display:flex;justify-content:center;gap:18px}figure{margin:0}figcaption{text-align:center;font-size:12px;color:#bac8d6;margin:0 0 12px}canvas{display:block}.note{font-size:13px;color:#9febef}@media(max-width:850px){.row{flex-wrap:wrap}}</style>
<main><h1>직각 노브 · 작은 화살촉 추가 비교</h1><p>왼쪽은 현재 진입 표시, 오른쪽은 진입 표시를 유지하고 막대 안에 작은 화살촉을 추가한 시험안입니다.</p>
<div class="row"><section><h2>Pure Ruby MXM · 48마디</h2><p>첨부 화면과 같은 채보 · 실제 전사 데이터</p><div class="pair"><figure><figcaption>진입 표시만</figcaption><canvas id="entry"></canvas></figure><figure><figcaption>진입 표시 + 화살촉</figcaption><canvas id="arrow"></canvas></figure></div></section>
<section><h2>반대 방향 확인</h2><p>좌우 반전한 표시 검사 · 실제 원본 채보 아님</p><div class="pair"><figure><figcaption>진입 표시만</figcaption><canvas id="mirror-entry"></canvas></figure><figure><figcaption>진입 표시 + 화살촉</figcaption><canvas id="mirror-arrow"></canvas></figure></div></section></div>
<p class="note">화살촉은 저장된 출발 → 도착 방향을 가리킵니다. 비교 화면에서만 켠 옵션이며 현재 검색 화면은 진입 표시를 유지합니다.</p></main>'''
    page += '<script>'+script+'\nconst fixture='+json.dumps(fixture, ensure_ascii=False).replace('<','\\u003c')+''';
renderChart(document.getElementById('entry'),fixture.original);
renderChart(document.getElementById('arrow'),fixture.original,2,{slamArrows:true});
renderChart(document.getElementById('mirror-entry'),fixture.mirror);
renderChart(document.getElementById('mirror-arrow'),fixture.mirror,2,{slamArrows:true});
</script></html>'''
    (out/'comparison.html').write_text(page, encoding='utf-8')
    print(str(out/'comparison.html'))


if __name__ == '__main__':
    main()
