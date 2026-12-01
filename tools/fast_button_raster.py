"""Optional NumPy backend for the existing BT/FX color-row extractor.

Retains the original run boundaries, pixel counts and complete residual audit.
Returns None when NumPy is unavailable so callers can use their Pillow backend.
"""
from collections import Counter

from PIL import Image


def extract_raw(source, lanes, columns):
    try:
        import numpy as np
    except ImportError:
        return None

    columns = list(columns)
    raw = {"schema_version": "0.1", "review_status": "pending_user",
           "time_direction": "bottom_to_top", "chips": [], "holds": [], "audit": {}}
    for typ, name in [("chips", "buttons_normal.png"), ("holds", "holds_normal.png")]:
        with Image.open(source / name) as image:
            pixels = np.asarray(image.convert("RGBA"))
        r, g, b, alpha = (pixels[:, :, i] for i in range(4))
        opaque = alpha > 128
        bt = opaque & ((g > 120) & (b > 140) if typ == "holds"
                       else (r > 170) & (g > 190) & (b > 190))
        fx = opaque & (r > 230) & (b < 55)
        masks = {"bt": bt, "fx": fx}
        assigned = np.zeros(alpha.shape, dtype=bool)
        shapes = Counter()
        for cid, xcol in columns:
            for lane, lo, hi, kind in lanes:
                left, right = xcol + lo, xcol + hi
                if left < 0 or right > alpha.shape[1]:
                    raise ValueError("Lane band is outside the source raster")
                region = masks[kind][:, left:right]
                widths = np.count_nonzero(region, axis=1)
                need = (5 if kind == "bt" else 1) if typ == "holds" else (6 if kind == "bt" else 1)
                accepted = widths >= need
                edges = np.diff(np.concatenate(([False], accepted, [False])).astype(np.int8))
                for top, bottom in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                    top, bottom = int(top), int(bottom)
                    block = region[top:bottom]
                    used_x = np.flatnonzero(np.any(block, axis=0))
                    row_widths = widths[top:bottom]
                    shapes[(lane, bottom - top)] += 1
                    raw[typ].append({
                        "raw_id": f"raw-{typ}-{cid:02d}-{lane}-{bottom:04d}",
                        "lane": lane, "kind": typ[:-1], "column_id": cid, "xcol": xcol,
                        "bbox": [left + int(used_x[0]), top, left + int(used_x[-1]) + 1, bottom],
                        "source_event_y": bottom, "row_count": bottom - top,
                        "colored_pixel_count": int(row_widths.sum()),
                        "min_row_width": int(row_widths.min()),
                        "max_row_width": int(row_widths.max())})
                    assigned[top:bottom, left:right] |= block
        qualified = bt | fx
        ys, xs = np.nonzero(qualified & ~assigned)
        unassigned = list(zip(xs.tolist(), ys.tolist()))
        raw["audit"][typ] = {
            "raw_runs": len(raw[typ]), "qualified_pixels": int(np.count_nonzero(qualified)),
            "assigned_pixels": int(np.count_nonzero(assigned)),
            "unassigned_pixel_count": len(unassigned),
            "unassigned_bounds": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
            if unassigned else None,
            "unassigned_pixels": unassigned,
            "run_height_histogram": [{"lane": lane, "height": height, "runs": count}
                                     for (lane, height), count in sorted(shapes.items())]}
    return raw
