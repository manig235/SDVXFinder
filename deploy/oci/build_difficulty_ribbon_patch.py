"""Package the difficulty-ribbon update from a verified SSH preflight snapshot."""
import base64
import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE = "ui-difficulty-ribbons-20261025"
FILES = ["search_index/web_assets/" + name for name in
         ("app.js", "explorer.js", "style.css", "index.html")]


def main():
    dist = ROOT / "deploy/oci/dist"
    qa = ROOT / "search_index/qa/difficulty-ribbons-2026-10-25"
    preflight = json.loads((qa / "ssh-preflight.json").read_text(encoding="utf-8-sig"))["files"]
    assert set(preflight) == set(FILES), "Unexpected preflight file set"
    evidence = qa / "remote-disk-before"
    evidence.mkdir(parents=True, exist_ok=True)
    manifest = {"release": RELEASE, "files": {}, "expected_remote": {}}
    for name in FILES:
        remote = base64.b64decode(preflight[name]["base64"], validate=True)
        assert hashlib.sha256(remote).hexdigest() == preflight[name]["sha256"]
        (evidence / Path(name).name).write_bytes(remote)
        manifest["expected_remote"][name] = hashlib.sha256(remote).hexdigest()
        manifest["files"][name] = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
    manifest_path = dist / (RELEASE + "-manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    archive = dist / (RELEASE + ".tar.gz")
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(manifest_path, arcname="patch-manifest.json")
        for name in FILES:
            bundle.add(ROOT / name, arcname=name)
    print(json.dumps({"archive": str(archive), "manifest": str(manifest_path),
                      "files": manifest["files"]}, indent=2))


if __name__ == "__main__":
    main()
