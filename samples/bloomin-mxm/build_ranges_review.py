"""Embed review events and original measure crops in a self-contained fragment."""
from pathlib import Path
import base64
import io
import json
from PIL import Image

ROOT = Path(__file__).parent
VIZ = Path(r"C:\Users\Manig\.codex\visualizations\2026\10\23\01a1694a-00ec-7e13-abd0-9aa228e8f042")
COLUMNS = [(35, 39, 1347), (39, 43, 1472), (55, 59, 1972),
           (59, 62, 2097), (91, 95, 3222), (95, 99, 3347),
           (99, 104, 3472), (116, 120, 3972), (120, 124, 4097)]


def source_image(measure, composite):
    first, last, center = next(c for c in COLUMNS if c[0] <= measure < c[1])
    bottom = 972 - (measure-first)*192
    crop = composite.crop((center-66, bottom-192, center+60, bottom))
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def build(data):
    composite = Image.open(ROOT / "source-composite.png")
    images = {str(m): source_image(m, composite) for r in data["ranges"]
              for m in range(r["start_measure"], r["end_measure"]+1)}
    # Raster traces stay in ranges-traces.json; the comparison uses event data.
    payload = {"ranges": data["ranges"], "images": images}
    fragment = (ROOT / "ranges-review-template.html").read_text(encoding="utf-8")
    fragment = fragment.replace("__REVIEW_DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    target = VIZ / "bloomin-ranges-review.html"
    target.write_text(fragment, encoding="utf-8")
    assert target.stat().st_size < 1_000_000
    print(json.dumps({"path": str(target), "bytes": target.stat().st_size, "measures": len(images)}))


if __name__ == "__main__":
    build(json.loads((ROOT / "ranges-reviewed.json").read_text(encoding="utf-8")))
