#!/usr/bin/env bash
set -euo pipefail

public_host="${1:?Usage: install.sh <public-ip-or-domain>}"
if [[ ! "$public_host" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "Invalid public host: $public_host" >&2
    exit 2
fi

archive="/tmp/sdvx-helper-oci.tar.gz"
if [[ ! -f "$archive" ]]; then
    echo "Missing $archive" >&2
    exit 2
fi

# Small OCI Micro images can expose less than 1 GiB of usable RAM. Package
# metadata processing needs additional headroom before starting DNF.
memory_kib=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
swap_kib=$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo)
if (( memory_kib < 1048576 && swap_kib < 2097152 )); then
    swap_path=/swapfile-sdvx-helper
    if [[ ! -e "$swap_path" ]]; then
        install -m 0600 /dev/null "$swap_path"
        fallocate -l 2G "$swap_path"
        mkswap "$swap_path"
    elif [[ "$(blkid -s TYPE -o value "$swap_path")" != swap ]]; then
        echo "Refusing to overwrite existing non-swap file: $swap_path" >&2
        exit 2
    fi
    if ! swapon --show=NAME --noheadings | grep -Fxq "$swap_path"; then
        swapon "$swap_path"
    fi
    if ! grep -Fq "$swap_path " /etc/fstab; then
        printf '%s none swap defaults 0 0\n' "$swap_path" >> /etc/fstab
    fi
fi

if command -v dnf >/dev/null 2>&1; then
    dnf --disablerepo='*' --enablerepo=ol9_baseos_latest,ol9_appstream \
        --setopt=install_weak_deps=False install -y python3.11 nginx
    python_bin=/usr/bin/python3.11
elif command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y python3 nginx
    python_bin=/usr/bin/python3
else
    echo "Supported systems: Oracle Linux 9 or Ubuntu 24.04" >&2
    exit 2
fi

if ! id -u sdvx-helper >/dev/null 2>&1; then
    useradd --system --home-dir /opt/sdvx-helper --shell /usr/sbin/nologin sdvx-helper
fi

install -d -o root -g sdvx-helper -m 0750 /opt/sdvx-helper
tar -xzf "$archive" -C /opt/sdvx-helper --strip-components=1
"$python_bin" /opt/sdvx-helper/deploy/oci/prepare_databases.py /opt/sdvx-helper
chown -R root:sdvx-helper /opt/sdvx-helper
find /opt/sdvx-helper -type d -exec chmod 0750 {} +
find /opt/sdvx-helper -type f -exec chmod 0640 {} +

if [[ -d /etc/nginx/sites-available ]]; then
    nginx_site=/etc/nginx/sites-available/sdvx-helper
    ln -sfn "$nginx_site" /etc/nginx/sites-enabled/sdvx-helper
    rm -f /etc/nginx/sites-enabled/default
else
    nginx_site=/etc/nginx/conf.d/sdvx-helper.conf
fi
sed "s/__PUBLIC_HOST__/$public_host/g" /opt/sdvx-helper/deploy/oci/nginx-site.conf > "$nginx_site"
chmod 0644 "$nginx_site"

sed "s|/usr/bin/python3 |$python_bin |" /opt/sdvx-helper/deploy/oci/sdvx-helper.service > /etc/systemd/system/sdvx-helper.service
chmod 0644 /etc/systemd/system/sdvx-helper.service
printf 'SDVX_ALLOWED_HOST=%s\n' "$public_host" > /etc/sdvx-helper.env
chmod 0640 /etc/sdvx-helper.env

if command -v getenforce >/dev/null 2>&1 && [[ "$(getenforce)" != Disabled ]]; then
    setsebool -P httpd_can_network_connect on
    restorecon -RF /opt/sdvx-helper /etc/nginx /etc/systemd/system/sdvx-helper.service
fi
if systemctl is-active --quiet firewalld; then
    firewall-cmd --permanent --add-service=http
    firewall-cmd --permanent --add-service=https
    firewall-cmd --reload
fi

nginx -t
systemctl daemon-reload
systemctl enable --now nginx
systemctl reload nginx
systemctl enable --now sdvx-helper
systemctl restart sdvx-helper
systemctl --no-pager --full status sdvx-helper
