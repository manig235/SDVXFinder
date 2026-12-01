"""Save the public SDVX INDEX raster evidence for the two requested charts."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import sys
import urllib.request
from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
CHARTS = [('kamui-mxm', '2229', 'maximum', 'MXM', 5),
          ('everlasting-message-ult', '0636', 'ultimate', 'ULT', 6),
          ('akasha-mxm', '2085', 'maximum', 'MXM', 5),
          ('feels-seasickness-mxm', '1361', 'maximum', 'MXM', 5)]
NAMES = {'lane.png', 'holds_normal.png', 'buttons_normal.png', 'text_normal.png',
         'laser_left_normal.png', 'laser_right_normal.png',
         'laser_left_icon_normal.png', 'laser_right_icon_normal.png'}


def get(url):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0', 'Referer': 'https://sdvxindex.com/'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def main():
    requested = sys.argv[1:] or ['kamui-mxm', 'everlasting-message-ult']
    assert set(requested).issubset({c[0] for c in CHARTS}), requested
    for key, songid, typ, label, diffnum in CHARTS:
        if key not in requested:
            continue
        root = PROJECT / 'samples' / key
        source = root / 'source'
        source.mkdir(parents=True, exist_ok=True)
        (root / 'full').mkdir(exist_ok=True)
        metadata_url = f'https://sdvxindex.com/song-data/{songid}xa.json'
        raw = get(metadata_url)
        (source / 'song-source.json').write_bytes(raw)
        meta = json.loads(raw)
        difficulty = next(d for d in meta['difficulties'] if d['type'] == typ)
        urls = [u for u in difficulty['xlChartLayers']['horizontal']['sources']
                if u.rsplit('/', 1)[-1] in NAMES]
        assert len(urls) == len(NAMES)

        def save(url):
            data = get(url)
            path = source / url.rsplit('/', 1)[-1]
            path.write_bytes(data)
            return {'file': path.name, 'url': url, 'bytes': len(data),
                    'size': list(Image.open(path).size),
                    'sha256': hashlib.sha256(data).hexdigest()}

        with ThreadPoolExecutor(max_workers=6) as pool:
            files = list(pool.map(save, urls))
        chart_url = f'https://sdvxindex.com/s/{int(songid)}/{diffnum}/'
        manifest = {'retrieved_date': '2026-10-24', 'metadata_url': metadata_url,
                    'chart_url': chart_url, 'files': files}
        (source / 'manifest.json').write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        song = {'schema_version': '1.0', 'id': key, 'title': meta['title'],
                'artist': meta['artist'], 'difficulty': label,
                'difficulty_type': typ, 'level': difficulty['level'],
                'displayed_level': difficulty['level'], 'bpm': meta['bpm'],
                'source_url': chart_url, 'metadata_url': metadata_url,
                'retrieved_date': '2026-10-24', 'review_status': 'pending_user',
                'source_reported_counts': {k: int(difficulty[k]) for k in
                    ['chip_count', 'hold_count', 'tsumami_count', 'max_chain']},
                'count_semantics': 'hold_count and tsumami_count are chain contributions, not physical object counts.'}
        (root / 'song.json').write_text(
            json.dumps(song, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'key': key, 'title': meta['title'], 'bpm': meta['bpm'],
                          'level': difficulty['level'], 'chip_count': difficulty['chip_count'],
                          'size': files[0]['size']}, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    main()
