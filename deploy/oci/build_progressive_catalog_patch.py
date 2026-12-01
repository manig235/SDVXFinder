"""Package only the progressive catalog changes against a captured server baseline."""
import difflib
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy/oci"))
from build_static_ui_patch import merge_reviewed

QA = ROOT / "search_index/qa/catalog-progressive-2026-10-25"
RELEASE = "catalog-progressive-20261025"
EDITED = {"search_index/web.py": "web.py", "search_index/web_assets/app.js": "app.js",
          "search_index/web_assets/style.css": "style.css"}
NEW = ("search_index/catalog.py", "search_index/catalog-cache.json", "tools/build_catalog_cache.py")


def main():
    output = ROOT / "deploy/oci/dist"
    content, expected, changes = {}, {}, []
    for relative, name in EDITED.items():
        original = (QA / "server-before" / relative).read_bytes()
        live = original.decode("utf-8").replace("\r\n", "\n")
        merged = merge_reviewed(QA, name, live, context=3)
        content[relative] = merged.encode("utf-8")
        expected[relative] = hashlib.sha256(original).hexdigest()
        changes.extend(difflib.unified_diff(live.splitlines(True), merged.splitlines(True),
                                          fromfile="live/"+relative, tofile="release/"+relative))
    for relative in NEW:
        content[relative] = (ROOT / relative).read_bytes()
        expected[relative] = None
    files = {n: hashlib.sha256(b).hexdigest() for n, b in content.items()}
    manifest = {"release": RELEASE, "files": files, "expected_remote": expected}
    with tarfile.open(output / (RELEASE+".tar.gz"), "w:gz") as tar:
        payload = {**content, "patch-manifest.json": json.dumps(manifest, indent=2).encode()}
        for name, raw in payload.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(raw), 0o640
            tar.addfile(info, io.BytesIO(raw))
    (output / (RELEASE+".diff")).write_text("".join(changes), encoding="utf-8")
    (output / (RELEASE+"-manifest.json")).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    for name, raw in content.items():
        target = QA / "release" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    print(json.dumps({"release": RELEASE, "files": files}, indent=2))


if __name__ == "__main__":
    main()
