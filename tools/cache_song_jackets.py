"""Download song-card jackets once, then replace hotlinks with local URLs.

Run from the project root: python -m tools.cache_song_jackets
The manifest records provenance and checksums; original images are not modified.
"""
import hashlib
import io
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / "search_index/web_assets/song-meta.json"
IMAGES = ROOT / "search_index/web_assets/jackets"
MANIFEST = ROOT / "deploy/oci/jacket-manifest.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def jacket_name(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "sdvxindex.com"
            or not parsed.path.startswith(("/img/", "//img/"))
            or not parsed.path.endswith(".webp") or parsed.query or parsed.fragment):
        raise ValueError("Unexpected jacket source: " + url)
    return digest(url.encode()) + ".webp"


def save_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(path)


def main():
    from tools.build_song_picker_metadata import build_metadata

    metadata = build_metadata(local_jackets=False)
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"files": []}
    cached = {r["source_url"]: r for r in old["files"]}
    sources = {}
    for key, chart in metadata["charts"].items():
        url = chart.get("jacket_url", "")
        if not url:
            continue
        sources[key] = url
        jacket_name(sources[key])
    IMAGES.mkdir(parents=True, exist_ok=True)

    def acquire(url):
        from PIL import Image

        name = jacket_name(url)
        target = IMAGES / name
        if url in cached and target.is_file() and digest(target.read_bytes()) == cached[url]["sha256"]:
            return cached[url]
        for attempt in range(4):
            try:
                request = urllib.request.Request(url, headers={
                    "User-Agent": "SDVXHelper-jacket-cache/1.0", "Referer": "https://sdvxindex.com/"})
                with urllib.request.urlopen(request, timeout=35) as response:
                    if urlsplit(response.url).netloc != "sdvxindex.com":
                        raise ValueError("Unexpected redirect: " + response.url)
                    data = response.read(5 * 1024 * 1024 + 1)
                if len(data) > 5 * 1024 * 1024 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
                    raise ValueError("Response is not a supported WebP: " + url)
                with Image.open(io.BytesIO(data)) as image:
                    size = list(image.size)
                    image.verify()
                temp = target.with_suffix(".tmp")
                temp.write_bytes(data)
                temp.replace(target)
                return {"source_url": url, "file": name, "sha256": digest(data),
                        "bytes": len(data), "size": size}
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

    records, failures = [], []
    unique = sorted(set(sources.values()))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(acquire, url): url for url in unique}
        for future in as_completed(futures):
            try:
                records.append(future.result())
            except Exception as error:
                failures.append({"url": futures[future], "error": str(error)})
            done = len(records) + len(failures)
            if done % 100 == 0 or done == len(unique):
                print("Jackets: %d/%d, failures: %d" % (done, len(unique), len(failures)), flush=True)
    save_json(MANIFEST, {"source": "SDVX INDEX jacketArtPath; unmodified downloaded WebP",
                        "collected_at": datetime.now(timezone.utc).isoformat(),
                        "files": sorted(records, key=lambda r: r["file"]), "failures": failures})
    if failures:
        raise SystemExit("Downloads incomplete; metadata unchanged. Rerun to resume from verified files.")
    for key, url in sources.items():
        metadata["charts"][key]["jacket_url"] = "/jackets/" + jacket_name(url)
    metadata["jacket_delivery"] = "self_hosted"
    save_json(META, metadata)
    print("Saved %d jackets, %d bytes; metadata now uses local URLs." %
          (len(records), sum(r["bytes"] for r in records)), flush=True)


if __name__ == "__main__":
    main()
