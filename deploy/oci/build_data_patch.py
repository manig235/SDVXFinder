"""Freeze the verified all-level search DB and its display assets; no app code."""
import collections
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "search_index/qa/all-levels-db-2026-10-25"
sys.path.insert(0, str(ROOT))
from search_index.features import feature_status
from tools.database_paths import database_path, sqlite_uri


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    preflight = json.loads((QA / "server-preflight.json").read_text(encoding="utf-8-sig"))
    stage = QA / "data-release"
    stage.mkdir(exist_ok=True)
    target = stage / "search_index/index.sqlite"
    target.parent.mkdir(parents=True, exist_ok=True)
    print("Creating consistent SQLite backup...", flush=True)
    source = sqlite3.connect(sqlite_uri(database_path(ROOT / "search_index/index.sqlite")), uri=True)
    try:
        with sqlite3.connect(target) as snapshot:
            if not snapshot.execute("SELECT 1 FROM sqlite_master WHERE name='charts'").fetchone():
                source.backup(snapshot, pages=4096)
            assert snapshot.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
            assert snapshot.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            rows = snapshot.execute("SELECT chart_key,sha256,metadata FROM charts").fetchall()
            keys = {r[0] for r in rows}
            generation = int(snapshot.execute("SELECT value FROM meta WHERE key='generation'").fetchone()[0])
            assert feature_status(snapshot)["complete"]
        assert int(source.execute("SELECT value FROM meta WHERE key='generation'").fetchone()[0]) == generation
    finally:
        source.close()
    print("Snapshot integrity verified: %d charts, generation %d" % (len(rows), generation), flush=True)

    corpus = json.loads((ROOT / "corpus/manifest.json").read_text(encoding="utf-8-sig"))
    expected = {c["chart_key"] for c in corpus["charts"]}
    assert not expected - keys
    assert keys - expected == {"sample:bloomin-mxm"}
    levels = collections.Counter()
    for key, digest, raw in rows:
        metadata = json.loads(raw)
        assert metadata["source_chart_sha256"] == digest
        entry = metadata.get("manifest_entry", {})
        if entry.get("level") is not None:
            levels[int(float(entry["level"]))] += 1
    assert set(levels) == set(range(1, 21)) and levels[1] == 25
    files = {"search_index/index.sqlite": sha(target)}
    for name in ("search_index/web_assets/song-meta.json", "deploy/oci/jacket-manifest.json", "corpus/build-summary-all.json"):
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / name).read_bytes())
        files[name] = sha(dest)
    metadata = json.loads((stage / "search_index/web_assets/song-meta.json").read_text(encoding="utf-8"))
    assert set(metadata["charts"]) == keys and metadata["jacket_delivery"] == "self_hosted"
    jackets = json.loads((stage / "deploy/oci/jacket-manifest.json").read_text(encoding="utf-8"))
    records = {r["file"]: r for r in jackets["files"]}
    urls = {c["jacket_url"] for c in metadata["charts"].values() if c["jacket_url"]}
    assert all(re.fullmatch(r"/jackets/[0-9a-f]{64}\.webp", u) for u in urls)
    assert {u.split("/")[-1] for u in urls} <= set(records)
    new_images = 0
    for name, record in records.items():
        image = ROOT / "search_index/web_assets/jackets" / name
        assert sha(image) == record["sha256"], "Local jacket checksum: " + name
        if name in preflight["jackets"]:
            assert preflight["jackets"][name] == record["sha256"]
        else:
            relative = "search_index/web_assets/jackets/" + name
            dest = stage / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(image, dest)
            files[relative] = sha(dest)
            new_images += 1
    summary = json.loads((stage / "corpus/build-summary-all.json").read_text(encoding="utf-8"))
    assert summary["status"] == "complete" and summary["total_charts"] == len(expected)
    manifest = {"release": "all-levels-db-20261025", "files": files,
        "expected_remote": {n: r["sha256"] if r else None for n, r in preflight["files"].items()},
        "expected_runtime": preflight["runtime"],
        "expected_old_generation": preflight["db"]["generation"],
        "charts": len(rows), "corpus_charts": len(expected), "generation": generation,
        "songs": len(metadata["songs"]), "levels": dict(sorted(levels.items())),
        "new_jackets": new_images, "total_jackets": len(records)}
    manifest_path = stage / "patch-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Packaging DB and %d new jackets..." % new_images, flush=True)
    archive = QA / "all-levels-db.tar.gz"
    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        for name in files:
            tar.add(stage / name, arcname=name, recursive=False)
        tar.add(manifest_path, arcname="patch-manifest.json", recursive=False)
    result = {k: v for k, v in manifest.items() if k not in ("files", "expected_remote", "expected_runtime")}
    result.update(archive_bytes=archive.stat().st_size, archive_sha256=sha(archive), integrity="ok")
    (QA / "build-report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
