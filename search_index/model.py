"""Exact source times, button transitions and range construction.

No rhythm quantization, raster analysis, difficulty scoring or fingering inference.
"""
import bisect
import copy
import hashlib
import json
import math
import re

LANES = ("BT-A", "BT-B", "BT-C", "BT-D", "FX-L", "FX-R")
MIRROR = dict(zip(LANES, ("BT-D", "BT-C", "BT-B", "BT-A", "FX-R", "FX-L")))
EPS = 1e-8  # floating arithmetic only; never groups distinct source timestamps


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(dumps(value).encode("utf-8")).hexdigest()


def number(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("non-finite timing value")
    return x


class Chart:
    def __init__(self, data, key="explicit", metadata=None):
        self.data, self.key, self.metadata = data, key, metadata or {}
        if not isinstance(data, dict):
            raise ValueError("chart must be a JSON object")
        if data.get("schema_version") != "1.0.0":
            raise ValueError("unsupported chart schema_version")
        for field in ("song", "difficulty", "review_status", "measures", "tempo_events",
                      "chips", "holds", "slams", "knob_paths", "knob_moves", "knob_connections"):
            if field not in data:
                raise ValueError("missing chart field: " + field)
        if not isinstance(data["song"], str) or not isinstance(data["difficulty"], str):
            raise ValueError("song and difficulty must be strings")
        self.measures = sorted(data["measures"], key=lambda m: m["quarter_beat_start"])
        self.tempos = sorted(data["tempo_events"], key=lambda t: t["quarter_beat"])
        if not self.measures or not self.tempos or self.tempos[0]["quarter_beat"] != 0:
            raise ValueError("measures and tempo from beat zero required")
        for m in self.measures:
            if number(m["beats_per_measure"]) <= 0:
                raise ValueError("nonpositive measure duration")
        for t in self.tempos:
            if number(t["bpm"]) <= 0:
                raise ValueError("nonpositive BPM")
            number(t["quarter_beat"])
            number(t["seconds_from_chart_start"])
        self.end = number(data.get("chart_end", {}).get("quarter_beat",
                          self.measures[-1]["quarter_beat_start"] + self.measures[-1]["beats_per_measure"]))
        points = {}
        self.refs = {}
        for kind in ("chips", "holds", "slams", "knob_paths", "knob_moves", "knob_connections"):
            for obj in data[kind]:
                ref = kind + ":" + obj["id"]
                if ref in self.refs:
                    raise ValueError("duplicate source event ID: " + ref)
                self.refs[ref] = obj
                ts = obj.get("points") or ([obj["start"], obj["end"]] if "start" in obj else [obj])
                for t in ts:
                    q, seconds = number(t["quarter_beat"]), number(t["seconds_from_chart_start"])
                    if q < 0 or q > self.end + EPS or seconds < 0:
                        raise ValueError("source time outside chart")
                    if abs(self.seconds(q) - seconds) > 0.00003:
                        raise ValueError("source seconds inconsistent with tempo map")
                if "start" in obj and obj["end"]["quarter_beat"] <= obj["start"]["quarter_beat"]:
                    raise ValueError("nonpositive source interval")
                if kind not in ("chips", "holds"):
                    continue
                lane = obj["lane"]
                if lane not in LANES:
                    raise ValueError("unknown button lane: " + lane)
                events = [(obj, "chips")] if kind == "chips" else [(obj["start"], "starts"), (obj["end"], "ends")]
                for t, action in events:
                    q = t["quarter_beat"]  # exact source value; no rounding or merging
                    p = points.setdefault(q, {"q": q, "seconds": t["seconds_from_chart_start"],
                                              "chips": [], "starts": [], "ends": [], "refs": []})
                    if abs(p["seconds"] - t["seconds_from_chart_start"]) > 0.00003:
                        raise ValueError("inconsistent seconds at identical beat")
                    p[action].append(lane)
                    p["refs"].append(ref)
        active = {lane: 0 for lane in LANES}
        self.points = []
        for q in sorted(points):
            p = points[q]
            p["before"] = sorted(k for k, n in active.items() if n)
            for lane in p["ends"]:
                active[lane] -= 1
                if active[lane] < 0:
                    raise ValueError("hold end without start")
            for lane in p["starts"]:
                active[lane] += 1
            p["after"] = sorted(k for k, n in active.items() if n)
            for f in ("chips", "starts", "ends", "refs"):
                p[f].sort()
            p["new"] = sorted(set(p["chips"] + p["starts"]))
            self.points.append(p)
        self.qs = [p["q"] for p in self.points]
        self.onsets = [p for p in self.points if p["new"]]
        self.onset_qs = [p["q"] for p in self.onsets]
        self.song_identity = self.metadata.get("songid")
        if self.song_identity is None:
            match = re.search(r"/s/(\d+)/", data.get("source_url", ""))
            self.song_identity = str(int(match.group(1))) if match else data["song"].casefold()
        else:
            self.song_identity = str(self.song_identity).lstrip("0") or "0"
        self.identity_hash = digest({"buttons": [{k: p[k] for k in ("q", "seconds", "chips", "starts", "ends")}
                                                  for p in self.points],
                                     "slams": [[s["knob"], s["quarter_beat"], s["direction"],
                                                s["from_position"], s["to_position"]] for s in data["slams"]],
                                     "connections": [[s["knob"], s["start"]["quarter_beat"],
                                                       s["end"]["quarter_beat"]] for s in data["knob_connections"]],
                                     "paths": [[s["knob"], [[p["quarter_beat"], p["position"]] for p in s["points"]]]
                                               for s in data["knob_paths"]]})

    def seconds(self, q):
        idx = bisect.bisect_right([t["quarter_beat"] for t in self.tempos], q) - 1
        t = self.tempos[max(idx, 0)]
        return t["seconds_from_chart_start"] + (q - t["quarter_beat"]) * 60 / t["bpm"]

    def locate(self, q):
        idx = bisect.bisect_right([m["quarter_beat_start"] for m in self.measures], q) - 1
        m = self.measures[max(idx, 0)]
        return {"measure": m["measure"], "beat_offset": q - m["quarter_beat_start"],
                "quarter_beat": q, "seconds_from_chart_start": self.seconds(q)}

    def position(self, value):
        """CLI M:offset uses zero-based quarter-note offset within printed measure."""
        m, offset = value.split(":") if ":" in value else (value, "0")
        found = next((x for x in self.measures if x["measure"] == int(m)), None)
        if found is None or not 0 <= float(offset) <= found["beats_per_measure"]:
            raise ValueError("invalid measure:offset " + value)
        return found["quarter_beat_start"] + float(offset)

    def held_before(self, q):
        idx = bisect.bisect_left(self.qs, q)
        return self.points[idx - 1]["after"][:] if idx else []

    def phrase(self, start, end):
        if not (0 <= start < end <= self.end + EPS):
            raise ValueError("phrase outside chart or empty")
        pts = []
        for p in self.points[bisect.bisect_left(self.qs, start):bisect.bisect_right(self.qs, end)]:
            if p["q"] < end:
                pts.append(copy.deepcopy(p))
            elif p["ends"]:  # right edge: releases only, next phrase's inputs excluded
                x = copy.deepcopy(p)
                x.update(chips=[], starts=[], new=[], after=sorted(set(p["before"]) - set(p["ends"])))
                x["refs"] = [r for r in p["refs"] if r.startswith("holds:") and
                             self.refs[r]["end"]["quarter_beat"] == end]
                pts.append(x)
        initial = self.held_before(start)
        refs = {r for p in pts for r in p["refs"]}
        refs.update("holds:" + h["id"] for h in self.data["holds"]
                    if h["start"]["quarter_beat"] < start < h["end"]["quarter_beat"])
        onsets = [p for p in pts if p["new"]]
        knobs = self.knob_context(start, end)
        return {"start": start, "end": end, "initial_held": initial, "points": pts,
                "onsets": onsets, "refs": sorted(refs), "knobs": knobs}

    def knob_context(self, start, end):
        intervals, slams, refs = [], [], []
        for k in self.data["knob_connections"]:
            a, b = k["start"]["quarter_beat"], k["end"]["quarter_beat"]
            if a < end and b > start:
                intervals.append([k["knob"], max(a, start) - start, min(b, end) - start])
                refs.append("knob_connections:" + k["id"])
        for s in self.data["slams"]:
            if start <= s["quarter_beat"] < end:
                slams.append([s["knob"], s["quarter_beat"] - start, s["direction"]])
                refs.append("slams:" + s["id"])
        for kind in ("knob_paths", "knob_moves"):
            for obj in self.data[kind]:
                a = obj["points"][0] if kind == "knob_paths" else obj["start"]
                b = obj["points"][-1] if kind == "knob_paths" else obj["end"]
                if a["quarter_beat"] < end and b["quarter_beat"] > start:
                    refs.append(kind + ":" + obj["id"])
                    # Do not hide activity when connection extraction is missing or partial.
                    intervals.append([obj["knob"], max(a["quarter_beat"], start) - start,
                                      min(b["quarter_beat"], end) - start])
        merged = []
        for side, a, b in sorted(intervals):
            if merged and merged[-1][0] == side and a <= merged[-1][2]:
                merged[-1][2] = max(merged[-1][2], b)
            else:
                merged.append([side, a, b])
        return {"active_intervals": merged, "slams": sorted(slams), "refs": sorted(refs),
                "representation": "original_chart_connections_and_events",
                "activity_basis": "union_of_original_connections_paths_moves",
                "path_similarity_implemented": False}


def mirror_lanes(lanes):
    return sorted(MIRROR[x] for x in lanes)


def gram(onsets, position, length, mirrored=False):
    return dumps([mirror_lanes(p["new"]) if mirrored else p["new"]
                  for p in onsets[position:position + length]])


def explicit_chart(sequence, step=0.25, bpm=120, duration=None):
    """Space-separated [beat:]A+B+L^ / L$; compact 4R32L1 also accepted."""
    if step <= 0 or bpm <= 0:
        raise ValueError("step and BPM must be positive")
    aliases = dict(zip("ABCDLR1234", LANES + LANES[:4]))
    tokens = list(sequence) if re.fullmatch(r"[1-4LR]+", sequence) else sequence.split()
    chips, holds, active, actions = [], [], {}, []
    previous = -1.0
    def time(q):
        return {"measure": int(q // 4) + 1, "beat_offset": q % 4, "quarter_beat": q,
                "seconds_from_chart_start": q * 60 / bpm}
    for i, token in enumerate(tokens):
        q, text = (token.split(":", 1) if ":" in token else (str(i * step), token))
        q = number(q)
        if q < 0 or q < previous:
            raise ValueError("explicit beats must be nonnegative and ordered")
        previous = q
        for part in text.split("+"):
            if part == ".":
                continue
            if not re.fullmatch(r"[ABCDLR1-4][\^$]?", part):
                raise ValueError("invalid sequence action: " + part)
            lane = aliases[part[0]]
            actions.append(q)
            if part.endswith("^"):
                if lane in active:
                    raise ValueError("hold already active: " + lane)
                active[lane] = time(q)
            elif part.endswith("$"):
                if lane not in active:
                    raise ValueError("hold release without start: " + lane)
                holds.append({"id": "explicit-hold-" + str(len(holds)), "lane": lane,
                              "start": active.pop(lane), "end": time(q)})
            else:
                chips.append({"id": "explicit-chip-" + str(len(chips)), "lane": lane, **time(q)})
    end = number(duration) if duration is not None else max(actions or [0]) + step
    if end <= max(actions or [0]):
        # A release may be exactly at the right boundary.
        if any(c["quarter_beat"] >= end for c in chips) or end < max(actions or [0]):
            raise ValueError("duration must cover all inputs")
    for lane, start in active.items():
        holds.append({"id": "explicit-hold-" + str(len(holds)), "lane": lane,
                      "start": start, "end": time(end + step)})
    chart_end = max(end, max((h["end"]["quarter_beat"] for h in holds), default=end))
    data = {"schema_version": "1.0.0", "song": "Explicit sequence", "difficulty": "query",
            "review_status": "user_query_not_verified_chart", "chips": chips, "holds": holds,
            "slams": [], "knob_paths": [], "knob_moves": [], "knob_connections": [],
            "measures": [{"measure": i + 1, "quarter_beat_start": i * 4, "beats_per_measure": 4}
                         for i in range(int(chart_end // 4) + 1)],
            "tempo_events": [{**time(0), "bpm": bpm}], "chart_end": time(chart_end),
            "provenance": {"kind": "explicit_query", "sequence": sequence}}
    return Chart(data), end
