"""Display adapter for tools/json-chart-renderer.js; no raster dependencies.

Keep the indexed event geometry and original per-measure transcription spacing.
The spacing is not a gameplay scroll-speed measurement.
"""
from .model import LANES


def display_spacing(measure):
    # Some raster transcriptions explicitly store unknown spacing as null.
    # Use the display default without changing the source transcription.
    spacing = measure.get("pixels_per_beat")
    return 48 if spacing is None else spacing


def compact(data, measures):
    lo = measures[0]["quarter_beat_start"]
    hi = measures[-1]["quarter_beat_start"] + measures[-1]["beats_per_measure"]
    overlap = lambda a, b: a < hi and b > lo
    paths = []
    for path in data["knob_paths"]:
        points = path["points"]
        if not overlap(points[0]["quarter_beat"], points[-1]["quarter_beat"]):
            continue
        selected = set()
        for i in range(len(points) - 1):
            if points[i]["quarter_beat"] <= hi and points[i+1]["quarter_beat"] >= lo:
                selected.update((i, i+1))
        if not selected:
            continue
        vertices = [[points[i]["quarter_beat"], points[i]["position"]] for i in sorted(selected)]
        nodes = []
        for a, b in zip(vertices, vertices[1:]):
            nodes.append(a)
            for m in measures:
                q = m["quarter_beat_start"]
                if a[0] < q < b[0]:
                    nodes.append([q, a[1] + (b[1]-a[1])*(q-a[0])/(b[0]-a[0])])
        nodes.append(vertices[-1])
        paths.append([int(path["knob"] == "right"), nodes])
    tempo = [t for t in data["tempo_events"] if t["quarter_beat"] <= lo][-1:]
    tempo += [t for t in data["tempo_events"] if lo < t["quarter_beat"] < hi]
    return {"song": data["song"], "difficulty": data["difficulty"], "start": lo, "end": hi,
            "measures": [[m["measure"], m["quarter_beat_start"], m["beats_per_measure"], display_spacing(m)] for m in measures],
            "tempo": [[t["quarter_beat"], t["bpm"]] for t in tempo],
            "chips": [[LANES.index(o["lane"]), o["quarter_beat"]] for o in data["chips"] if lo <= o["quarter_beat"] < hi],
            "holds": [[LANES.index(o["lane"]), o["start"]["quarter_beat"], o["end"]["quarter_beat"]] for o in data["holds"]
                      if overlap(o["start"]["quarter_beat"], o["end"]["quarter_beat"])],
            "slams": [[int(o["knob"] == "right"), o["quarter_beat"], o["from_position"], o["to_position"]] for o in data["slams"]
                      if lo <= o["quarter_beat"] < hi], "paths": paths,
            "review_status": data["review_status"], "representation": "normal_transcription_not_site_simplified"}


def preview(chart, start, end):
    if not 0 <= start < end <= chart.end + 1e-8:
        raise ValueError("시작·종료 지점을 채보 범위 안에서 순서대로 지정해주세요.")
    measures = [m for m in chart.measures if m["quarter_beat_start"] < end and
                m["quarter_beat_start"] + m["beats_per_measure"] > start]
    groups, current, height = [], [], 0
    for m in measures:
        size = m["beats_per_measure"] * display_spacing(m)
        if current and (len(current) >= 4 or height + size > 768):
            groups.append(current)
            current, height = [], 0
        current.append(m)
        height += size
    if current:
        groups.append(current)
    return {"key": chart.key, "selection": [start, end],
            "columns": [compact(chart.data, group) for group in groups],
            "representation": "normal_transcription_not_site_simplified"}
