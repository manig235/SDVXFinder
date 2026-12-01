"""Apply reviewed before/after UI snapshots to the current public-server revision."""
import argparse
import difflib
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://sdvxhelper.duckdns.org"


def merge_reviewed(qa, name, live, context=1):
    before_path, after_path = qa / (name + ".before"), qa / (name + ".after")
    if not before_path.exists() and not after_path.exists():
        return live
    before = before_path.read_text(encoding="utf-8").splitlines(True)
    after = after_path.read_text(encoding="utf-8").splitlines(True)
    for group in difflib.SequenceMatcher(None, before, after, autojunk=False).get_grouped_opcodes(context):
        old = "".join(before[group[0][1]:group[-1][2]])
        new = "".join(after[group[0][3]:group[-1][4]])
        if not old or live.count(old) != 1:
            raise RuntimeError("Current server differs near a reviewed edit: " + name)
        live = live.replace(old, new, 1)
    return live


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True)
    parser.add_argument("--qa", type=Path, required=True)
    parser.add_argument("--context", type=int, default=1,
                        help="Unchanged lines around edits; increase for repeated code blocks")
    args = parser.parse_args()
    out = ROOT / "deploy/oci/dist"
    files, expected, content, diff = {}, {}, {}, []
    for name in ("app.js", "explorer.js", "style.css", "index.html"):
        path = "search_index/web_assets/" + name
        route = "/" if name == "index.html" else "/" + name
        request = urllib.request.Request(BASE + route, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=30) as response:
            original = response.read()
        live = original.decode("utf-8").replace("\r\n", "\n")
        merged = merge_reviewed(args.qa, name, live, args.context)
        updated = original if merged == live else merged.encode("utf-8")
        expected[path] = hashlib.sha256(original).hexdigest()
        files[path] = hashlib.sha256(updated).hexdigest()
        content[path] = updated
        diff.extend(difflib.unified_diff(live.splitlines(True), merged.splitlines(True),
                                        fromfile="live/" + name, tofile="release/" + name))
    manifest = {"release": args.release, "files": files, "expected_remote": expected}
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    with tarfile.open(out / (args.release + ".tar.gz"), "w:gz") as archive:
        for name, data in {**content, "patch-manifest.json": manifest_bytes}.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o640
            archive.addfile(info, io.BytesIO(data))
    (out / (args.release + "-manifest.json")).write_bytes(manifest_bytes)
    (out / (args.release + ".diff")).write_text("".join(diff), encoding="utf-8")
    (args.qa / "release-app.js").write_bytes(content["search_index/web_assets/app.js"])
    print(json.dumps({"release": args.release, "files": files}, indent=2))


if __name__ == "__main__":
    main()
