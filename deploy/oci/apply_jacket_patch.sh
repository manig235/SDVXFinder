#!/usr/bin/env bash
# Apply the preflighted jacket update, preserving unrelated UI and databases.
set -euo pipefail
archive="${1:?Jacket archive required}"
[[ $EUID -eq 0 && -f "$archive" ]]
exec 9>/var/lock/sdvx-helper-update.lock
flock -w 60 9
active=/opt/sdvx-helper
stage=$(mktemp -d /opt/sdvx-jackets.XXXXXX)
backup="/opt/sdvx-helper-backups/jackets-$(date -u +%Y%m%dT%H%M%SZ)"
[[ -d "$active" && ! -e "$backup" ]]
python_bin=$(command -v python3.11 || command -v python3)
"$python_bin" - "$archive" "$stage" "$active" <<'PY'
import hashlib,json,re,sys,tarfile
from pathlib import Path
archive,stage,active=map(Path,sys.argv[1:])
allowed={'patch-manifest.json','deploy/oci/jacket-manifest.json','search_index/web.py','search_index/web_assets/song-meta.json'}
with tarfile.open(archive) as tar:
    members=tar.getmembers()
    names=[m.name for m in members]
    assert len(names)==len(set(names)), 'Duplicate archive member'
    for member in members:
        assert member.isfile() and (member.name in allowed or re.fullmatch(r'search_index/web_assets/jackets/[0-9a-f]{64}\.webp',member.name)), 'Unexpected archive member'
    tar.extractall(stage, members=members)
manifest=json.loads((stage/'patch-manifest.json').read_text())
assert set(names)==set(manifest['files'])|{'patch-manifest.json'}
for name,wanted in manifest['files'].items():
    assert hashlib.sha256((stage/name).read_bytes()).hexdigest()==wanted, 'Upload mismatch: '+name
    if '/jackets/' in name and (active/name).exists():
        assert hashlib.sha256((active/name).read_bytes()).hexdigest()==wanted, 'Existing jacket differs: '+name
for name,wanted in manifest['expected_remote'].items():
    assert hashlib.sha256((active/name).read_bytes()).hexdigest()==wanted, 'Remote changed since preflight: '+name
compile((stage/'search_index/web.py').read_text(),'web.py','exec')
meta=json.loads((stage/'search_index/web_assets/song-meta.json').read_text())
assert len(meta['charts'])==1923 and len(meta['songs'])==1629
assert meta['jacket_delivery']=='self_hosted'
assert all(not c['jacket_url'] or re.fullmatch(r'/jackets/[0-9a-f]{64}\.webp',c['jacket_url']) for c in meta['charts'].values())
print('Archive checksums, local image URLs and active server revision verified',flush=True)
PY
files=(search_index/web.py search_index/web_assets/song-meta.json deploy/oci/jacket-manifest.json)
mkdir -p "$backup"
for name in "${files[@]}"; do
    if [[ -f "$active/$name" ]]; then
        mkdir -p "$backup/$(dirname "$name")"
        cp -p "$active/$name" "$backup/$name"
    fi
done
cp "$stage/patch-manifest.json" "$backup/patch-manifest.json"
install -d -o root -g sdvx-helper -m 0750 "$active/search_index/web_assets/jackets"
for image in "$stage/search_index/web_assets/jackets/"*.webp; do
    install -o root -g sdvx-helper -m 0640 "$image" "$active/search_index/web_assets/jackets/"
done
if command -v restorecon >/dev/null 2>&1; then restorecon -RF "$active/search_index/web_assets/jackets"; fi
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
        printf 'Jacket update failed; prior files restored from %s\n' "$backup" >&2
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
"$python_bin" - "$active" <<'PY'
import hashlib,json,sys,urllib.request
from pathlib import Path
active=Path(sys.argv[1])
base='http://127.0.0.1:18766'
meta=json.load(urllib.request.urlopen(base+'/song-meta.json'))
images=json.loads((active/'deploy/oci/jacket-manifest.json').read_text())['files']
urls={c['jacket_url'] for c in meta['charts'].values() if c['jacket_url']}
assert urls=={'/jackets/'+r['file'] for r in images}
for record in images:
    path=active/'search_index/web_assets/jackets'/record['file']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==record['sha256']
for record in images[::max(1,len(images)//12)]:
    with urllib.request.urlopen(base+'/jackets/'+record['file']) as response:
        assert response.headers.get_content_type()=='image/webp'
        assert 'max-age=86400' in response.headers['Cache-Control']
        assert hashlib.sha256(response.read()).hexdigest()==record['sha256']
with urllib.request.urlopen(base+'/') as response:
    assert 'sdvxindex.com' not in response.headers['Content-Security-Policy']
assert json.load(urllib.request.urlopen(base+'/api/catalog'))['indexed']==1923
print('All %d jacket hashes verified; live images, caching, CSP and catalog verified'%len(images),flush=True)
PY
switched=0
trap - ERR
printf 'Jacket deployment successful. Backup: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
