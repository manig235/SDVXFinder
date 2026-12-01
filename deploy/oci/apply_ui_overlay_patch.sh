#!/usr/bin/env bash
set -euo pipefail
archive="${1:?UI archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-ui-overlay.XXXXXX)
backup="/opt/sdvx-helper-backups/ui-overlay-$(date -u +%Y%m%dT%H%M%SZ)"
[[ -d "$active" && ! -e "$backup" ]]
tar -xzf "$archive" -C "$stage"
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$stage" "$active" <<'PY'
import hashlib,json,sys
from pathlib import Path
stage,active=map(Path,sys.argv[1:])
m=json.loads((stage/'patch-manifest.json').read_text())
for name,wanted in m['files'].items():
    assert hashlib.sha256((stage/name).read_bytes()).hexdigest()==wanted, 'Upload mismatch: '+name
    old=active/name
    actual=hashlib.sha256(old.read_bytes()).hexdigest() if old.is_file() else None
    assert actual==m['expected_remote'][name], 'Remote changed since preflight: '+name
    if name.endswith('.py'): compile((stage/name).read_text(),name,'exec')
metadata=json.loads((stage/'search_index/web_assets/song-meta.json').read_text())
assert len(metadata['charts'])==1923 and len(metadata['songs'])==1629
print('UI hashes and current server revision verified',flush=True)
PY
files=(search_index/web.py search_index/web_assets/index.html search_index/web_assets/app.js search_index/web_assets/explorer.js search_index/web_assets/style.css search_index/web_assets/song-meta.json)
mkdir -p "$backup"
for name in "${files[@]}"; do
    if [[ -f "$active/$name" ]]; then
        mkdir -p "$backup/$(dirname "$name")"
        cp -p "$active/$name" "$backup/$name"
    fi
done
cp "$stage/patch-manifest.json" "$backup/patch-manifest.json"
switched=0
rollback() {
    if (( switched )); then
        systemctl stop sdvx-helper || true
        for name in "${files[@]}"; do
            if [[ -f "$backup/$name" ]]; then
                cp -p "$backup/$name" "$active/$name"
            else
                rm -f -- "$active/$name"
            fi
        done
        systemctl start sdvx-helper
        printf 'UI update failed; prior files restored from %s\n' "$backup" >&2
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
"$python_bin" - <<'PY'
import json,urllib.request
base='http://127.0.0.1:18766'
html=urllib.request.urlopen(base+'/').read()
assert b'<dialog id="editor-dialog"' in html and b'id="library-view"' in html
assert b'/training.js' not in html and b'id="pattern-form"' not in html
meta=json.load(urllib.request.urlopen(base+'/song-meta.json'))
assert len(meta['songs'])==1629
catalog=json.load(urllib.request.urlopen(base+'/api/catalog'))
assert catalog['indexed']>=1923
request=urllib.request.Request(base+'/api/search',json.dumps({'mode':'sequence','sequence':'4R32L1','step':.25,'bpm':180,'limit':1}).encode(),{'Content-Type':'application/json'})
result=json.load(urllib.request.urlopen(request,timeout=30))
assert result['results']
print('Live library, overlay, metadata and exact search verified',flush=True)
PY
switched=0
trap - ERR
printf 'UI deployment successful. Backup: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
