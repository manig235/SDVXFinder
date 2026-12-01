#!/usr/bin/env bash
set -euo pipefail
archive="${1:?patch archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-fx-compound.XXXXXX)
backup="/opt/sdvx-helper-backups/fx-compound-$(date -u +%Y%m%dT%H%M%SZ)"
[[ -d "$active" && ! -e "$backup" ]]
tar -xzf "$archive" -C "$stage"
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$stage" "$active" <<'PY'
import hashlib,json,sqlite3,sys
from pathlib import Path
stage,active=map(Path,sys.argv[1:])
m=json.loads((stage/'patch-manifest.json').read_text())
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
for name,wanted in m['files'].items():
    assert sha(stage/name)==wanted, 'Upload hash mismatch: '+name
    if name.endswith('.py'):compile((stage/name).read_text(encoding='utf-8'),name,'exec')
for name,wanted in m['expected_remote'].items():
    assert sha(active/name)==wanted, 'Remote changed since preflight: '+name
with sqlite3.connect((stage/'pattern_taxonomy/catalog.sqlite').as_uri()+'?mode=ro',uri=True) as db:
    assert db.execute('pragma quick_check').fetchone()[0]=='ok'
    assert db.execute('pragma journal_mode').fetchone()[0]=='delete'
    assert db.execute("select count(*) from patterns where category='fx_compound_chord'").fetchone()[0]==3044
print('Patch hashes, imports, existing revision and classification DB verified')
PY
files=(search_index/similar.py search_index/web_assets/explorer.js pattern_taxonomy/build.py pattern_taxonomy/taxonomy.json pattern_taxonomy/catalog.sqlite)
for name in "${files[@]}"; do
    mkdir -p "$backup/$(dirname "$name")"
    cp -p "$active/$name" "$backup/$name"
done
switched=0
rollback() {
    if (( switched )); then
        systemctl stop sdvx-helper || true
        for name in "${files[@]}"; do cp -p "$backup/$name" "$active/$name"; done
        for suffix in -wal -shm; do
            if [[ -e "$backup/pattern_taxonomy/catalog.sqlite$suffix" ]]; then
                cp -p "$backup/pattern_taxonomy/catalog.sqlite$suffix" "$active/pattern_taxonomy/catalog.sqlite$suffix"
            fi
        done
        systemctl start sdvx-helper
        echo "Patch failed; prior files restored from $backup" >&2
    fi
}
trap rollback ERR
systemctl stop sdvx-helper
switched=1
for suffix in -wal -shm; do
    if [[ -e "$active/pattern_taxonomy/catalog.sqlite$suffix" ]]; then
        mv "$active/pattern_taxonomy/catalog.sqlite$suffix" "$backup/pattern_taxonomy/catalog.sqlite$suffix"
    fi
done
for name in "${files[@]}"; do install -o root -g sdvx-helper -m 0640 "$stage/$name" "$active/$name"; done
if command -v restorecon >/dev/null 2>&1; then
    for name in "${files[@]}"; do restorecon "$active/$name"; done
fi
systemctl start sdvx-helper
"$python_bin" - <<'PY'
import json,time,urllib.request
base='http://127.0.0.1:18766'
# The current server disables SO_REUSEADDR: Linux TIME_WAIT can keep its
# loopback listener unavailable for about a minute after an active request.
# systemd retries startup every three seconds, so allow that restart window.
for attempt in range(90):
    try:
        r=json.load(urllib.request.urlopen(base+'/api/patterns?category=fx_compound_chord&limit=1',timeout=15))
        assert r['total']==3044 and len(r['categories'])==11
        body={'chart_key':'1583-mxm','start':'101:3','end':'102:1','limit':1}
        req=urllib.request.Request(base+'/api/similar',json.dumps(body).encode(),{'Content-Type':'application/json'})
        r=json.load(urllib.request.urlopen(req,timeout=20))
        assert r['selected_descriptor']['category']=='fx_compound_chord' and r['total']>0
        print('Live classification and 9TH5IN structural search passed:',r['total'],'candidates')
        break
    except Exception:
        if attempt==89:raise
        time.sleep(1)
PY
systemctl is-active sdvx-helper nginx
switched=0
trap - ERR
printf 'Patch applied. Backup: %s\n' "$backup"
