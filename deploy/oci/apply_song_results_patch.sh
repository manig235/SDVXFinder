#!/usr/bin/env bash
set -euo pipefail
archive="${1:?Patch archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-song-results.XXXXXX)
backup="/opt/sdvx-helper-backups/song-results-$(date -u +%Y%m%dT%H%M%SZ)"
[[ -d "$active" && ! -e "$backup" ]]
tar -xzf "$archive" -C "$stage"
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$stage" "$active" <<'PY'
import hashlib,json,sys
from pathlib import Path
stage,active=map(Path,sys.argv[1:])
m=json.loads((stage/'patch-manifest.json').read_text())
expected={'search_index/search.py','search_index/web.py','search_index/web_assets/index.html',
          'search_index/web_assets/app.js','search_index/web_assets/explorer.js','search_index/web_assets/style.css'}
assert set(m['files'])==set(m['expected_remote'])==expected
for name,wanted in m['files'].items():
    assert hashlib.sha256((stage/name).read_bytes()).hexdigest()==wanted, 'Upload mismatch: '+name
    assert hashlib.sha256((active/name).read_bytes()).hexdigest()==m['expected_remote'][name], 'Remote changed: '+name
    if name.endswith('.py'): compile((stage/name).read_text(),name,'exec')
app=(stage/'search_index/web_assets/app.js').read_text()
renderer=(active/'tools/json-chart-renderer.js').read_text()
assert 'ChartViewport.' not in app or 'const ChartViewport=' in renderer, 'App requires an unavailable chart renderer'
print('Patch hashes and current server revision verified',flush=True)
PY
files=(search_index/search.py search_index/web.py search_index/web_assets/index.html search_index/web_assets/app.js search_index/web_assets/explorer.js search_index/web_assets/style.css)
mkdir -p "$backup"
for name in "${files[@]}"; do
    mkdir -p "$backup/$(dirname "$name")"
    cp -p "$active/$name" "$backup/$name"
done
cp "$stage/patch-manifest.json" "$backup/patch-manifest.json"
switched=0
rollback() {
    if (( switched )); then
        systemctl stop sdvx-helper || true
        for name in "${files[@]}"; do cp -p "$backup/$name" "$active/$name"; done
        systemctl start sdvx-helper
        printf 'Update failed; restored backup: %s\n' "$backup" >&2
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
    if curl --connect-timeout 2 --max-time 3 -fsS -o /dev/null http://127.0.0.1:18766/song-meta.json 2>/dev/null; then
        healthy=1
        break
    fi
    sleep 1
done
[[ $healthy -eq 1 ]]
"$python_bin" - "$stage" <<'PY'
import hashlib,json,sys,urllib.request
from pathlib import Path
base='http://127.0.0.1:18766'
manifest=json.loads((Path(sys.argv[1])/'patch-manifest.json').read_text())
for asset in ('index.html','app.js','explorer.js','style.css'):
    content=urllib.request.urlopen(base+('/' if asset=='index.html' else '/'+asset)).read()
    assert hashlib.sha256(content).hexdigest()==manifest['files']['search_index/web_assets/'+asset]
body={'chart_key':'1103-mxm','start':'16:0.25','end':'16:0.75','limit':20,'unique_songs':True}
def query(body):
    req=urllib.request.Request(base+'/api/search',json.dumps(body).encode(),{'Content-Type':'application/json'})
    return json.load(urllib.request.urlopen(req,timeout=60))
first=query(body)
assert len(first['results'])==20 and first['pagination']['has_more']
second=query({**body,'offset':first['pagination']['next_offset'],'expected_generation':first['metrics']['generation']})
assert len(second['results'])==20 and second['pagination']['total']==first['pagination']['total']
ids=[r['song_identity'] for page in (first,second) for r in page['results']]
assert len(ids)==len(set(ids))==40
print(json.dumps({'live_unique_songs':first['pagination']['total'],'two_pages':len(ids),'generation':first['metrics']['generation']}),flush=True)
PY
switched=0
trap - ERR
printf 'Deployment successful. Backup: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
