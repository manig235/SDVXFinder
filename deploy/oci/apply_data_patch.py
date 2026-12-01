"""Apply a verified read-only SQLite snapshot without restarting the web app."""
import fcntl
import grp
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

ACTIVE = Path("/opt/sdvx-helper")
BASE = {"search_index/index.sqlite", "search_index/web_assets/song-meta.json",
        "deploy/oci/jacket-manifest.json", "corpus/build-summary-all.json"}
RUNTIME = {"search_index/" + n for n in ("__init__.py", "index.py", "model.py", "features.py",
                                       "search.py", "chart_preview.py", "web.py")}
IMAGE = r"search_index/web_assets/jackets/[0-9a-f]{64}\.webp"


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def readonly(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def fetch(route, body=None):
    request = urllib.request.Request("http://127.0.0.1:18766" + route,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def apply(archive):
    assert os.geteuid() == 0 and archive.is_file() and ACTIVE.is_dir()
    stage = Path(tempfile.mkdtemp(prefix="sdvx-data-", dir="/opt"))
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        assert len(names) == len(set(names))
        assert all(m.isfile() and (m.name in BASE | {"patch-manifest.json"} or re.fullmatch(IMAGE, m.name)) for m in members)
        assert shutil.disk_usage(stage).free > sum(m.size for m in members) + 512 * 1024**2
        tar.extractall(stage, members=members)
    manifest = json.loads((stage / "patch-manifest.json").read_text())
    assert set(names) == set(manifest["files"]) | {"patch-manifest.json"}
    assert set(manifest["expected_remote"]) == BASE and set(manifest["expected_runtime"]) == RUNTIME
    for name, wanted in manifest["files"].items():
        assert sha(stage / name) == wanted, "Upload mismatch: " + name
    for name, wanted in {**manifest["expected_remote"], **manifest["expected_runtime"]}.items():
        path = ACTIVE / name
        assert (sha(path) if path.is_file() else None) == wanted, "Server changed since preflight: " + name
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ACTIVE))
    from search_index import INDEX_VERSION, TOKENIZER_VERSION
    from search_index.features import feature_status
    current = ACTIVE / "search_index/index.sqlite"
    for suffix in ("-wal", "-shm", "-journal"):
        assert not current.with_name(current.name + suffix).exists(), "Active journal sidecar prevents live swap"
    with readonly(current) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert int(db.execute("SELECT value FROM meta WHERE key='generation'").fetchone()[0]) == manifest["expected_old_generation"]
    incoming = stage / "search_index/index.sqlite"
    with readonly(incoming) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert int(db.execute("SELECT value FROM meta WHERE key='generation'").fetchone()[0]) == manifest["generation"]
        keys = {r[0] for r in db.execute("SELECT chart_key FROM charts")}
        assert len(keys) == manifest["charts"]
        assert not db.execute("SELECT 1 FROM charts WHERE tokenizer_version!=? OR index_version!=? LIMIT 1",
                              (TOKENIZER_VERSION, INDEX_VERSION)).fetchone()
        assert feature_status(db)["complete"]
    assert manifest["generation"] > manifest["expected_old_generation"]
    metadata = json.loads((stage / "search_index/web_assets/song-meta.json").read_text())
    assert set(metadata["charts"]) == keys and len(metadata["songs"]) == manifest["songs"]
    assert metadata["jacket_delivery"] == "self_hosted"
    jacket_manifest = json.loads((stage / "deploy/oci/jacket-manifest.json").read_text())
    records = {r["file"]: r for r in jacket_manifest["files"]}
    assert len(records) == manifest["total_jackets"]
    urls = {c["jacket_url"] for c in metadata["charts"].values() if c["jacket_url"]}
    assert all(re.fullmatch(r"/jackets/[0-9a-f]{64}\.webp", u) for u in urls)
    assert {u.split("/")[-1] for u in urls} <= set(records)
    # New content-addressed images can be installed before the DB changes.
    gid = grp.getgrnam("sdvx-helper").gr_gid
    for name, record in records.items():
        assert re.fullmatch(r"[0-9a-f]{64}\.webp", name)
        relative = "search_index/web_assets/jackets/" + name
        dest = ACTIVE / relative
        if dest.exists():
            assert sha(dest) == record["sha256"], "Existing image differs: " + name
        else:
            source = stage / relative
            assert source.is_file() and sha(source) == record["sha256"]
            os.chown(source, 0, gid)
            source.chmod(0o640)
            os.replace(source, dest)
    print("Archive, SQLite snapshot, metadata and all jacket hashes verified", flush=True)
    backup = Path("/opt/sdvx-helper-backups") / ("data-all-levels-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    backup.mkdir(parents=True, exist_ok=False)
    ui_hashes = {n: sha(ACTIVE / "search_index/web_assets" / n) for n in ("app.js", "index.html", "explorer.js", "style.css")}
    for name in BASE:
        source, dest = ACTIVE / name, backup / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.exists():
            if name.endswith(".sqlite"):
                os.link(source, dest)
            else:
                shutil.copy2(source, dest)
    shutil.copy2(stage / "patch-manifest.json", backup / "patch-manifest.json")

    def replace(source, dest):
        os.chown(source, 0, gid)
        source.chmod(0o640)
        with source.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(source, dest)

    search_smoke = "not_run"
    try:
        # Metadata is a superset of the old catalog. Replace the DELETE-mode
        # database last, atomically; in-flight readers retain their old inode.
        for name in sorted(BASE - {"search_index/index.sqlite"}):
            replace(stage / name, ACTIVE / name)
        replace(incoming, current)
        catalog = fetch("/api/catalog")
        assert catalog["indexed"] == manifest["charts"] and catalog["generation"] == manifest["generation"]
        assert {c["key"] for c in catalog["charts"]} == keys
        level_one = [c for c in catalog["charts"] if c["level"] == 1]
        assert len(level_one) == manifest["levels"]["1"]
        detail = fetch("/api/chart?" + urllib.parse.urlencode({"key": level_one[0]["key"]}))
        first = detail["measures"][0]
        end = min(first["beats_per_measure"], detail["end"] - first["quarter_beat_start"])
        preview = fetch("/api/preview?" + urllib.parse.urlencode({"key": detail["key"],
            "start": str(first["measure"]) + ":0", "end": str(first["measure"]) + ":" + str(end)}))
        assert preview["columns"]
        live_metadata = fetch("/song-meta.json")
        assert set(live_metadata["charts"]) == keys
        try:
            result = fetch("/api/search", {"mode": "sequence", "bpm": 163, "step": 2, "limit": 50,
                "sequence": "0:C 2:C 4:C 6:C 7:C 12:C 14:C 16:C 18:B 19:B 20:C 22:B 24:C",
                "speed_min": .999, "speed_max": 1.001})
            assert any(r["candidate"]["chart_key"] == "0004-nov" for r in result["results"])
            assert result["metrics"]["generation"] == manifest["generation"]
            search_smoke = "level_1_found"
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            search_smoke = "busy_existing_request"
        assert all(sha(ACTIVE / "search_index/web_assets" / n) == h for n, h in ui_hashes.items())
    except BaseException:
        for name in BASE:
            saved = backup / name
            if saved.exists():
                if name.endswith(".sqlite"):
                    failed = backup / "failed-index.sqlite"
                    os.link(current, failed)
                    restore = saved.with_name(saved.name + ".restore")
                    os.link(saved, restore)
                    os.replace(restore, current)
                else:
                    temp = saved.with_suffix(saved.suffix + ".restore")
                    shutil.copy2(saved, temp)
                    replace(temp, ACTIVE / name)
        print("Validation failed; previous data restored: " + str(backup), file=sys.stderr, flush=True)
        raise
    print(json.dumps({"charts": len(keys), "songs": manifest["songs"], "level_1_charts": len(level_one),
                      "generation": manifest["generation"], "jackets": len(records), "backup": str(backup),
                      "search_smoke": search_smoke, "ui_preserved": True, "service_restart": False}), flush=True)


if __name__ == "__main__":
    with open("/var/lock/sdvx-helper-update.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apply(Path(sys.argv[1]).resolve())
