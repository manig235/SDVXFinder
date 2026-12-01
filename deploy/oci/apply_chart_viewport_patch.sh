#!/usr/bin/env bash
# Apply the reviewed chart viewport and knob filter update with rollback.
set -euo pipefail
archive="${1:?UI archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-chart-viewport.XXXXXX)
backup="/opt/sdvx-helper-backups/chart-viewport-$(date -u +%Y%m%dT%H%M%SZ)"
[[ -d "$active" && ! -e "$backup" ]]
tar -xzf "$archive" -C "$stage"
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$stage" "$active" <<'PY'
import hashlib,json,sys
from pathlib import Path
stage,active=map(Path,sys.argv[1:])
m=json.loads((stage/'patch-manifest.json').read_text())
expected={'search_index/web_assets/'+n for n in ('app.js','explorer.js','style.css','index.html')}
expected.update({'tools/json-chart-renderer.js','search_index/search.py'})
assert set(m['files'])==expected
for name,wanted in m['files'].items():
    assert hashlib.sha256((stage/name).read_bytes()).hexdigest()==wanted,'Upload mismatch: '+name
    assert hashlib.sha256((active/name).read_bytes()).hexdigest()==m['expected_remote'][name],'Remote changed since preflight: '+name
compile((stage/'search_index/search.py').read_text(),'search.py','exec')
print('Chart viewport hashes and existing revision verified',flush=True)
PY
files=(search_index/web_assets/app.js search_index/web_assets/explorer.js search_index/web_assets/style.css search_index/web_assets/index.html tools/json-chart-renderer.js search_index/search.py)
mkdir -p "$backup/search_index/web_assets" "$backup/tools"
for name in "${files[@]}"; do cp -p "$active/$name" "$backup/$name"; done
cp "$stage/patch-manifest.json" "$backup/patch-manifest.json"
switched=0
rollback() {
    if (( switched )); then
        systemctl stop sdvx-helper || true
        for name in "${files[@]}"; do cp -p "$backup/$name" "$active/$name"; done
        systemctl restart sdvx-helper
        printf 'Static UI update failed; restored from %s\n' "$backup" >&2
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
import hashlib,json,sys,urllib.request
m=json.load(open(sys.argv[1]))
base='http://127.0.0.1:18766'
for name,wanted in m['files'].items():
    if name.endswith('.py'): continue
    route='/' if name.endswith('/index.html') else '/chart-renderer.js' if name=='tools/json-chart-renderer.js' else '/'+name.rsplit('/',1)[1]
    assert hashlib.sha256(urllib.request.urlopen(base+route,timeout=15).read()).hexdigest()==wanted
html=urllib.request.urlopen(base+'/').read()
assert b'class="overlay-heading' in html
assert b'id="start"' not in html and b'id="mode-sequence"' not in html
assert json.load(urllib.request.urlopen(base+'/api/catalog'))['indexed']>=1923
for mode in ('any','color','exact'):
    body={'mode':'sequence','sequence':'4R32L1','step':.25,'bpm':180,'knob':mode,'limit':1}
    request=urllib.request.Request(base+'/api/search',json.dumps(body).encode(),{'Content-Type':'application/json'})
    result=json.load(urllib.request.urlopen(request,timeout=30))
    assert result['options']['knob']==mode
print('All served UI files and catalog verified',flush=True)
PY
switched=0
trap - ERR
printf 'Chart viewport deployment successful. Backup: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
