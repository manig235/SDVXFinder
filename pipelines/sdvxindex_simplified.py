"""Collect SDVX INDEX's own simplified layers as a separate reproducible stage.

python -m pipelines.sdvxindex_simplified --sample samples/daisycutter-mxm
Use --offline to rebuild from the downloaded cache without network access.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import base64
import hashlib
import html
import io
import json

PROJECT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://sdvxindex.com/"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def layer_selection(metadata, difficulty="maximum", layout="horizontal"):
    selected = next(d for d in metadata["difficulties"] if d["type"] == difficulty)
    layers = selected["xlChartLayers"][layout]
    result = {mode: [{"index": i, "url": layers["sources"][i],
                      "file": Path(urlparse(layers["sources"][i]).path).name}
                     for i in layers[mode]["normal"]] for mode in ("normal", "simplified")}
    for records in result.values():
        for r in records:
            if urlparse(r["url"]).hostname != "sdvxindexasset.com" or not r["file"].endswith(".png"):
                raise ValueError(f"Unexpected layer source: {r['url']}")
    return selected, result


def png_info(data):
    from PIL import Image
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Layer response is not a PNG")
    with Image.open(io.BytesIO(data)) as image:
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        return {"bytes": len(data), "sha256": sha(data), "size": list(image.size)}


def compose(source_dir, records, target):
    from PIL import Image
    # Chain ticks and PUC-pace text are separate optional overlays in the site UI.
    visible = [r for r in records if not r["file"].startswith(("chain_events_", "puc_pace_"))]
    first = Image.open(source_dir / visible[0]["file"]).convert("RGBA")
    image = Image.new("RGBA", first.size, (21, 23, 27, 255))
    for record in visible:
        layer = Image.open(source_dir / record["file"]).convert("RGBA")
        if layer.size != image.size:
            raise ValueError("Layer dimensions disagree")
        image.alpha_composite(layer)
    image.convert("RGB").save(target)
    return [r["file"] for r in visible]


def comparison_payload(metadata, difficulty, calibration, normal, simplified):
    from PIL import Image
    images = {"normal": Image.open(normal).convert("RGB"), "simplified": Image.open(simplified).convert("RGB")}
    columns = {c["id"]: c for c in calibration["columns"]}
    segments = {}
    for s in calibration["measure_segments"]:
        segments.setdefault(s["measure"], []).append(s)
    measures = calibration["measures"]
    windows = []
    for start in range(0, len(measures), 2):
        selected = measures[start:start + 2]
        entries = {"first": selected[0]["measure"], "last": selected[-1]["measure"]}
        for mode, original in images.items():
            pieces = []
            for m in selected:
                for s in sorted(segments[m["measure"]], key=lambda s: s["beat_start"]):
                    xcol = s.get("xcol", columns[s["column_id"]]["xcol"])
                    pieces.append(original.crop((max(0, xcol - 48), max(0, int(min(s["y_start"], s["y_end"]))),
                                                 min(original.width, xcol + 103), min(original.height, int(max(s["y_start"], s["y_end"]))))))
            width = max(p.width for p in pieces)
            preview = Image.new("RGB", (width, sum(p.height for p in pieces)), (21, 23, 27))
            y = 0
            for p in reversed(pieces):
                preview.paste(p, ((width - p.width) // 2, y))
                y += p.height
            buffer = io.BytesIO()
            preview.save(buffer, "JPEG", quality=73, optimize=True)
            entries[mode] = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
        windows.append(entries)
    return {"song": metadata["title"], "difficulty": difficulty["type"], "windows": windows,
            "source": "SDVX INDEX simplified.normal layer selection", "source_measure_count": len(measures)}


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--sample", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--difficulty", default="maximum")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--inline-output", type=Path)
    args = parser.parse_args(argv)
    sample = args.sample.resolve()
    output = (args.output or sample / "site-simplified").resolve()
    protected_roots = (sample / "source", sample / "full")
    if any(output == root or output.is_relative_to(root) or root.is_relative_to(output) for root in protected_roots):
        parser.error("Output must be separate from normal source/extraction directories")
    if args.inline_output and any(args.inline_output.resolve().is_relative_to(root) for root in protected_roots):
        parser.error("Inline output must not overwrite normal source/extraction files")
    source_dir = output / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = next((sample / "source" / n for n in ("song-source.json", "song-detail.json") if (sample / "source" / n).exists()), None)
    if metadata_path is None:
        parser.error("No saved song metadata found")
    metadata_bytes = metadata_path.read_bytes()
    metadata = json.loads(metadata_bytes)
    difficulty, selections = layer_selection(metadata, args.difficulty)
    old_manifest_path = output / "manifest.json"
    old_manifest = json.loads(old_manifest_path.read_text(encoding="utf-8")) if old_manifest_path.exists() else {}
    cached = {r["url"]: r for r in old_manifest.get("files", [])}
    normal_manifest = sample / "source/manifest.json"
    originals = {r["url"]: r for r in json.loads(normal_manifest.read_text(encoding="utf-8")).get("files", [])} if normal_manifest.exists() else {}
    unique = {r["url"]: r for records in selections.values() for r in records}
    protected = {p: sha(p.read_bytes()) for p in [metadata_path, sample / "full/chart-full.json"] if p.exists()}
    protected.update({sample / "source" / r["file"]: r["sha256"] for r in originals.values() if (sample / "source" / r["file"]).exists()})

    def acquire(record):
        url, name = record["url"], record["file"]
        target = source_dir / name
        if url in cached and target.exists() and sha(target.read_bytes()) == cached[url]["sha256"]:
            return cached[url]
        if url in originals:
            existing = sample / "source" / originals[url]["file"]
            if existing.exists() and sha(existing.read_bytes()) == originals[url]["sha256"]:
                data = existing.read_bytes()
                target.write_bytes(data)
                return {**record, **png_info(data), "origin": "unchanged_normal_source_cache"}
        if args.offline:
            raise ValueError(f"Offline cache missing or changed: {name}")
        import requests
        response = requests.get(url + "?x=1", headers=HEADERS, timeout=35)
        response.raise_for_status()
        data = response.content
        info = png_info(data)
        target.write_bytes(data)
        return {**record, **info, "origin": "downloaded_from_declared_site_asset"}

    with ThreadPoolExecutor(max_workers=4) as pool:
        files = list(pool.map(acquire, unique.values()))
    sizes = {tuple(r["size"]) for r in files}
    if len(sizes) != 1:
        raise ValueError(f"Layer dimension mismatch: {sizes}")
    (source_dir / "song-metadata.json").write_bytes(metadata_bytes)
    normal_path, simplified_path = output / "normal-composite.png", output / "simplified-composite.png"
    rendered = {"normal": compose(source_dir, selections["normal"], normal_path),
                "simplified": compose(source_dir, selections["simplified"], simplified_path)}
    calibration_path = sample / "full/calibration-full.json"
    calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
    payload = comparison_payload(metadata, difficulty, calibration, normal_path, simplified_path)
    template_path = Path(__file__).with_name("sdvxindex-simplified-review.html")
    fragment = template_path.read_text(encoding="utf-8").replace("__SITE_DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    if len(fragment.encode("utf-8")) >= 1_000_000:
        raise ValueError("Inline comparison exceeds 1 MB")
    css = ":root{color-scheme:light dark;--foreground:light-dark(#202124,#eee);--background:light-dark(#fff,#17181b);--border:light-dark(#ddd,#444);font:14px system-ui;color:var(--foreground);background:var(--background)}body{margin:20px;max-width:850px;margin-inline:auto}h3{font-size:18px;font-weight:500}.text-small{font-size:12px}.form-label{display:block;margin:12px 0}.form-select{display:block;padding:8px;max-width:100%;font:inherit;color:var(--foreground);background:var(--background);border:1px solid var(--border);border-radius:6px}"
    standalone = "<!doctype html><html lang=\"ko\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>" + html.escape(metadata["title"]) + " · SDVX INDEX 간략화</title><style>" + css + "</style><body>" + fragment + "</body></html>"
    (output / "review.html").write_text(standalone, encoding="utf-8")
    if args.inline_output:
        args.inline_output.parent.mkdir(parents=True, exist_ok=True)
        args.inline_output.write_text(fragment, encoding="utf-8")
    changed = [str(path) for path, expected in protected.items() if sha(path.read_bytes()) != expected]
    if changed:
        raise RuntimeError(f"Normal inputs changed during collection: {changed}")
    validation = {"status": "passed", "site_declared_source_selection_used": True,
                  "png_files": len(files), "matching_layer_dimensions": list(next(iter(sizes))),
                  "all_measures_in_comparison": sum(w["last"] - w["first"] + 1 for w in payload["windows"]) == len(calibration["measures"]),
                  "comparison_measures": len(calibration["measures"]), "protected_inputs_unchanged": True,
                  "custom_simplification_performed": False, "custom_slam_equivalence_asserted": False}
    (output / "validation.json").write_text(dump(validation), encoding="utf-8")
    manifest = {"pipeline": "sdvxindex_simplified_layers", "version": VERSION,
                "song": metadata["title"], "difficulty": difficulty["type"],
                "source_metadata": {"path": str(metadata_path.relative_to(PROJECT)), "sha256": sha(metadata_bytes)},
                "layout": "horizontal", "site_selection": "simplified.normal", "selections": selections,
                "retrieved_at_utc": old_manifest.get("retrieved_at_utc", datetime.now(timezone.utc).isoformat()),
                "files": files, "composite_layers": rendered,
                "excluded_optional_overlays": ["chain_events_*", "puc_pace_*"],
                "provenance": "site-provided simplified PNGs; no local geometric simplification",
                "implementation": [{"path": str(p.relative_to(PROJECT)), "sha256": sha(p.read_bytes())} for p in (Path(__file__), template_path)],
                "outputs": [{"file": p.name, "sha256": sha(p.read_bytes()), "bytes": p.stat().st_size} for p in (normal_path, simplified_path, output / "review.html", output / "validation.json")]}
    (output / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    print(dump({"song": metadata["title"], "output": str(output), "files": len(files),
                "simplified_layers": [r["file"] for r in selections["simplified"] if "simplified" in r["file"]],
                "validation": validation, "inline_bytes": len(fragment.encode("utf-8"))}))
    return validation


if __name__ == "__main__":
    main()
