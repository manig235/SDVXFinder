"""Download the public raster layers used by SDVX INDEX for this chart."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import requests
from PIL import Image

ROOT = Path(__file__).parent
SOURCE = ROOT / 'source'
HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://sdvxindex.com/'}
NAMES = {'lane.png', 'holds_normal.png', 'laser_left_normal.png',
         'laser_left_icon_normal.png', 'laser_right_normal.png',
         'laser_right_icon_normal.png', 'text_normal.png', 'buttons_normal.png',
         'chain_events_holds_normal.png', 'chain_events_track1_normal.png',
         'chain_events_track8_normal.png'}

def get(url):
    response = requests.get(url + '?x=1', headers=HEADERS, timeout=45)
    response.raise_for_status()
    path = SOURCE / url.rsplit('/', 1)[-1]
    path.write_bytes(response.content)
    return {'file': path.name, 'url': url, 'bytes': len(response.content),
            'size': list(Image.open(path).size),
            'sha256': hashlib.sha256(response.content).hexdigest()}

def main():
    SOURCE.mkdir(parents=True, exist_ok=True)
    metadata = json.loads((SOURCE/'song-source.json').read_text(encoding='utf-8'))
    difficulty = next(d for d in metadata['difficulties'] if d['type']=='maximum')
    urls = [u for u in difficulty['xlChartLayers']['horizontal']['sources'][:12]
            if u.rsplit('/', 1)[-1] in NAMES]
    with ThreadPoolExecutor(max_workers=6) as pool:
        files = list(pool.map(get, urls))
    manifest = {'retrieved_date': '2026-10-24', 'chart_url': 'https://sdvxindex.com/s/1663/5/',
                'metadata_url': 'https://sdvxindex.com/song-data/1663xa.json', 'files': files}
    (SOURCE/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(files))

if __name__ == '__main__':
    main()
