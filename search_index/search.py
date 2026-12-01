"""Positional gram retrieval followed by full phrase comparison.

The exhaustive path is an independent candidate enumerator for recall auditing;
it uses the same documented precise predicate, never a precomputed all-pairs table.
"""
import bisect
import statistics
import time

from .index import generation, load_chart
from . import INDEX_VERSION, TOKENIZER_VERSION
from .model import EPS, gram, mirror_lanes
from .features import FEATURE_VERSION, feature_status, filter_candidates


def lanes(value, mirrored):
    return mirror_lanes(value) if mirrored else value


def point_view(p, start, scale=1, mirrored=False):
    return {"offset_beats": (p["q"] - start) / scale,
            **{k: lanes(p[k], mirrored) for k in ("new", "chips", "starts", "ends", "before", "after")},
            "source_seconds": p["seconds"], "source_event_ids": p["refs"]}


def compare(query, candidate, scale, mirrored, hold_mode, tolerance):
    qo, co = query["onsets"], candidate["onsets"]
    if len(qo) != len(co):
        return None
    onset_residuals = []
    for a, b in zip(qo, co):
        if lanes(a["new"], mirrored) != b["new"]:
            return None
        residual = (b["q"] - candidate["start"]) / scale - (a["q"] - query["start"])
        if abs(residual) > tolerance:
            return None
        onset_residuals.append(residual)
    qp = [point_view(p, query["start"], mirrored=mirrored) for p in query["points"]]
    cp = [point_view(p, candidate["start"], scale=scale) for p in candidate["points"]]
    initial_match = lanes(query["initial_held"], mirrored) == candidate["initial_held"]
    fields = ("new", "chips", "starts", "ends", "before", "after")
    transitions_match = len(qp) == len(cp)
    residuals = []
    if transitions_match:
        for a, b in zip(qp, cp):
            d = b["offset_beats"] - a["offset_beats"]
            residuals.append(d)
            if abs(d) > tolerance or any(a[k] != b[k] for k in fields):
                transitions_match = False
    holds_match = initial_match and transitions_match
    if hold_mode == "strict" and not holds_match:
        return None
    changes = []
    if not initial_match:
        changes.append({"kind": "initial_held_changed", "query": lanes(query["initial_held"], mirrored),
                        "candidate": candidate["initial_held"]})
    if not transitions_match:
        # Time-indexed edit explanation; retaining small offsets is deliberate.
        for a in qp:
            b = next((x for x in cp if abs(x["offset_beats"] - a["offset_beats"]) <= tolerance), None)
            if b is None:
                changes.append({"kind": "transition_missing", "query": a})
            else:
                changed = {k: {"query": a[k], "candidate": b[k]} for k in fields if a[k] != b[k]}
                if changed:
                    changes.append({"kind": "transition_changed", "offset_beats": a["offset_beats"],
                                    "fields": changed, "query_seconds": a["source_seconds"],
                                    "candidate_seconds": b["source_seconds"]})
        for b in cp:
            if not any(abs(a["offset_beats"] - b["offset_beats"]) <= tolerance for a in qp):
                changes.append({"kind": "transition_added", "candidate": b})
    all_residuals = onset_residuals + residuals
    max_error = max((abs(x) for x in all_residuals), default=0)
    return {"input_sequence_match": True, "hold_conditions_match": holds_match,
            "match_kind": ("exact_structure" if max_error <= EPS else "within_algorithm_tolerance")
                          if holds_match else "relaxed_hold_conditions",
            "beat_scale_candidate_over_query": scale,
            "max_alignment_residual_query_beats": max_error,
            "onset_residual_query_beats": onset_residuals,
            "transition_residual_query_beats": residuals,
            "differences": changes}


def intervals(phrase):
    onsets = phrase["onsets"]
    gaps = [{"from_beat": a["q"], "to_beat": b["q"], "beats": b["q"] - a["q"],
             "seconds": b["seconds"] - a["seconds"]} for a, b in zip(onsets, onsets[1:])]
    by_lane = {}
    for p in onsets:
        for lane in p["new"]:
            by_lane.setdefault(lane, []).append(p)
    same_lane = {lane: [{"from_beat": a["q"], "to_beat": b["q"],
                        "seconds": b["seconds"] - a["seconds"], "beats": b["q"] - a["q"]}
                       for a, b in zip(ps, ps[1:])] for lane, ps in by_lane.items()}
    return {"new_input_intervals": gaps, "same_lane_reinput_intervals": same_lane,
            "button_transition_intervals": [{"from_beat": a["q"], "to_beat": b["q"],
                                              "beats": b["q"] - a["q"],
                                              "seconds": b["seconds"] - a["seconds"]}
                                             for a, b in zip(phrase["points"], phrase["points"][1:])]}


