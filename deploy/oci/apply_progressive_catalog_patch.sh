#!/usr/bin/env bash
set -euo pipefail
archive="${1:?Catalog patch archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-catalog.XXXXXX)
backup="/opt/sdvx-helper-backups/catalog-progressive-$(date -u +%Y%m%dT%H%M%SZ)"
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$archive" "$stage" "$active" <<'PY'
import hashlib,json,sqlite3,sys,tarfile
from pathlib import Path
archive,stage,active=map(Path,sys.argv[1:])
allowed={'search_index/web.py','search_index/catalog.py','search_index/catalog-cache.json',
         'search_index/web_assets/app.js','search_index/web_assets/style.css','tools/build_catalog_cache.py'}
with tarfile.open(archive) as tar:
    members=tar.getmembers()
    assert len(members)==len(allowed)+1
    assert {m.name for m in members}==allowed|{'patch-manifest.json'}
    assert all(m.isfile() for m in members)
    tar.extractall(stage,members=members)
m=json.loads((stage/'patch-manifest.json').read_text())
assert set(m['files'])==set(m['expected_remote'])==allowed
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
for name,wanted in m['files'].items():
    assert sha(stage/name)==wanted,'Upload mismatch: '+name
    assert sha(active/name)==m['expected_remote'][name],'Server changed since preflight: '+name
    if name.endswith('.py'):compile((stage/name).read_text(),name,'exec')
cache=json.loads((stage/'search_index/catalog-cache.json').read_text())
with sqlite3.connect((active/'search_index/index.sqlite').as_uri()+'?mode=ro',uri=True) as db:
    generation=int(db.execute("SELECT value FROM meta WHERE key='generation'").fetchone()[0])
    keys={r[0] for r in db.execute('SELECT chart_key FROM charts')}
assert cache['catalog']['generation']==generation
assert {c['key'] for c in cache['catalog']['charts']}==keys
assert cache['catalog']['indexed']==len(keys)
assert cache['metadata_sha256']==sha(active/'search_index/web_assets/song-meta.json')
assert cache['summary_sha256']==sha(active/'corpus/build-summary-all.json')
print('Release hashes, existing revision, index generation and metadata verified',flush=True)
PY
files=(search_index/web.py search_index/catalog.py search_index/catalog-cache.json search_index/web_assets/app.js search_index/web_assets/style.css tools/build_catalog_cache.py)
mkdir -p "$backup/search_index/web_assets" "$backup/tools"
for name in "${files[@]}"; do if [[ -f "$active/$name" ]]; then cp -p "$active/$name" "$backup/$name"; fi; done
cp "$stage/patch-manifest.json" "$backup/patch-manifest.json"
switched=0
rollback() {
    if (( switched )); then
        systemctl stop sdvx-helper || true
        for name in "${files[@]}"; do
            if [[ -f "$backup/$name" ]]; then cp -p "$backup/$name" "$active/$name"; else rm -f "$active/$name"; fi
        done
        systemctl start sdvx-helper
        printf 'Catalog update failed; restored from %s\n' "$backup" >&2
    fi
}
trap rollback ERR
switched=1
systemctl stop sdvx-helper
for name in "${files[@]}"; do
    install -o root -g sdvx-helper -m 0640 "$stage/$name" "$active/$name"
    if command -v restorecon >/dev/null 2>&1; then restorecon "$active/$name"; fi
done
systemctl start sdvx-helper
healthy=0
for attempt in {1..120}; do
    if curl --connect-timeout 2 --max-time 3 -fsS -o /dev/null http://127.0.0.1:18766/ 2>/dev/null; then healthy=1; break; fi
    sleep 1
done
[[ $healthy -eq 1 ]]
"$python_bin" - "$stage/patch-manifest.json" <<'PY'
import gzip,hashlib,json,sys,time,urllib.request
m=json.load(open(sys.argv[1]))
base='http://127.0.0.1:18766'
for name in ('app.js','style.css'):
    assert hashlib.sha256(urllib.request.urlopen(base+'/'+name).read()).hexdigest()==m['files']['search_index/web_assets/'+name]
def fetch(route):
    t=time.perf_counter()
    request=urllib.request.Request(base+route,headers={'Accept-Encoding':'gzip'})
    with urllib.request.urlopen(request,timeout=15) as response:
        raw=response.read()
        assert response.headers['Content-Encoding']=='gzip'
        data=json.loads(gzip.decompress(raw))
    return data,{'seconds':round(time.perf_counter()-t,3),'bytes':len(raw)}
initial,first_measure=fetch('/api/catalog?initial=48')
p=initial['pagination']
assert 48<=len(initial['charts'])<200 and p['has_more']
assert set(initial['metadata']['charts'])=={c['key'] for c in initial['charts']}
rest,rest_measure=fetch('/api/catalog?offset=%s&limit=10000&generation=%s'%(p['next_offset'],initial['generation']))
assert not rest['pagination']['has_more']
assert len(initial['charts'])+len(rest['charts'])==initial['indexed']
assert len({c['key'] for c in initial['charts']+rest['charts']})==initial['indexed']
assert initial['indexed']>=8659
print(json.dumps({'initial':first_measure,'background':rest_measure,'charts':initial['indexed'],'generation':initial['generation']}),flush=True)
PY
switched=0
trap - ERR
printf 'Progressive catalog deployment successful. Backup: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
