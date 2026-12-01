"""Independently audit the level 1-20 corpus without changing chart/status data.

Only a success marker whose chart hash and stored evidence pass verification is
counted as verified. Failed and not-yet-attempted charts remain visible. This
checks raster transcription consistency, not human review or game difficulty.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from typing import Any


PROJECT = Path(__file__).resolve().parents[1]
KINDS = ("chips", "holds", "slams", "knob_paths", "knob_moves", "knob_connections")
LANES = {"BT-A", "BT-B", "BT-C", "BT-D", "FX-L", "FX-R"}
TOLERANCE = 2e-5


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def safe_path(relative: str, root: Path = PROJECT) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("Expected nonempty project-relative path")
    resolved = (root / relative).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("Path leaves intended directory")
    return resolved


def finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class Audit:
    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []
        self.error_count = 0

    def error(self, kind: str, **details: Any) -> None:
        self.error_count += 1
        if len(self.errors) < 100:
            self.errors.append({"kind": kind, **details})

    def require(self, condition: bool, kind: str, **details: Any) -> bool:
        if not condition:
            self.error(kind, **details)
        return bool(condition)


def validate_manifest(manifest: dict[str, Any]) -> tuple[Audit, dict[str, dict[str, Path]]]:
    audit = Audit()
    paths: dict[str, dict[str, Path]] = {}
    rows = manifest.get("charts")
    if not audit.require(isinstance(rows, list), "charts_not_array"):
        return audit, paths
    seen: dict[str, set[Any]] = {field: set() for field in ("chart_key", "source_url", "identity", "sample_dir", "chart_json", "validation_json", "metrics_json")}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            audit.error("chart_not_object", index=index)
            continue
        key = row.get("chart_key")
        if not audit.require(isinstance(key, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", key)), "invalid_chart_key", index=index):
            continue
        for field in ("chart_key", "source_url", "sample_dir", "chart_json", "validation_json", "metrics_json", "identity"):
            value = (str(row.get("songid")), row.get("type")) if field == "identity" else row.get(field)
            try:
                duplicate = value in seen[field]
                seen[field].add(value)
            except TypeError:
                audit.error("invalid_unique_field", chart_key=key, field=field)
                continue
            audit.require(value is not None and not duplicate, "missing_or_duplicate", chart_key=key, field=field)
        level, integer_level = row.get("level"), row.get("integer_level")
        try:
            numeric_level = float(level)
            valid_level = math.isfinite(numeric_level) and math.floor(numeric_level) == integer_level and integer_level in range(1, 21)
        except (TypeError, ValueError, OverflowError):
            valid_level = False
        audit.require(valid_level, "invalid_level", chart_key=key, level=level, integer_level=integer_level)
        audit.require(type(row.get("shard")) is int and row["shard"] in (0, 1, 2), "invalid_shard", chart_key=key)
        try:
            record_paths = {field: safe_path(row[field]) for field in ("sample_dir", "chart_json", "validation_json", "metrics_json")}
            for field in ("chart_json", "validation_json", "metrics_json"):
                audit.require(record_paths[field].is_relative_to(record_paths["sample_dir"]), "artifact_outside_sample", chart_key=key, field=field)
            record_paths["status_json"] = safe_path(f"corpus/status/{key}.json")
            paths[key] = record_paths
        except (KeyError, TypeError, ValueError) as exc:
            audit.error("unsafe_or_missing_path", chart_key=key, message=str(exc))
    declared_count = manifest.get("chart_count", manifest.get("total_charts"))
    if declared_count is not None:
        audit.require(declared_count == len(rows), "declared_count_mismatch", declared=declared_count, actual=len(rows))
    return audit, paths


def validate_chart(chart: dict[str, Any], metrics: dict[str, Any], validation: dict[str, Any], song: dict[str, Any], audit: Audit, deep: bool = False) -> None:
    measures = chart.get("measures", [])
    if not audit.require(isinstance(measures, list) and bool(measures), "missing_measures"):
        return
    measure_map: dict[int, dict[str, Any]] = {}
    expected_start = 0.0
    for index, measure in enumerate(measures):
        number = measure.get("measure")
        audit.require(number == index + 1, "nonsequential_measure", index=index, measure=number)
        start, length = measure.get("quarter_beat_start"), measure.get("beats_per_measure")
        if not audit.require(finite(start) and finite(length) and length > 0, "invalid_measure_time", measure=number):
            continue
        audit.require(abs(start - expected_start) <= TOLERANCE, "measure_gap_or_overlap", measure=number)
        expected_start = start + length
        measure_map[number] = measure
    tempos = chart.get("tempo_events", [])
    if not audit.require(isinstance(tempos, list) and bool(tempos), "missing_tempos"):
        return
    tempo_q: list[float] = []
    tempo_seconds: list[float] = []
    for index, tempo in enumerate(tempos):
        q, bpm = tempo.get("quarter_beat"), tempo.get("bpm")
        if not audit.require(finite(q) and finite(bpm) and q >= 0 and bpm > 0, "invalid_tempo", index=index):
            return
        if index:
            if not audit.require(q > tempo_q[-1], "nonincreasing_tempos", index=index):
                return
            tempo_seconds.append(tempo_seconds[-1] + (q - tempo_q[-1]) * 60 / tempos[index - 1]["bpm"])
        else:
            audit.require(abs(q) <= TOLERANCE, "tempo_does_not_begin_at_zero")
            tempo_seconds.append(0.0)
        tempo_q.append(q)

    def seconds(q: float) -> float:
        index = max(0, bisect_right(tempo_q, q) - 1)
        return tempo_seconds[index] + (q - tempo_q[index]) * 60 / tempos[index]["bpm"]

    end = chart.get("chart_end", {}).get("quarter_beat")
    if not audit.require(finite(end) and end >= 0, "missing_or_invalid_chart_end"):
        return

    def check_point(point: Any, event_id: str) -> None:
        if not isinstance(point, dict):
            audit.error("point_not_object", event=event_id)
            return
        fields = ("quarter_beat", "beat_offset", "seconds_from_chart_start")
        if not audit.require(all(finite(point.get(field)) for field in fields), "invalid_time_fields", event=event_id):
            return
        q, offset, actual_seconds = (point[field] for field in fields)
        if not audit.require(type(point.get("measure")) is int and point["measure"] in measure_map, "unknown_measure", event=event_id):
            return
        measure = measure_map[point["measure"]]
        audit.require(-TOLERANCE <= q <= end + TOLERANCE, "event_outside_raster", event=event_id)
        audit.require(-TOLERANCE <= offset <= measure["beats_per_measure"] + TOLERANCE, "offset_outside_measure", event=event_id)
        audit.require(abs(measure["quarter_beat_start"] + offset - q) <= TOLERANCE, "measure_time_mismatch", event=event_id)
        audit.require(abs(seconds(q) - actual_seconds) <= TOLERANCE, "tempo_seconds_mismatch", event=event_id)
        if "absolute_beat" in point:
            audit.require(finite(point["absolute_beat"]) and abs(point["absolute_beat"] - q) <= TOLERANCE, "absolute_quarter_beat_mismatch", event=event_id)

    for index, tempo in enumerate(tempos):
        check_point(tempo, f"tempo-{index}")
    check_point(chart["chart_end"], "chart_end")
    if "last_observed_action" in chart:
        check_point(chart["last_observed_action"], "last_observed_action")
    ids: set[str] = set()
    for kind in KINDS:
        events = chart.get(kind)
        if not audit.require(isinstance(events, list), "missing_event_array", field=kind):
            continue
        for index, event in enumerate(events if deep else events[:1]):
            event_id = event.get("id")
            audit.require(isinstance(event_id, str) and event_id not in ids, "invalid_or_duplicate_event_id", field=kind, index=index)
            if isinstance(event_id, str):
                ids.add(event_id)
            if kind in ("chips", "holds"):
                audit.require(event.get("lane") in LANES, "unknown_button_lane", event=event_id)
            if kind in ("chips", "slams"):
                points = [event]
            elif kind == "knob_paths":
                points = event.get("points", [])
                audit.require(isinstance(points, list) and len(points) >= 2, "path_without_interval", event=event_id)
            else:
                points = [event.get("start"), event.get("end")]
            for point in points:
                check_point(point, event_id)
            if all(isinstance(point, dict) and finite(point.get("quarter_beat")) for point in points):
                audit.require(all(a["quarter_beat"] < z["quarter_beat"] for a, z in zip(points, points[1:])), "nonpositive_or_nonmonotonic_interval", event=event_id)
        if "summary" in chart:
            audit.require(chart["summary"].get(kind) == len(events), "chart_summary_count_mismatch", field=kind)
        if "summary" in validation:
            audit.require(validation["summary"].get(kind) == len(events), "validation_summary_count_mismatch", field=kind)
    audit.require(not validation.get("structural_errors"), "recorded_structural_errors")
    chip_check = validation.get("chip_count_matches_source", validation.get("source_chip_count_matches", validation.get("buttons", {}).get("chip_count_matches_source")))
    audit.require(chip_check is True, "source_chip_count_check_missing_or_failed")
    chip_count = song.get("source_reported_counts", {}).get("chip_count")
    audit.require(type(chip_count) is int and len(chart.get("chips", [])) == chip_count, "source_chip_count_mismatch", source=chip_count, observed=len(chart.get("chips", [])))
    recorded_source_count = validation.get("source_chip_count", validation.get("buttons", {}).get("source_chip_count"))
    if recorded_source_count is not None:
        audit.require(recorded_source_count == chip_count, "validation_source_count_mismatch")
    # The source hold_count/tsumami_count are chain contributions, not object counts.
    for kind in ("chips", "holds"):
        detail = validation.get("button_evidence", {}).get(kind, {})
        if detail:
            audit.require(detail.get("independent_template_runs") == detail.get("band_scan_runs") and type(detail.get("band_scan_runs")) is int, "independent_button_scan_mismatch", field=kind)
            audit.require(detail.get("missing_from_band_scan") == [] and detail.get("extra_in_band_scan") == [], "button_scan_residual", field=kind)
            pixel = detail.get("pixel_audit", {})
            audit.require(pixel.get("unassigned_pixel_count") == 0 and pixel.get("qualified_pixels") == pixel.get("assigned_pixels"), "button_pixel_residual", field=kind)
        else:
            # The older continuous-strip extractor retained per-pixel coverage
            # and raw sprite bboxes, but no independent template-scan report.
            # Verify its actual evidence explicitly instead of inventing one.
            pixel = validation.get("pixel_audit", {}).get(kind[:-1], {})
            audit.require(pixel.get("unassigned_pixels") == 0 and type(pixel.get("qualified_pixels")) is int and pixel.get("qualified_pixels") == pixel.get("assigned_pixels"), "legacy_button_pixel_residual", field=kind)
    knobs = validation.get("knobs", validation.get("knob_checks", validation.get("knob_validation", {})))
    for field in ("unrepresented_source_rows", "unresolved_slam_directions"):
        audit.require(knobs.get(field) == 0, "knob_validation_residual", field=field)
    rows = metrics.get("per_measure", [])
    audit.require(isinstance(rows, list) and [r.get("measure") for r in rows] == list(measure_map), "metrics_measure_partition_mismatch")
    for field, kind in (("chip_count", "chips"), ("hold_start_count", "holds"), ("slam_count", "slams")):
        try:
            actual = sum(row[field] for row in rows)
        except (KeyError, TypeError):
            actual = None
        audit.require(actual == len(chart.get(kind, [])), "metrics_count_mismatch", field=field)
    audit.require(metrics.get("totals", {}).get("button_starts") == len(chart.get("chips", [])) + len(chart.get("holds", [])), "metrics_button_starts_mismatch")


def validate_success(row: dict[str, Any], paths: dict[str, Path], marker: dict[str, Any], verify_sources: bool, deep: bool = False) -> dict[str, Any]:
    audit = Audit()
    result: dict[str, Any] = {"chart_key": row["chart_key"], "shard": row["shard"], "integer_level": row["integer_level"], "recorded_status": "success"}
    try:
        actual_hash = digest(paths["chart_json"])
        audit.require(marker.get("chart_sha256") == actual_hash, "success_hash_mismatch", expected=marker.get("chart_sha256"), actual=actual_hash)
        for field in ("validation_json", "metrics_json"):
            hash_field = field.replace("_json", "_sha256")
            if hash_field in marker:
                audit.require(marker[hash_field] == digest(paths[field]), "success_hash_mismatch", field=field)
        for field in ("chart_key", "source_url"):
            if field in marker:
                audit.require(marker[field] == row[field], "status_identity_mismatch", field=field)
        chart = read_json(paths["chart_json"])
        metrics = read_json(paths["metrics_json"])
        validation = read_json(paths["validation_json"])
        song = read_json(paths["sample_dir"] / "song.json")
        manifest_chip_count = row.get("source_reported_counts", {}).get("chip_count")
        source_chip_count = song.get("source_reported_counts", {}).get("chip_count", manifest_chip_count)
        if manifest_chip_count is not None:
            audit.require(source_chip_count == manifest_chip_count, "song_manifest_source_count_mismatch")
        song = {**song, "source_reported_counts": {**song.get("source_reported_counts", {}), "chip_count": source_chip_count}}
        button_validation_path = paths["chart_json"].parent / "buttons-validation.json"
        if button_validation_path.exists():
            buttons = read_json(button_validation_path)
            validation = {**validation, "button_evidence": buttons}
            result["button_evidence"] = "independent_template_scan_and_pixel_audit"
        else:
            buttons = None
            raw_buttons = read_json(paths["chart_json"].parent / "raw-buttons-full.json")
            for kind in ("chips", "holds"):
                raw_counts = Counter((item.get("lane"), tuple(item.get("source_bbox", []))) for item in raw_buttons if item.get("kind") == kind[:-1])
                chart_counts = Counter((item.get("lane"), tuple(item.get("source_bbox", []))) for item in chart[kind])
                audit.require(raw_counts == chart_counts, "legacy_raw_button_evidence_mismatch", field=kind)
            result["button_evidence"] = "legacy_raw_sprite_bboxes_and_pixel_audit_no_template_scan_report"
        audit.require(chart.get("source_url", "").rstrip("/") == row["source_url"].rstrip("/"), "chart_source_identity_mismatch")
        audit.require(chart.get("difficulty") == row["difficulty"], "chart_difficulty_mismatch")
        audit.require(math.floor(float(chart["displayed_level"])) == row["integer_level"], "chart_level_mismatch")
        validate_chart(chart, metrics, validation, song, audit, deep)
        if buttons is not None:
            for kind in ("chips", "holds"):
                audit.require(buttons.get(kind + "_saved") == len(chart[kind]), "saved_button_count_mismatch", field=kind)
            audit.require(buttons.get("excluded_source_runs_without_owned_event_match") == [], "unresolved_excluded_button_source")
            audit.require(buttons.get("hold_source_spans_saved") == sum(len(hold.get("source_spans", [])) for hold in chart["holds"]), "hold_source_span_count_mismatch")
        if verify_sources:
            sources = chart.get("provenance", {}).get("source_files", [])
            audit.require(isinstance(sources, list) and len(sources) >= 8, "missing_source_provenance")
            for source in sources:
                # Provenance paths normally contain ../source; sample is the boundary.
                source_path = (paths["chart_json"].parent / source["path"]).resolve()
                if not audit.require(source_path.is_relative_to(paths["sample_dir"]), "source_outside_sample"):
                    continue
                audit.require(digest(source_path) == source.get("sha256"), "source_hash_mismatch", path=source["path"])
        result["counts"] = {kind: len(chart[kind]) for kind in KINDS}
        result["chart_sha256"] = actual_hash
    except Exception as exc:
        audit.error("unreadable_or_invalid_evidence", exception=type(exc).__name__, message=str(exc))
    result.update({"verification_status": "verified" if audit.error_count == 0 else "invalid_success", "error_count": audit.error_count, "errors": audit.errors})
    return result


def verify(manifest_path: Path, output: Path, require_complete: bool = False, shard: int | None = None, verify_sources: bool = False, deep: bool = False) -> dict[str, Any]:
    manifest = read_json(manifest_path)
    manifest_audit, path_map = validate_manifest(manifest)
    records: list[dict[str, Any]] = []
    for row in manifest.get("charts", []):
        if not isinstance(row, dict) or (shard is not None and row.get("shard") != shard):
            continue
        key = row.get("chart_key")
        record = {"chart_key": key, "shard": row.get("shard"), "integer_level": row.get("integer_level")}
        if key not in path_map:
            record.update({"recorded_status": "unknown", "verification_status": "manifest_error"})
        else:
            try:
                marker = read_json(path_map[key]["status_json"])
            except FileNotFoundError:
                record.update({"recorded_status": "not_started", "verification_status": "incomplete"})
            except Exception as exc:
                record.update({"recorded_status": "unreadable", "verification_status": "invalid_status", "error": str(exc)})
            else:
                if marker.get("status") == "success":
                    record = validate_success(row, path_map[key], marker, verify_sources, deep)
                else:
                    record.update({"recorded_status": marker.get("status", "missing"), "verification_status": "incomplete"})
                    for field in ("error", "stage", "updated_at_kst", "attempt"):
                        if field in marker:
                            record[field] = marker[field]
        records.append(record)
    counts = Counter(record["verification_status"] for record in records)
    verified = counts["verified"]
    invalid = sum(counts[state] for state in ("invalid_success", "invalid_status", "manifest_error"))
    complete = not manifest_audit.error_count and verified == len(records) and bool(records)
    result = {"schema_version": "1.0.0", "verified_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(), "manifest": str(manifest_path.relative_to(PROJECT)).replace("\\", "/"), "manifest_sha256": digest(manifest_path), "scope": {"shard": shard, "source_hashes_checked": verify_sources, "deep": deep, "event_time_checks": "all_events" if deep else "first_event_of_each_kind"}, "manifest_error_count": manifest_audit.error_count, "manifest_errors": manifest_audit.errors, "summary": {"selected": len(records), "verified": verified, "invalid": invalid, "incomplete": len(records) - verified - invalid, "by_verification_status": dict(counts), "by_recorded_status": dict(Counter(record["recorded_status"] for record in records)), "by_shard": dict(Counter(str(record["shard"]) for record in records)), "by_integer_level": dict(Counter(str(record["integer_level"]) for record in records)), "complete": complete}, "human_review_completed": False, "difficulty_prediction_validated": False, "limitations": ["Successful automatic transcription remains pending human review.", "Source hold_count and tsumami_count are chain contributions and are not compared to stored physical object counts.", "This snapshot may become outdated while workers continue; no chart or status files are changed."], "charts": records}
    result["exit_code"] = 1 if manifest_audit.error_count or invalid else 2 if require_complete and not complete else 0
    atomic_json(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="corpus/manifest.json")
    parser.add_argument("--output", default="corpus/verification.json")
    parser.add_argument("--shard", type=int, choices=(0, 1, 2))
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--verify-source-hashes", action="store_true")
    parser.add_argument("--deep", action="store_true", help="Validate every event point, ID and interval; default checks the first event of each kind.")
    args = parser.parse_args()
    result = verify(safe_path(args.manifest), safe_path(args.output), args.require_complete, args.shard, args.verify_source_hashes, args.deep)
    print(json.dumps({"summary": result["summary"], "manifest_error_count": result["manifest_error_count"], "output": args.output}, ensure_ascii=True), flush=True)
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
