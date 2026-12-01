"""Small, generation-bound library cache; never loads note data on warm reads."""
import hashlib
import json
import threading
from pathlib import Path

from .index import generation, load_chart


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def build_catalog(db, metadata_path, summary_path):
    metadata = read_json(metadata_path, {"charts": {}, "songs": {}})
    charts = []
    for row in db.execute("SELECT chart_key,metadata,onsets FROM charts ORDER BY chart_key"):
        entry = json.loads(row["metadata"]).get("manifest_entry", {})
        source = load_chart(db, row["chart_key"]).data if not entry.get("title") else {}
        charts.append({"key": row["chart_key"], "title": entry.get("title", source.get("song", row["chart_key"])),
                       "artist": entry.get("artist", source.get("artist", "")),
                       "difficulty": entry.get("difficulty", source.get("difficulty", "")),
                       "level": entry.get("level", source.get("displayed_level")), "onsets": row["onsets"]})
    collection = read_json(summary_path, {})
    return {"schema": 1, "metadata_sha256": fingerprint(metadata_path),
            "summary_sha256": fingerprint(summary_path), "metadata": metadata,
            "catalog": {"charts": charts, "indexed": len(charts), "generation": generation(db),
                        "collected": collection.get("counts", {}).get("success"),
                        "collection_updated": collection.get("updated_at_kst")}}


class CatalogCache:
    def __init__(self, db_path):
        self.path = Path(db_path).with_name("catalog-cache.json")
        self.lock = threading.Lock()
        self.key = None
        self.data = None

    def get(self, db, metadata_path, summary_path):
        def stamp(path):
            s = path.stat() if path.exists() else None
            return (s.st_mtime_ns, s.st_size) if s else None
        key = (generation(db), str(metadata_path), stamp(metadata_path), str(summary_path), stamp(summary_path))
        with self.lock:
            if key == self.key:
                return self.data
            try:
                saved = read_json(self.path, {})
                valid = (isinstance(saved, dict) and saved.get("schema") == 1
                         and isinstance(saved.get("metadata"), dict)
                         and isinstance(saved.get("catalog", {}).get("charts"), list)
                         and saved.get("catalog", {}).get("generation") == key[0]
                         and saved.get("metadata_sha256") == fingerprint(metadata_path)
                         and saved.get("summary_sha256") == fingerprint(summary_path))
            except (OSError, ValueError, TypeError):
                valid = False
            self.data = saved if valid else build_catalog(db, metadata_path, summary_path)
            catalog, metadata = self.data["catalog"], self.data["metadata"]
            song_id = lambda c: metadata["charts"].get(c["key"], {}).get("song_id", c["key"])
            date = lambda c: metadata["songs"].get(song_id(c), {}).get("date", "")
            # Include the whole boundary date in the initial candidate set so
            # the existing browser Korean collation picks the exact first 48.
            self.data["ordered"] = sorted(catalog["charts"], key=date, reverse=True)
            constants = {(c["difficulty"], c["level"]) for c in catalog["charts"] if c["level"] is not None}
            self.data["summary"] = {"songs": len({song_id(c) for c in catalog["charts"]}),
                "difficulties": sorted({c["difficulty"] for c in catalog["charts"]}),
                "constants": [{"difficulty": d, "level": v} for d, v in sorted(constants)]}
            self.key = key
            return self.data

    def page(self, data, offset, limit, initial=False):
        rows = data["ordered"]
        end = min(len(rows), offset + limit)
        metadata = data["metadata"]
        if initial and end:
            def date(c):
                sid = metadata["charts"].get(c["key"], {}).get("song_id", c["key"])
                return metadata["songs"].get(sid, {}).get("date", "")
            cutoff = date(rows[end - 1])
            while end < len(rows) and date(rows[end]) == cutoff:
                end += 1
        charts = rows[offset:end]
        cm = {c["key"]: metadata["charts"][c["key"]] for c in charts if c["key"] in metadata["charts"]}
        sm = {m["song_id"]: metadata["songs"][m["song_id"]] for m in cm.values() if m["song_id"] in metadata["songs"]}
        return {**{k: v for k, v in data["catalog"].items() if k != "charts"}, "charts": charts,
                "metadata": {"charts": cm, "songs": sm}, "summary": data["summary"],
                "pagination": {"next_offset": end, "has_more": end < len(rows), "total": len(rows)}}
