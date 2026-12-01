from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json
import urllib.request
from PIL import Image

ROOT = Path(__file__).parent
SOURCE = ROOT / 'source'
HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://sdvxindex.com/'}

def download(url):
    name = ('horizontal-' if '_xl_layers/' in url else '') + url.rsplit('/', 1)[-1]
    data = urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=45).read()
    (SOURCE / name).write_bytes(data)
    return {'file': name, 'url': url, 'size': Image.open(SOURCE / name).size}

if __name__ == '__main__':
    song = json.loads((SOURCE / 'song-detail.json').read_text(encoding='utf-8'))
    diff = next(d for d in song['difficulties'] if d['type'] == 'maximum')
    urls = [u for u in diff['xlChartLayers']['column']['sources'][:11] if 'chain_events' not in u]
    urls.extend(u for u in diff['xlChartLayers']['horizontal']['sources'][:11] if 'chain_events' not in u)
    with ThreadPoolExecutor(max_workers=6) as pool:
        manifest = list(pool.map(download, urls))
    (SOURCE / 'download-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(manifest)
