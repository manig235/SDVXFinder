from pathlib import Path
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).parent / 'source'
BASE = 'https://sdvxindexasset.com/img/1103_dyscontrolled_galaxy_kameria/1103_dyscontrolled_galaxy_kameria_5m_xl_columns/'
HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://sdvxindex.com/'}

def download(name):
    if name == 'song-detail.json':
        url = 'https://sdvxindex.com/song-data/1103xa.json?x=1'
    else:
        url = BASE + name + '?x=1'
    data = urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS)).read()
    (ROOT / name).write_bytes(data)
    return name, len(data)

if __name__ == '__main__':
    names = ['song-detail.json'] + [n + '.png' for n in ['lane', 'buttons_normal', 'holds_normal', 'text_normal', 'laser_left_normal', 'laser_left_icon_normal', 'laser_right_normal', 'laser_right_icon_normal']]
    print(list(ThreadPoolExecutor(8).map(download, names)))
