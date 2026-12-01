"""Build only the reviewed page-jump changes from the verified deployed baseline."""
import difflib
import hashlib
import io
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "deploy/oci/dist"
QA = ROOT / "search_index/qa/library-page-jump-2026-10-25"
RELEASE = "ui-library-page-jump-scoped-20261025"


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new, 1)


def main():
    previous = json.loads((OUT / "ui-library-page-jump-20261025-manifest.json").read_text())
    content, diff = {}, []
    with tarfile.open(OUT / "ui-library-pagination-20261025.tar.gz") as baseline:
        for path, expected in previous["expected_remote"].items():
            raw = baseline.extractfile(path).read()
            assert hashlib.sha256(raw).hexdigest() == expected
            old = raw.decode("utf-8")
            new = old
            if path.endswith("/app.js"):
                for line in (
                    "  const ellipsis=()=>{const span=el('span','…','page-ellipsis');span.setAttribute('aria-hidden','true');return span;};\n",
                    "  if(start>0)fragment.append(ellipsis());\n",
                    "  if(end<pageCount)fragment.append(ellipsis());\n",
                ):
                    new = replace_once(new, line, "")
                for source, target in (("catalog-first", "catalog-back-ten"), ("catalog-last", "catalog-forward-ten")):
                    assert new.count("$('" + source + "')") == 2
                    new = new.replace("$('" + source + "')", "$('" + target + "')")
                new = replace_once(new, "$('catalog-back-ten').onclick=()=>goToCatalogPage(0);", "$('catalog-back-ten').onclick=()=>goToCatalogPage(catalogPage-10);")
                new = replace_once(new, "$('catalog-forward-ten').onclick=()=>goToCatalogPage(catalogPageCount-1);", "$('catalog-forward-ten').onclick=()=>goToCatalogPage(catalogPage+10);")
            elif path.endswith("/index.html"):
                new = replace_once(new, 'id="catalog-first" class="page-button" type="button" aria-label="첫 페이지"', 'id="catalog-back-ten" class="page-button" type="button" aria-label="10페이지 뒤로 이동"')
                new = replace_once(new, 'id="catalog-last" class="page-button" type="button" aria-label="마지막 페이지"', 'id="catalog-forward-ten" class="page-button" type="button" aria-label="10페이지 앞으로 이동"')
            elif path.endswith("/style.css"):
                new = replace_once(new, ".page-ellipsis{display:grid;place-items:center;width:18px;color:var(--muted)}\n", "")
                new = replace_once(new, "  .page-ellipsis{width:12px}\n", "")
            content[path] = raw if old == new else new.encode("utf-8")
            diff.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile="baseline/" + path, tofile="release/" + path))
    manifest = {"release": RELEASE, "files": {p: hashlib.sha256(b).hexdigest() for p, b in content.items()}, "expected_remote": previous["files"]}
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode()
    with tarfile.open(OUT / (RELEASE + ".tar.gz"), "w:gz") as archive:
        for path, data in {**content, "patch-manifest.json": manifest_bytes}.items():
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(data), 0o640
            archive.addfile(info, io.BytesIO(data))
    (OUT / (RELEASE + "-manifest.json")).write_bytes(manifest_bytes)
    (OUT / (RELEASE + ".diff")).write_text("".join(diff), encoding="utf-8")
    (QA / "scoped-release-app.js").write_bytes(content["search_index/web_assets/app.js"])
    print("Built minimal page-jump patch from the verified previous server files.")


if __name__ == "__main__":
    main()
