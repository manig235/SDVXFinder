"""Download public source evidence; no login, native chart, or private data used."""
from pathlib import Path
import urllib.request,concurrent.futures,json
P=Path(__file__).parent/'source';P.mkdir(exist_ok=True)
BASE='https://sdvxindexasset.com/img/1389_bi_risshu/1389_bi_risshu_5m_xl_columns/'
NAMES=['lane.png','text_normal.png','buttons_normal.png','holds_normal.png','laser_left_normal.png','laser_right_normal.png','laser_left_icon_normal.png','laser_right_icon_normal.png','chain_events_holds_normal.png','chain_events_track1_normal.png','chain_events_track8_normal.png']
def download(pair):
 name,url=pair
 with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})) as response:
  data=response.read()
 (P/name).write_bytes(data)
 return {'path':'source/'+name,'url':url,'bytes':len(data)}
pairs=[(name,BASE+name) for name in NAMES]+[('song-detail.json','https://sdvxindex.com/song-data/1389xa.json')]
result=list(concurrent.futures.ThreadPoolExecutor(6).map(download,pairs))
(P.parent/'source-manifest.json').write_text(json.dumps({'retrieved_date':'2026-10-24','sources':result},ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result))
