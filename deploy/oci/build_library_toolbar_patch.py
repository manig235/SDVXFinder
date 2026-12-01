"""Package only the reviewed library-toolbar edits against the live UI revision."""
import difflib
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "deploy/oci/dist"
RELEASE = "ui-library-toolbar-20261025"
QA = ROOT / "search_index/qa/library-toolbar-2026-10-25"
BASE = "https://sdvxhelper.duckdns.org"
FILES = ("app.js", "explorer.js", "style.css", "index.html")
REVIEWED_MARKERS = {
    "app.js": ("$('filter-count')", "$('catalog-page')", "$('connection')"),
    "style.css": (".picker-heading", ".filter-section{", "  .library-filters{"),
    "index.html": ('<div class="picker-heading">', '<aside class="library-filters panel"'),
}
EXPECTED_EDITS = {"app.js": 3, "style.css": 4, "index.html": 2}


def apply_reviewed_edits(name, live):
    if name == "app.js":
        # The deployed library groups charts by song; keep that renderer intact.
        item_count, page_size = ("songs.length", "songsPerPage") if "songsPerPage" in live else ("filtered.length", "chartsPerPage")
        replacements = {
            "  $('filter-count').textContent": "",
            "  $('catalog-page').textContent": "  $('catalog-page').textContent=`${catalogPage+1} / ${Math.max(1,Math.ceil(" + item_count + "/" + page_size + "))} 페이지`;\n",
            "  $('connection').textContent": "  $('connection').textContent='DB 연결됨';\n",
        }
        lines = live.splitlines(True)
        for prefix, replacement in replacements.items():
            matches = [i for i, line in enumerate(lines) if line.startswith(prefix)]
            assert len(matches) == 1, (name, prefix, matches)
            lines[matches[0]] = replacement
        return "".join(lines)
    before = (QA / (name + ".before")).read_text(encoding="utf-8").splitlines(True)
    after = (ROOT / "search_index/web_assets" / name).read_text(encoding="utf-8").splitlines(True)
    result = live
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    applied = 0
    for tag, i, j, x, y in matcher.get_opcodes():
        old = "".join(before[i:j])
        if tag == "equal" or not any(marker in old for marker in REVIEWED_MARKERS[name]):
            continue
        new = "".join(after[x:y])
        if not old or result.count(old) != 1:
            raise RuntimeError("Live UI differs around a reviewed edit: " + name)
        result = result.replace(old, new, 1)
        applied += 1
    assert applied == EXPECTED_EDITS[name], (name, applied)
    return result


def main():
    OUT.mkdir(exist_ok=True)
    files, expected, content = {}, {}, {}
    diffs = []
    for name in FILES:
        path = "search_index/web_assets/" + name
        route = "/" if name == "index.html" else "/" + name
        request = urllib.request.Request(BASE + route, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=30) as response:
            original = response.read()
        expected[path] = hashlib.sha256(original).hexdigest()
        if name == "explorer.js":
            updated = original
        else:
            live = original.decode("utf-8").replace("\r\n", "\n")
            merged = apply_reviewed_edits(name, live)
            updated = merged.encode("utf-8")
            diffs.extend(difflib.unified_diff(live.splitlines(True), merged.splitlines(True),
                                            fromfile="live/" + name, tofile="release/" + name))
        content[path] = updated
        files[path] = hashlib.sha256(updated).hexdigest()
    html = content["search_index/web_assets/index.html"].decode("utf-8")
    assert 'class="catalog-toolbar"' in html and 'id="filter-count"' not in html
    assert html.count('id="song-sort"') == 1
    manifest = {"release": RELEASE, "files": files, "expected_remote": expected}
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    archive = OUT / (RELEASE + ".tar.gz")
    with tarfile.open(archive, "w:gz") as bundle:
        for name, data in {**content, "patch-manifest.json": manifest_bytes}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o640
            bundle.addfile(info, io.BytesIO(data))
    (OUT / (RELEASE + "-manifest.json")).write_bytes(manifest_bytes)
    (OUT / (RELEASE + ".diff")).write_text("".join(diffs), encoding="utf-8")
    print(json.dumps({"archive": str(archive), "files": files}, indent=2))


if __name__ == "__main__":
    main()
