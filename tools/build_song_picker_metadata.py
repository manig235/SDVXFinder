"""Build song-card metadata from the existing catalog snapshot; no downloads."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from search_index.index import connect, load_chart
from tools.cache_song_jackets import jacket_name

ROOT = Path(__file__).resolve().parents[1]
TYPES = dict(NOV="novice", ADV="advanced", EXH="exhaust", INF="infinite",
             GRV="gravity", HVN="heavenly", VVD="vivid", XCD="exceed",
             MXM="maximum", ULT="ultimate")


def build_metadata(local_jackets=True):
    source = json.loads((ROOT / "corpus/catalog-source.json").read_text(encoding="utf-8-sig"))
    songs = {str(s["songid"]): s for s in source}
    manifest_path = ROOT / "deploy/oci/jacket-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"files": []}
    cached = {r["source_url"]: r["file"] for r in manifest["files"]}
    result = {"source": "corpus/catalog-source.json (existing snapshot)", "charts": {}, "songs": {}}
    db = connect(ROOT / "search_index/index.sqlite", readonly=True)
    try:
        for row in db.execute("SELECT chart_key,metadata FROM charts ORDER BY chart_key"):
            entry = json.loads(row["metadata"]).get("manifest_entry", {})
            song_id = str(entry.get("songid") or "")
            difficulty = entry.get("difficulty")
            if not song_id:
                data = load_chart(db, row["chart_key"]).data
                match = re.fullmatch(r"/s/(\d+)/\d+/?", urlsplit(data.get("source_url", "")).path)
                song_id = match[1].zfill(4) if match else row["chart_key"]
                difficulty = data.get("difficulty")
            song = songs.get(song_id, {})
            variant = next((d for d in song.get("difficulties", [])
                            if d.get("type") == (entry.get("type") or TYPES.get(difficulty))), {})
            jacket = variant.get("jacketArtPath", "")
            parsed = urlsplit(jacket)
            if parsed.scheme != "https" or parsed.netloc != "sdvxindex.com":
                jacket = ""
            if jacket and local_jackets:
                name = jacket_name(jacket)
                jacket = "/jackets/" + name if cached.get(jacket) == name and (ROOT / "search_index/web_assets/jackets" / name).is_file() else ""
            result["charts"][row["chart_key"]] = {"song_id": song_id, "jacket_url": jacket}
            result["songs"][song_id] = {"bpm": song.get("bpm", ""), "date": song.get("date", "")}
    finally:
        db.close()
    result["jacket_delivery"] = "self_hosted" if local_jackets else "remote_sources_for_collection"
    return result


def main():
    result = build_metadata()
    target = ROOT / "search_index/web_assets/song-meta.json"
    target.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("Wrote %d charts / %d songs: %s" % (len(result["charts"]), len(result["songs"]), target))


if __name__ == "__main__":
    main()
