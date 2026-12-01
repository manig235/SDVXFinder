# OCI deployment

The bundle builder resolves primary database sources through
`database-paths.local.json` or `SDVX_DATABASE_ROOT` when configured locally.
Machine-specific settings stay out of Git and deployment archives; the bundle
still contains self-contained databases at the original server-relative paths.
Use `build_bundle.py` and `update.sh` to deploy this revision, including the new
database path helper. The dated one-off patch scripts below target historical
server revisions and do not package all dependencies of the current source.

The library displays its first 48 cards from `/api/catalog?initial=48`, then fetches the remainder with the returned generation and cursor. The small prepared catalog cache avoids scanning the chart-source table on page loads. Run `python -m tools.build_catalog_cache` after rebuilding the search index or song metadata and deploy `search_index/catalog-cache.json` with those files; the full bundle prepares it automatically. Runtime caches validate the index generation and metadata/summary fingerprints. A missing or stale cache is rebuilt in memory once; it never serves stale index data. The initial candidate set includes a complete release-date boundary so the existing browser Korean title sort keeps the first 48 cards stable.

The public VCN rules allow TCP 80 and 443 from the internet. SSH TCP 22 remains restricted to the configured `/32` address. Nginx serves the app and terminates HTTPS at `https://sdvxhelper.duckdns.org/`. HTTP requests to the hostname or existing IP redirect to that HTTPS hostname.

`python deploy/oci/build_bundle.py` creates `deploy/oci/dist/sdvx-helper-oci.tar.gz`. The bundle includes a consistent SQLite backup of the existing 1,923-chart search index and the matching pattern catalog; it does not include source raster images or the rest of the corpus.

Song-card jackets are self-hosted under `search_index/web_assets/jackets/` and included in the normal bundle. Run `python -m tools.cache_song_jackets` locally to download missing jackets from the saved catalog snapshot (four workers, checksum reuse, WebP validation, original bytes preserved). Pillow is needed only on the collection machine. `deploy/oci/jacket-manifest.json` records each original URL, SHA-256, dimensions and size. Metadata changes to `/jackets/<hash>.webp` only after all downloads succeed. `python -m tools.build_song_picker_metadata` subsequently keeps local links and uses the existing fallback for uncached jackets; it never restores hotlinks. The app serves jackets with a one-day browser cache and restricts image sources to the same origin and data URLs.

The initial migration uses `python deploy/oci/build_jacket_patch.py` and `apply_jacket_patch.sh`. This targeted archive changes only the image-serving code, song metadata, provenance manifest and jacket files. The installer checks the preflighted server hashes, verifies every image, backs up replaced files, and restores prior code and metadata on failure. Its recorded baseline makes it a one-time patch; later normal bundles include the images automatically.

Read **Instance access > Username** in the actual OCI instance details first. Ubuntu images use `ubuntu`; Oracle Linux images use `opc`. The currently deployed instance at `168.138.45.225` is Oracle Linux 9 with username `opc`. Upload the archive and installer using the SSH key created for that VM:

```powershell
scp -o IdentitiesOnly=yes -i <private-key-path> deploy/oci/dist/sdvx-helper-oci.tar.gz opc@<public-ip>:/tmp/sdvx-helper-oci.tar.gz
scp -o IdentitiesOnly=yes -i <private-key-path> deploy/oci/install.sh opc@<public-ip>:/tmp/install.sh
ssh -o IdentitiesOnly=yes -i <private-key-path> opc@<public-ip> "sudo bash /tmp/install.sh <public-ip>"
```

The installer supports Oracle Linux 9 (Python 3.11 from AppStream) and Ubuntu 24.04. It adds Python and Nginx, installs the app under `/opt/sdvx-helper`, and enables the systemd service. On Oracle Linux it enables HTTP/HTTPS in firewalld and permits the Nginx reverse proxy through SELinux without disabling SELinux. The application remains bound to loopback on port 18766; Nginx forwards requests and preserves the public Host and scheme for the app's request checks.

For subsequent updates, rebuild and upload the bundle plus `deploy/oci/update.sh`, then run `sudo bash /tmp/update.sh /tmp/sdvx-helper-oci.tar.gz`. The updater stages the new code and database snapshots, checks imports, keeps the previous installation under `/opt/sdvx-helper-backups/`, and restarts only the app. If the catalog health check fails, it restores the previous installation. No OS package installation or VM reboot is needed.

The 2026-10-25 FX compound chord update has a targeted patch: `python deploy/oci/build_fx_compound_patch.py` packages only the classification detector, taxonomy catalog, similarity matcher and category UI. Upload `dist/fx-compound-20261025.tar.gz` and `apply_fx_compound_patch.sh`, then run `sudo bash /tmp/apply_fx_compound_patch.sh /tmp/fx-compound-20261025.tar.gz`. This preserves unrelated preview, page and HTTPS changes. It checks the recorded previous revision and upload hashes, backs up affected files, verifies the live category and the short 9TH5IN selection, and restores the prior files on failure. The current app disables address reuse, so this patch permits up to 90 startup attempts to cover Linux's temporary port reuse delay after a restart. The embedded expected revision makes this a one-time patch, not a general updater.

## Domain and HTTPS

DuckDNS must point `sdvxhelper.duckdns.org` to `168.138.45.225`. The server does not hold a DuckDNS token; update the DNS record manually if the OCI public IP ever changes.

`enable_https.sh <domain> <public-ip>` configures the existing installation after Certbot is installed into its own virtual environment:

```bash
sudo python3.11 -m venv /opt/certbot
sudo /opt/certbot/bin/pip install --only-binary=:all: certbot
sudo bash /tmp/enable_https.sh sdvxhelper.duckdns.org 168.138.45.225
```

The script preserves the current app Host allowlist and adds the hostname using `/etc/systemd/system/sdvx-helper.service.d/domain.conf`. It uses Let's Encrypt HTTP-01 validation through `/var/www/letsencrypt`, installs the certificate in `/etc/letsencrypt/live/<domain>/`, and redirects HTTP to HTTPS. TLS private keys stay on the server and are not included in application bundles. Certificates are registered without a contact email.

`sdvx-certbot-renew.timer` checks for renewal twice daily with up to one hour of randomized delay; the deploy hook reloads Nginx only after renewal succeeds. Inspect its state with `sudo systemctl list-timers sdvx-certbot-renew.timer` and logs with `sudo journalctl -u sdvx-certbot-renew.service`. Update the isolated Certbot packages periodically with `sudo /opt/certbot/bin/pip install --upgrade --only-binary=:all: certbot`.

Normal app updates leave Nginx, certificates and the service drop-in in place. Use `update.sh` for updates; rerunning `install.sh` replaces the Nginx configuration with the initial HTTP template.

On VMs with less than 1 GiB usable RAM and less than 2 GiB swap, the installer allocates a 2 GiB swap file on the existing boot disk before installing packages. This avoids exhausting RAM while DNF processes repository metadata; it does not change the OCI shape or attach storage.

Personal profiles are temporarily disabled by `personalProfilesEnabled = false` in `search_index/web_assets/app.js`. Profile controls, personal-record import/export and feedback dialogs are not initialized, and the training profile storage is not read or written. General phrase bookmarks and non-personal similarity search remain available.