def speed(query, candidate):
    qi, ci = intervals(query), intervals(candidate)
    ratios = []
    for q, c in zip(qi["new_input_intervals"], ci["new_input_intervals"]):
        if q["seconds"] <= 0 or c["seconds"] <= 0:
            raise ValueError("nonpositive new-input interval")
        ratios.append(q["seconds"] / c["seconds"])
    if not ratios:
        relation = "insufficient_intervals"
    elif max(ratios) < 1:
        relation = "all_input_intervals_slower"
    elif max(ratios) <= 1 + EPS and min(ratios) < 1 - EPS:
        relation = "no_input_interval_faster"
    elif all(abs(x - 1) <= EPS for x in ratios):
        relation = "same_input_intervals"
    elif min(ratios) > 1:
        relation = "all_input_intervals_faster"
    else:
        relation = "mixed_local_speeds"
    return {"definition": "query_interval_seconds / candidate_interval_seconds; <1 is slower",
            "precision_note": "ratios use stored source seconds; near-unity differences can reflect source rounding",
            "relation": relation, "per_interval_rate_ratios": ratios,
            "min_rate_ratio": min(ratios) if ratios else None,
            "max_rate_ratio": max(ratios) if ratios else None,
            "median_rate_ratio": statistics.median(ratios) if ratios else None,
            "query": qi, "candidate": ci}


def knob_comparison(query, candidate, scale, mirrored, tolerance):
    def side(s):
        return ({"left": "right", "right": "left"}[s] if mirrored else s)
    q_intervals = sorted([[side(s), a, b] for s, a, b in query["active_intervals"]])
    c_intervals = sorted([[s, a / scale, b / scale] for s, a, b in candidate["active_intervals"]])
    q_slams = sorted([[side(s), t] for s, t, _ in query["slams"]])
    c_slams = sorted([[s, t / scale] for s, t, _ in candidate["slams"]])
    def equal(a, b):
        return len(a) == len(b) and all(x[0] == y[0] and
               all(abs(u - v) <= tolerance for u, v in zip(x[1:], y[1:])) for x, y in zip(a, b))
    # Merge interval coverage when checking for additional activity.
    def covered(s, a, b):
        cursor = a
        for qs, qa, qb in q_intervals:
            if qs == s and qa <= cursor + tolerance and qb >= cursor:
                cursor = max(cursor, qb)
        return cursor >= b - tolerance
    extra = any(not covered(s, a, b) for s, a, b in c_intervals)
    extra = extra or any(not any(s == qs and abs(t - qt) <= tolerance for qs, qt in q_slams)
                         for s, t in c_slams)
    return {"activity_match": equal(q_intervals, c_intervals) and equal(q_slams, c_slams),
            "candidate_additional_knob_activity": extra, "query": query, "candidate": candidate,
            "precision_scope": "connection activity and slam timestamps only; no path/direction similarity"}


