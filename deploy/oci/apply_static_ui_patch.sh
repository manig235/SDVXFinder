#!/usr/bin/env bash
# Replace the four served UI files without restarting the search service.
set -euo pipefail
archive="${1:?UI archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-static-ui.XXXXXX)
backup="/opt/sdvx-helper-backups/static-ui-$(date -u +%Y%m%dT%H%M%SZ)"
[[ -d "$active" && ! -e "$backup" ]]
tar -xzf "$archive" -C "$stage"
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$stage" "$active" <<'PY'
import hashlib,json,sys
from pathlib import Path
stage,active=map(Path,sys.argv[1:])
m=json.loads((stage/'patch-manifest.json').read_text())
expected={'search_index/web_assets/'+n for n in ('app.js','explorer.js','style.css','index.html')}
assert set(m['files'])==expected
for name,wanted in m['files'].items():
    assert hashlib.sha256((stage/name).read_bytes()).hexdigest()==wanted,'Upload mismatch: '+name
    assert hashlib.sha256((active/name).read_bytes()).hexdigest()==m['expected_remote'][name],'Remote changed since preflight: '+name
print('Static UI hashes and existing revision verified',flush=True)
PY
files=(search_index/web_assets/app.js search_index/web_assets/explorer.js search_index/web_assets/style.css search_index/web_assets/index.html)
mkdir -p "$backup/search_index/web_assets"
for name in "${files[@]}"; do cp -p "$active/$name" "$backup/$name"; done
cp "$stage/patch-manifest.json" "$backup/patch-manifest.json"
switched=0
rollback() {
    if (( switched )); then
        for name in "${files[@]}"; do cp -p "$backup/$name" "$active/$name"; done
        printf 'Static UI update failed; restored from %s\n' "$backup" >&2
    fi
}
trap rollback ERR
switched=1
for name in "${files[@]}"; do
    install -o root -g sdvx-helper -m 0640 "$stage/$name" "$active/$name"
    if command -v restorecon >/dev/null 2>&1; then restorecon "$active/$name"; fi
done
"$python_bin" - "$stage/patch-manifest.json" <<'PY'
import hashlib,json,sys,urllib.request
m=json.load(open(sys.argv[1]))
base='http://127.0.0.1:18766'
for name,wanted in m['files'].items():
    route='/' if name.endswith('/index.html') else '/'+name.rsplit('/',1)[1]
    assert hashlib.sha256(urllib.request.urlopen(base+route,timeout=15).read()).hexdigest()==wanted
html=urllib.request.urlopen(base+'/').read()
assert b'class="overlay-heading' in html
assert b'id="start"' not in html and b'id="mode-sequence"' not in html
assert json.load(urllib.request.urlopen(base+'/api/catalog'))['indexed']>=1923
print('All served UI files and catalog verified',flush=True)
PY
switched=0
trap - ERR
printf 'Static UI deployment successful. Backup: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
