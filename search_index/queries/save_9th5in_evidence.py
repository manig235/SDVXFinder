"""Save this user feedback and a comparison of unchanged source raster crops."""
import json
import shutil
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parents[2]
out = root / 'samples/user-feedback/2026-10-25'
out.mkdir(parents=True, exist_ok=True)
source = Path('C:/Users/Manig/AppData/Local/Temp/codex-clipboard-cc10dcc4-3187-4b46-b4cc-96cdfd6b4269.png')
shutil.copyfile(source, out / '9th5in-compound-selection.png')
record = {
    'date': '2026-10-25', 'attribution': 'user', 'song': '9TH5IN', 'difficulty': 'MXM',
    'user_location': '100번마디쯤',
    'user_report': 'FX 복합이라 되게 어렵다. 비슷한 채보를 찾지만 검색 결과가 나오지 않았다.',
    'image': {'original_path': str(source), 'saved_path': 'samples/user-feedback/2026-10-25/9th5in-compound-selection.png'},
    'assistant_source_check': {
        'chart_key': '1583-mxm', 'sha256': 'cc8edac6b7189b79b61bc06ebf409cc5728678b8ba11a1c40d03f0baa3c0affa',
        'selection_start': '101:3', 'selection_end_exclusive': '102:1',
        'selection_sequence': ['B+C+L+R', 'A', 'D+L+R', 'A+C'],
        'context': '99–102마디', 'source_raster_checked': True,
        'review_status': 'raster_transcription_pending_human_review'},
    'search_diagnosis': {'exact_other_song_matches_with_mirror': 0, 'selected_range_taxonomy_descriptor': None,
                         'full_99_to_102_exact_other_song_matches_with_mirror': 0, 'production_search_modified': False},
    'candidate_evidence': 'search_index/queries/9th5in-compound-candidates.json',
    'limits': ['개인 경험을 공통 난도 순위로 일반화하지 않는다.', '실패 원인·운지·연습 효과는 확인되지 않았다.',
               '후보는 양 FX+BT / BT 반복 구조의 부분 유사 후보이며 정확한 버튼열은 다르다.']}
(out / '9th5in-compound-feedback.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
font = ImageFont.truetype('C:/Windows/Fonts/malgun.ttf', 20)
small = ImageFont.truetype('C:/Windows/Fonts/malgun.ttf', 16)
items = [
    ('9TH5IN MXM', '101–102마디 / 222 BPM 8분', '1583-mxm-101-102-original.png'),
    ('ULTRACHARGE MXM', '36마디 / 220 BPM 8분', '2397-mxm-36-36-original.png'),
    ('Any％ MXM', '49마디 / 157 BPM 12분', '2400-mxm-49-49-original.png'),
    ('Halloween Is Chaos MXM', '73마디 / 197 BPM 8분', '1822-mxm-73-73-original.png'),
    ('Barbless Ego GRV', '4마디 / 150 BPM 8분', '1345-grv-4-4-original.png')]
width = 330
canvas = Image.new('RGB', (width * len(items), 950), '#17191e')
d = ImageDraw.Draw(canvas)
for i, (title, detail, file) in enumerate(items):
    d.text((i * width + 10, 12), title, font=font, fill='white')
    d.text((i * width + 10, 43), detail, font=small, fill='#b7c7dc')
    im = Image.open(root / 'search_index/queries' / file).convert('RGB')
    canvas.paste(im, (i * width + 10, 80))
d.text((10, 925), '원본 래스터 발췌 · 아래→위 진행 · 그림 간격은 실제 게임 스크롤 속도가 아님 · 완전 일치 배열 아님', font=small, fill='#c6cad2')
canvas.save(root / 'search_index/queries/9th5in-comparison.png')
print('Saved feedback and comparison; knowledge JSON valid:', len(json.loads((root / 'pattern-knowledge.json').read_text(encoding='utf-8'))['lessons']))
