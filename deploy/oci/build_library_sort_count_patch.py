"""Package the right-aligned sort menu and distinct-song total for the live UI."""
import difflib
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "deploy/oci/dist"
QA = ROOT / "search_index/qa/library-sort-count-2026-10-25"
RELEASE = "ui-library-sort-count-20261025"
BASE = "https://sdvxhelper.duckdns.org"


def update(name, live):
    if name == "explorer.js":
        return live
    if name == "app.js":
        assert "$('song-count')" not in live
        lines = [line for line in live.splitlines(True) if line.startswith("  catalogPage=Math.max")]
        assert len(lines) == 1
        count = "songs.length" if "songsPerPage" in live else "new Set(filtered.map(songId)).size"
        addition = "  $('song-count').textContent=`총 ${fmt(" + count + ",0)}곡`;\n"
        return live.replace(lines[0], lines[0] + addition, 1)
    before = (QA / (name + ".before")).read_text(encoding="utf-8").splitlines(True)
    after = (QA / (name + ".after")).read_text(encoding="utf-8").splitlines(True)
    for group in difflib.SequenceMatcher(None, before, after, autojunk=False).get_grouped_opcodes(1):
        old = "".join(before[group[0][1]:group[-1][2]])
        new = "".join(after[group[0][3]:group[-1][4]])
        assert old and live.count(old) == 1, "Unexpected live revision: " + name
        live = live.replace(old, new, 1)
    return live


def main():
    files, expected, content, diff = {}, {}, {}, []
    for name in ("app.js", "explorer.js", "style.css", "index.html"):
        path = "search_index/web_assets/" + name
        route = "/" if name == "index.html" else "/" + name
        request = urllib.request.Request(BASE + route, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=30) as response:
            original = response.read()
        live = original.decode("utf-8").replace("\r\n", "\n")
        merged = update(name, live)
        updated = original if merged == live else merged.encode("utf-8")
        expected[path] = hashlib.sha256(original).hexdigest()
        files[path] = hashlib.sha256(updated).hexdigest()
        content[path] = updated
        diff.extend(difflib.unified_diff(live.splitlines(True), merged.splitlines(True),
                                        fromfile="live/" + name, tofile="release/" + name))
    manifest = {"release": RELEASE, "files": files, "expected_remote": expected}
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    with tarfile.open(OUT / (RELEASE + ".tar.gz"), "w:gz") as archive:
        for name, data in {**content, "patch-manifest.json": manifest_bytes}.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o640
            archive.addfile(info, io.BytesIO(data))
    (OUT / (RELEASE + "-manifest.json")).write_bytes(manifest_bytes)
    (OUT / (RELEASE + ".diff")).write_text("".join(diff), encoding="utf-8")
    (QA / "release-app.js").write_bytes(content["search_index/web_assets/app.js"])
    print(json.dumps({"release": RELEASE, "files": files}, indent=2))


if __name__ == "__main__":
    main()
