"""Package the self-hosted jacket update without touching the search databases."""
import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "deploy/oci/dist/jackets-20261025.tar.gz"
BASELINES = {
    "search_index/web.py": "07200ffed1298fa55ffc8629f9251b593f0e50014264e4cc526cb9f7ccf90fa2",
    "search_index/web_assets/song-meta.json": "779bb25551a709664a9a0a6d9e79160259b93c1116cbcf36a0c61cf2212b1464",
}


def main():
    manifest_path = ROOT / "deploy/oci/jacket-manifest.json"
    images = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert not images["failures"]
    metadata = json.loads((ROOT / "search_index/web_assets/song-meta.json").read_text(encoding="utf-8"))
    urls = {x["jacket_url"] for x in metadata["charts"].values() if x["jacket_url"]}
    assert urls == {"/jackets/" + r["file"] for r in images["files"]}
    files = list(BASELINES) + ["deploy/oci/jacket-manifest.json"]
    for record in images["files"]:
        name = "search_index/web_assets/jackets/" + record["file"]
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == record["sha256"]
        files.append(name)
    patch = {"expected_remote": BASELINES,
             "files": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files}}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    patch_path = OUTPUT.parent / "jacket-patch-manifest.json"
    patch_path.write_text(json.dumps(patch, indent=2) + "\n", encoding="utf-8")
    with tarfile.open(OUTPUT, "w:gz", compresslevel=1) as archive:
        archive.add(patch_path, arcname="patch-manifest.json")
        for name in files:
            archive.add(ROOT / name, arcname=name)
    print("Created %s (%d bytes, %d jackets)" % (OUTPUT, OUTPUT.stat().st_size, len(urls)))


if __name__ == "__main__":
    main()
