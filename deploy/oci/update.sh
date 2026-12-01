#!/usr/bin/env bash
# Update an existing installation without reinstalling OS packages.
set -euo pipefail

archive="${1:-/tmp/sdvx-helper-oci.tar.gz}"
active=/opt/sdvx-helper
[[ $EUID -eq 0 && -f "$archive" && -d "$active" ]]
python_bin=$(command -v python3.11 || command -v python3)
stage=$(mktemp -d /opt/sdvx-helper-stage.XXXXXX)
backup_root=/opt/sdvx-helper-backups
backup="$backup_root/$(date -u +%Y%m%dT%H%M%SZ)"
[[ ! -e "$backup" ]]

tar -xzf "$archive" -C "$stage" --strip-components=1
"$python_bin" "$stage/deploy/oci/prepare_databases.py" "$stage"
(
    cd "$stage"
    PYTHONDONTWRITEBYTECODE=1 "$python_bin" -c 'import search_index.web'
)
chown -R root:sdvx-helper "$stage"
find "$stage" -type d -exec chmod 0750 {} +
find "$stage" -type f -exec chmod 0640 {} +
if command -v restorecon >/dev/null 2>&1; then
    restorecon -RF "$stage"
fi
mkdir -p "$backup_root"

switched=0
rollback() {
    if (( switched )); then
        systemctl stop sdvx-helper || true
        if [[ -d "$active" ]]; then
            mv "$active" "$stage.failed"
        fi
        mv "$backup" "$active"
        systemctl start sdvx-helper
        echo "Update failed; previous version restored: $backup" >&2
    fi
}
trap rollback ERR
systemctl stop sdvx-helper
mv "$active" "$backup"
switched=1
mv "$stage" "$active"
systemctl start sdvx-helper

healthy=0
for attempt in {1..10}; do
    if curl --max-time 20 -fsS -o /dev/null http://127.0.0.1:18766/api/catalog; then
        healthy=1
        break
    fi
    sleep 1
done
[[ $healthy -eq 1 ]]
switched=0
trap - ERR
printf 'Updated successfully. Previous version: %s\n' "$backup"
systemctl is-active sdvx-helper nginx
