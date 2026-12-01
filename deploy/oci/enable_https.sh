#!/usr/bin/env bash
# Add a DuckDNS/custom hostname and Let's Encrypt TLS to the existing OCI app.
# Install /opt/certbot first with: python3.11 -m venv /opt/certbot
# /opt/certbot/bin/pip install --only-binary=:all: certbot
set -euo pipefail

domain="${1:?Usage: enable_https.sh domain public-ip}"
public_ip="${2:?Usage: enable_https.sh domain public-ip}"
[[ $EUID -eq 0 && "$domain" =~ ^[a-z0-9][a-z0-9.-]+\.[a-z]+$ ]]
[[ "$public_ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ -x /opt/certbot/bin/certbot ]]
python_bin=$(command -v python3.11 || command -v python3)
site=/etc/nginx/conf.d/sdvx-helper.conf
backup="/var/backups/sdvx-helper-https/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup" /var/www/letsencrypt /etc/systemd/system/sdvx-helper.service.d
cp -a "$site" "$backup/nginx.conf"
if [[ -f /etc/systemd/system/sdvx-helper.service.d/domain.conf ]]; then
    cp -a /etc/systemd/system/sdvx-helper.service.d/domain.conf "$backup/domain.conf"
fi

# Keep the existing IP allowlist and add exactly the new hostname.
cat > /etc/systemd/system/sdvx-helper.service.d/domain.conf <<EOF
[Service]
ExecStart=
ExecStart=$python_bin -m search_index.web --allow-host=\${SDVX_ALLOWED_HOST} --allow-host=$domain
EOF

proxy_config() {
    cat <<'EOF'
    client_max_body_size 32k;
    location / {
        proxy_pass http://127.0.0.1:18766;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 60s;
    }
EOF
}

# HTTP-01 remains available after the redirect, for unattended renewals.
if [[ ! -s "/etc/letsencrypt/live/$domain/fullchain.pem" ]]; then
    {
        printf 'server {\n    listen 80;\n    listen [::]:80;\n    server_name %s %s;\n' "$domain" "$public_ip"
        printf '    location ^~ /.well-known/acme-challenge/ { root /var/www/letsencrypt; }\n'
        proxy_config
        printf '}\n'
    } > "$site"
fi
if command -v restorecon >/dev/null 2>&1; then
    restorecon -RF /var/www/letsencrypt "$site"
fi
nginx -t
systemctl daemon-reload
systemctl restart sdvx-helper
systemctl reload nginx

# Do not request a certificate while DNS still points to another machine.
"$python_bin" - "$domain" "$public_ip" <<'PY'
import socket, sys
domain, expected = sys.argv[1:]
addresses = {row[4][0] for row in socket.getaddrinfo(domain, 80, socket.AF_INET)}
print('DNS:', domain, sorted(addresses), flush=True)
if addresses != {expected}:
    raise SystemExit('DNS has not propagated to the expected server. Rerun after propagation.')
PY

/opt/certbot/bin/certbot certonly --webroot -w /var/www/letsencrypt \
    --domain "$domain" --non-interactive --agree-tos \
    --register-unsafely-without-email --keep-until-expiring

{
    cat <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $domain $public_ip;
    location ^~ /.well-known/acme-challenge/ { root /var/www/letsencrypt; }
    location / { return 301 https://$domain\$request_uri; }
}
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name $domain;
    ssl_certificate /etc/letsencrypt/live/$domain/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$domain/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:SDVX_TLS:10m;
    ssl_session_timeout 1d;
    ssl_session_tickets off;
EOF
    proxy_config
    printf '}\n'
} > "$site"
nginx -t
systemctl reload nginx

mkdir -p /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
/usr/sbin/nginx -t
/usr/bin/systemctl reload nginx
EOF
chmod 0750 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
cat > /etc/systemd/system/sdvx-certbot-renew.service <<'EOF'
[Unit]
Description=Renew SDVX Helper HTTPS certificates
Wants=network-online.target
After=network-online.target
[Service]
Type=oneshot
Nice=10
ExecStart=/opt/certbot/bin/certbot renew --quiet
EOF
cat > /etc/systemd/system/sdvx-certbot-renew.timer <<'EOF'
[Unit]
Description=Check SDVX Helper HTTPS renewal twice daily
[Timer]
OnCalendar=*-*-* 00,12:00:00
RandomizedDelaySec=3600
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now sdvx-certbot-renew.timer
printf 'HTTPS enabled: https://%s/\nConfiguration backup: %s\n' "$domain" "$backup"