def knob_geometry(chart, start, end, scale=1, mirrored=False):
    """Stored piecewise paths and slam endpoints, relative to the query phrase.

    This compares transcription geometry, not an inferred player movement.
    Redundant collinear points and source column boundaries are immaterial.
    """
    segments, slams = [], []
    def side(s):
        return {"left": "right", "right": "left"}[s] if mirrored else s
    def position(p):
        return 1 - p if mirrored else p
    paths = [p for p in chart.data["knob_paths"]
             if p["points"][0]["quarter_beat"] < end and p["points"][-1]["quarter_beat"] > start]
    for path in paths:
        for a, b in zip(path["points"], path["points"][1:]):
            qa, qb = a["quarter_beat"], b["quarter_beat"]
            lo, hi = max(start, qa), min(end, qb)
            if hi <= lo or qb <= qa:
                continue
            pa, pb = a["position"], b["position"]
            segments.append([side(path["knob"]), (lo-start)/scale, (hi-start)/scale,
                             position(pa+(pb-pa)*(lo-qa)/(qb-qa)),
                             position(pa+(pb-pa)*(hi-qa)/(qb-qa))])
    for move in chart.data["knob_moves"]:
        if move["start"]["quarter_beat"] >= end or move["end"]["quarter_beat"] <= start:
            continue
        # Detailed paths take precedence over their coarse movement summary.
        if any(p["knob"] == move["knob"] and p["points"][0]["quarter_beat"] < move["end"]["quarter_beat"]
               and p["points"][-1]["quarter_beat"] > move["start"]["quarter_beat"] for p in paths):
            continue
        a, b = move["start"], move["end"]
        qa, qb = a["quarter_beat"], b["quarter_beat"]
        lo, hi = max(start, qa), min(end, qb)
        if hi > lo and qb > qa and "position" in a and "position" in b:
            pa, pb = a["position"], b["position"]
            segments.append([side(move["knob"]), (lo-start)/scale, (hi-start)/scale,
                             position(pa+(pb-pa)*(lo-qa)/(qb-qa)),
                             position(pa+(pb-pa)*(hi-qa)/(qb-qa))])
    canonical = []
    for segment in sorted(set(tuple(s) for s in segments)):
        s, a, b, pa, pb = segment
        if canonical:
            previous = canonical[-1]
            if (previous[0] == s and abs(previous[2]-a) <= EPS and abs(previous[4]-pa) <= EPS
                    and abs((previous[4]-previous[3])*(b-a)-(pb-pa)*(previous[2]-previous[1])) <= EPS):
                previous[2], previous[4] = b, pb
                continue
        canonical.append(list(segment))
    for slam in chart.data["slams"]:
        if start <= slam["quarter_beat"] < end:
            slams.append([side(slam["knob"]), (slam["quarter_beat"]-start)/scale,
                          position(slam["from_position"]), position(slam["to_position"])])
    activity = chart.knob_context(start, end)["active_intervals"]
    available = all(any(s == side(k) and a < hi/scale and b > lo/scale for s, a, b, _, _ in canonical)
                    for k, lo, hi in activity)
    return {"segments": canonical, "slams": sorted(slams), "available": available}


def exact_knobs(query, candidate, tolerance):
    if not query["available"] or not candidate["available"]:
        return False
    for key in ("segments", "slams"):
        a, b = query[key], candidate[key]
        if len(a) != len(b):
            return False
        time_fields = 2 if key == "segments" else 1
        for x, y in zip(a, b):
            if x[0] != y[0] or any(abs(u-v) > (tolerance if i < time_fields else EPS)
                                  for i, (u, v) in enumerate(zip(x[1:], y[1:]))):
                return False
    return True


def evidence(chart, phrase):
    refs = phrase["refs"] + phrase["knobs"]["refs"]
    return {"chart_key": chart.key, "song": chart.data["song"], "difficulty": chart.data["difficulty"],
            "level": chart.data.get("displayed_level", chart.metadata.get("manifest_entry", {}).get("level")),
            "start": chart.locate(phrase["start"]), "end": chart.locate(phrase["end"]),
            "range_semantics": "[start,end) new inputs; hold releases at end included",
            "source_url": chart.data.get("source_url"), "review_status": chart.data["review_status"],
            "source_chart_sha256": chart.metadata.get("source_chart_sha256"),
            "source_chart_path": chart.metadata.get("chart_path"),
            "initial_held": phrase["initial_held"], "button_points": phrase["points"],
            "source_event_ids": refs, "source_events": {r: chart.refs[r] for r in refs},
            "measures": [m for m in chart.measures if m["quarter_beat_start"] < phrase["end"] and
                         m["quarter_beat_start"] + m["beats_per_measure"] > phrase["start"]],
            "tempo_context": [t for i, t in enumerate(chart.tempos) if t["quarter_beat"] < phrase["end"] and
                              (i + 1 == len(chart.tempos) or chart.tempos[i + 1]["quarter_beat"] > phrase["start"])],
            "provenance": chart.data.get("provenance"), "import_provenance": chart.metadata,
            "source_issues": chart.data.get("issues", []),
            "time_basis": chart.data.get("time_basis", "explicit quarter beats, chart-start seconds")}


def search(db, query_chart, start, end, *, hold_mode="strict", mirror=False,
           slower=False, speed_min=None, speed_max=None, allow_same_song=False,
           include_self=False, knob="any", beat_tolerance=EPS, limit=20, exhaustive=False,
           retrieval="indexed", unique_songs=False, offset=0):
    if retrieval not in ("indexed", "legacy"):
        raise ValueError("unknown retrieval mode")
    if hold_mode not in ("strict", "relaxed") or knob not in ("any", "none", "same", "color", "exact"):
        raise ValueError("unknown hold/knob mode")
    if beat_tolerance < 0 or limit < 0 or offset < 0 or any(x is not None and x <= 0 for x in (speed_min, speed_max)):
        raise ValueError("invalid search bounds")
    if speed_min is not None and speed_max is not None and speed_min > speed_max:
        raise ValueError("speed_min > speed_max")
    started = time.perf_counter()
    query = query_chart.phrase(start, end)
    query_geometry = {mirrored: knob_geometry(query_chart, start, end, mirrored=mirrored)
                      for mirrored in ((False, True) if mirror else (False,))} if knob == "exact" else {}
    if not query["onsets"]:
        raise ValueError("query requires at least one new button input")
    n = len(query["onsets"])
    candidates = set()
    seed_candidates = set()
    mirrored_options = (False, True) if mirror else (False,)
    if exhaustive:
        # Oracle: every onset in every chart; does not use gram or sequence prefilter.
        for row in db.execute("SELECT chart_key,onsets FROM charts"):
            for i in range(row["onsets"]):
                for mirrored in mirrored_options:
                    candidates.add((row["chart_key"], i, mirrored))
    else:
        # Choose rarest query gram. For exact input sequences it guarantees recall:
        # a valid match must contain every gram at the same positional offset.
        counts, posting_cache = {}, {}
        for mirrored in mirrored_options:
            size = min(3, n)
            options = []
            for gram_offset in range(n - size + 1):
                signature = gram(query["onsets"], gram_offset, size, mirrored)
                if signature not in counts:
                    counts[signature] = db.execute("SELECT COUNT(*) FROM postings WHERE signature=?", (signature,)).fetchone()[0]
                count = counts[signature]
                options.append((count, gram_offset, signature))
            matching = None
            for _, gram_offset, signature in sorted(options):
                if signature not in posting_cache:
                    posting_cache[signature] = db.execute("SELECT chart_key,position FROM postings WHERE signature=?", (signature,)).fetchall()
                positions = {(row["chart_key"], row["position"] - gram_offset)
                             for row in posting_cache[signature] if row["position"] >= gram_offset}
                if matching is None:
                    matching = positions
                    seed_candidates.update((key, pos, mirrored) for key, pos in matching)
                else:
                    matching.intersection_update(positions)
                if retrieval == "legacy" or not matching:
                    break
            candidates.update((key, pos, mirrored) for key, pos in matching)
    retrieval_seconds = time.perf_counter() - started
    sequence_count = len(candidates)
    feature_metrics = {"feature_rows_read": 0, "feature_rejections": {}}
    feature_started = time.perf_counter()
    features_used = not exhaustive and retrieval == "indexed" and feature_status(db)["complete"]
    if features_used:
        candidates, feature_metrics = filter_candidates(db, candidates, query, hold_mode=hold_mode,
                tolerance=beat_tolerance, slower=slower, speed_min=speed_min, speed_max=speed_max)
    feature_seconds = time.perf_counter() - feature_started
    results, seen = [], set()
    song_results, matched_songs = {}, set()
    retained = offset + limit if limit else 0
    decoded, last_key, chart, total_matches = 0, None, None, 0
    def rank(r):
        return (not r["structure"]["hold_conditions_match"],
                r["structure"]["max_alignment_residual_query_beats"],
                r["knob_context"]["candidate_additional_knob_activity"],
                abs(1 - (r["speed"]["median_rate_ratio"] or 1)),
                r["candidate"]["chart_key"], r["candidate"]["start"]["quarter_beat"])
    precise, skipped_identity = 0, 0
    for key, pos, mirrored in sorted(candidates):
        # Sorted postings group each chart. Retain one decoded chart, not the corpus.
        if key != last_key:
            chart = load_chart(db, key)
            last_key = key
            decoded += 1
        same_identity = chart.identity_hash == query_chart.identity_hash
        same_song = chart.song_identity == query_chart.song_identity
        if not allow_same_song and (same_song or same_identity) and not include_self:
            skipped_identity += 1
            continue
        if pos + n > len(chart.onsets):
            continue
        first = chart.onsets[pos]["q"]
        scale = ((chart.onsets[pos + 1]["q"] - first) /
                 (query["onsets"][1]["q"] - query["onsets"][0]["q"])) if n > 1 else 1.0
        a = first - (query["onsets"][0]["q"] - start) * scale
        b = a + (end - start) * scale
        if a < 0 or b > chart.end + EPS:
            continue
        if not include_self and (same_identity or key == query_chart.key) and a < end and b > start:
            skipped_identity += 1
            continue
        candidate = chart.phrase(a, b)
        precise += 1
        match = compare(query, candidate, scale, mirrored, hold_mode, beat_tolerance)
        if match is None:
            continue
        timing = speed(query, candidate)
        ratios = timing["per_interval_rate_ratios"]
        if slower and (not ratios or not (max(ratios) <= 1 + EPS and min(ratios) < 1 - EPS)):
            continue
        if speed_min is not None and (not ratios or min(ratios) < speed_min):
            continue
        if speed_max is not None and (not ratios or max(ratios) > speed_max):
            continue
        knob_match = knob_comparison(query["knobs"], candidate["knobs"], scale, mirrored, beat_tolerance)
        if knob == "none" and (candidate["knobs"]["active_intervals"] or candidate["knobs"]["slams"]):
            continue
        if knob in ("same", "color", "exact") and not knob_match["activity_match"]:
            continue
        if knob == "exact":
            if not exact_knobs(query_geometry[mirrored], knob_geometry(chart, a, b, scale), beat_tolerance):
                continue
            knob_match.update(geometry_match=True, precision_scope="stored piecewise path positions and slam endpoints; source rounding preserved")
            for context in (knob_match["query"], knob_match["candidate"]):
                context["path_similarity_implemented"] = True
        dedup = (chart.identity_hash, a, b)
        if dedup in seen:
            continue
        seen.add(dedup)
        total_matches += 1
        result = {"candidate": evidence(chart, candidate), "mirrored": mirrored,
                        "structure": match, "speed": timing, "knob_context": knob_match,
                        "practice_claim": "slower input intervals do not establish lower overall difficulty or practice efficacy"}
        if unique_songs:
            song_id = chart.song_identity
            matched_songs.add(song_id)
            result["song_identity"] = song_id
            previous = song_results.get(song_id)
            if previous is None or rank(result) < rank(previous):
                song_results[song_id] = result
            if retained and len(song_results) > 2 * retained:
                song_results = dict(sorted(song_results.items(), key=lambda pair: rank(pair[1]))[:retained])
        else:
            results.append(result)
        if not unique_songs and retained and len(results) > 2 * retained:
            results.sort(key=rank)
            del results[retained:]
    if unique_songs:
        results = list(song_results.values())
    results.sort(key=rank)
    payload = {"engine_versions": {"tokenizer": TOKENIZER_VERSION, "index": INDEX_VERSION,
                                "candidate_features": FEATURE_VERSION},
            "query": evidence(query_chart, query), "options": {"hold_mode": hold_mode, "mirror": mirror,
            "slower": slower, "speed_min": speed_min, "speed_max": speed_max,
            "allow_same_song": allow_same_song, "include_self": include_self, "knob": knob,
            "algorithm_beat_tolerance": beat_tolerance, "source_times_quantized": False},
            "metrics": {"generation": generation(db), "retrieval": "exhaustive" if exhaustive else
                        "rarest_positional_gram" if retrieval == "legacy" else
                        "positional_intersection_and_features" if features_used else "positional_intersection",
                        "seed_candidate_positions": len(candidates) if exhaustive else len(seed_candidates),
                        "sequence_candidate_positions": sequence_count, "features_used": features_used,
                        **feature_metrics, "retrieval_seconds": retrieval_seconds,
                        "feature_filter_seconds": feature_seconds,
                        "charts_decoded": decoded, "candidate_positions": len(candidates),
                        "phrases_compared": precise, "identity_excluded_positions": skipped_identity,
                        "matches_before_limit": total_matches, "elapsed_seconds": time.perf_counter() - started},
            "results": results[offset:offset + limit] if limit else results[offset:]}
    if unique_songs:
        total = len(matched_songs)
        next_offset = offset + len(payload["results"])
        payload["metrics"]["matched_songs"] = total
        payload["options"]["unique_songs"] = True
        payload["pagination"] = {"offset": offset, "limit": limit, "total": total,
                                 "has_more": next_offset < total,
                                 "next_offset": next_offset if next_offset < total else None}
    return payload
