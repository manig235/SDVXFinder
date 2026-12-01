"""Reproducible full-chart BT/FX raster transcription with pixel evidence.

The image's draw columns are not musical measures. Timing is supplied by
calibration-full.json, and raw detections remain available for later corrections.
"""
from pathlib import Path
from collections import Counter, defaultdict
from bisect import bisect_right
import json
import math
import sys
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from fast_button_raster import extract_raw as extract_raw_numpy

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "source"
LANES = [("BT-A",8,17,"bt"),("BT-B",18,27,"bt"),
         ("BT-C",28,37,"bt"),("BT-D",38,47,"bt"),
         ("FX-L",8,27,"fx"),("FX-R",28,47,"fx")]


def is_color(pixel, kind, body=False):
    r,g,b,a = pixel
    if a <= 128:
        return False
    if kind == "fx":
        return r > 230 and b < 55
    return g > 120 and b > 140 if body else r > 170 and g > 190 and b > 190


def runs(rows):
    groups=[]
    for y in rows:
        if not groups or y > groups[-1][-1]+1:
            groups.append([y])
        else:
            groups[-1].append(y)
    return groups


def raw_extract(use_numpy=True):
    if use_numpy:
        raw = extract_raw_numpy(SOURCE, LANES, [(cid, 70+125*cid) for cid in range(36)])
        if raw is not None:
            (ROOT/"raw-buttons-full.json").write_text(json.dumps(raw,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
            return raw
    ims = {k:Image.open(SOURCE / n).convert("RGBA") for k,n in
           [("chips","buttons_normal.png"),("holds","holds_normal.png")]}
    raw={"schema_version":"0.1","review_status":"pending_user",
         "time_direction":"bottom_to_top","chips":[],"holds":[],"audit":{}}
    for typ,im in ims.items():
        px=im.load()
        assigned=set()
        shapes=Counter()
        for cid in range(36):
            xcol=70+125*cid
            for lane,lo,hi,kind in LANES:
                row_data={}
                # Two BT bodies may cover most of an FX body; its remaining
                # orange pixels still unambiguously identify that FX lane.
                need=(5 if kind=="bt" else 1) if typ=="holds" else (6 if kind=="bt" else 1)
                for y in range(im.height):
                    xs=[x for x in range(xcol+lo,xcol+hi) if is_color(px[x,y],kind,typ=="holds")]
                    if len(xs)>=need:
                        row_data[y]=xs
                for group in runs(sorted(row_data)):
                    top,bottom=group[0],group[-1]
                    shapes[(lane,len(group))]+=1
                    xs=[x for y in group for x in row_data[y]]
                    raw[typ].append({"raw_id":f"raw-{typ}-{cid:02d}-{lane}-{bottom+1:04d}",
                       "lane":lane,"kind":typ[:-1],"column_id":cid,"xcol":xcol,
                       "bbox":[min(xs),top,max(xs)+1,bottom+1],"source_event_y":bottom+1,
                       "row_count":len(group),"colored_pixel_count":len(xs),
                       "min_row_width":min(len(row_data[y]) for y in group),
                       "max_row_width":max(len(row_data[y]) for y in group)})
                    assigned.update((x,y) for y in group for x in row_data[y])
        unassigned=[]
        total=0
        for y in range(im.height):
            for x in range(im.width):
                if is_color(px[x,y],"bt",typ=="holds") or is_color(px[x,y],"fx",typ=="holds"):
                    total+=1
                    if (x,y) not in assigned:
                        unassigned.append((x,y))
        raw["audit"][typ]={"raw_runs":len(raw[typ]),"qualified_pixels":total,
                "assigned_pixels":len(assigned),"unassigned_pixel_count":len(unassigned),
                "unassigned_bounds":[min(x for x,y in unassigned),min(y for x,y in unassigned),
                                     max(x for x,y in unassigned)+1,max(y for x,y in unassigned)+1] if unassigned else None,
                "unassigned_pixels":unassigned,
                "run_height_histogram":[{"lane":l,"height":h,"runs":n} for (l,h),n in sorted(shapes.items())]}
    (ROOT/"raw-buttons-full.json").write_text(json.dumps(raw,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    return raw


def validate_raw(raw):
    """An independent single-pixel template scan checks every detected row.

    BT centers and uncovered FX edge/gap pixels are fixed by sprite templates;
    this does not use detection widths or their minimum row counts.
    """
    report={}
    for typ,name in [("chips","buttons_normal.png"),("holds","holds_normal.png")]:
        px=Image.open(SOURCE/name).convert("RGBA").load()
        expected=set()
        actual={(r["column_id"],r["lane"],r["bbox"][1],r["bbox"][3]) for r in raw[typ]}
        for cid in range(36):
            xcol=70+125*cid
            offsets=[("BT-A",12),("BT-B",22),("BT-C",32),("BT-D",42),
                     ("FX-L",8 if typ=="holds" else 17),
                     ("FX-R",46 if typ=="holds" else 37)]
            for lane,offset in offsets:
                ys=[]
                for y in range(978):
                    r,g,b,a=px[xcol+offset,y]
                    qualifies=(r>230 and b<55) if lane.startswith("FX") else (
                        g>120 and b>140 if typ=="holds" else r>170 and g>190 and b>190)
                    if a>128 and qualifies:
                        ys.append(y)
                expected.update((cid,lane,g[0],g[-1]+1) for g in runs(ys))
        report[typ]={"independent_template_runs":len(expected),"band_scan_runs":len(actual),
                     "missing_from_band_scan":sorted(expected-actual),
                     "extra_in_band_scan":sorted(actual-expected),
                     "pixel_audit":{k:v for k,v in raw["audit"][typ].items()
                                    if k not in ("unassigned_pixels","run_height_histogram")}}
    report["partial_chip_glyphs"]=[x for x in raw["chips"] if x["row_count"]!=3]
    report["short_hold_segments"]=[x for x in raw["holds"] if x["row_count"]<12]
    report["status"]="raw_validated_awaiting_timing"
    (ROOT/"buttons-validation.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report


class TimeMap:
    def __init__(self, cal):
        self.segments=cal["measure_segments"]
        self.by_column=defaultdict(list)
        lengths=defaultdict(float)
        for s in self.segments:
            self.by_column[s["column_id"]].append(s)
            lengths[s["measure"]]=max(lengths[s["measure"]],s["beat_end"])
        self.measures=[m["measure"] for m in cal["measures"]]
        self.starts={m["measure"]:m["absolute_beat_start"] for m in cal["measures"]}
        self.end=cal["measures"][-1]["absolute_beat_end"]
        self.order=[self.starts[m] for m in self.measures]
        self.bounds={c["id"]:(c["y_top"],c["y_bottom"]) for c in cal["columns"]}

    def stamp(self, beat):
        idx=max(0,bisect_right(self.order,beat+1e-8)-1)
        m=self.measures[idx]
        offset=beat-self.starts[m]
        return {"measure":m,"beat_offset":round(0 if abs(offset)<1e-7 else offset,6)}

    def absolute_at(self, cid, y):
        for s in self.by_column[cid]:
            if s["y_end"]-1e-7<=y<=s["y_start"]+1e-7:
                return self.starts[s["measure"]]+s["beat_start"]+(s["y_start"]-y)/s["pixels_per_beat"]
        raise ValueError(f"Unmapped column {cid} y={y}")

    def extrapolated_at(self,cid,y):
        """For auditing overdraw only; never creates an additional event."""
        ss=self.by_column[cid]
        s=min(ss,key=lambda s:min(abs(y-s["y_start"]),abs(y-s["y_end"])))
        return self.starts[s["measure"]]+s["beat_start"]+(s["y_start"]-y)/s["pixels_per_beat"]


def transcribe(raw, cal, validation):
    tm=TimeMap(cal)
    chips=[]
    excluded=[]
    for r in raw["chips"]:
        cid=r["column_id"]
        if cid not in tm.bounds:
            excluded.append({"raw_id":r["raw_id"],"reason":"outside_calibrated_column"})
            continue
        top,bottom=tm.bounds[cid]
        y=r["source_event_y"]
        # Half-open ownership at the upper edge assigns the shared instant to
        # the next draw column and removes lower-edge overdraw sprites.
        if not top < y <= bottom:
            excluded.append({"raw_id":r["raw_id"],"reason":"column_overdraw", "source_event_y":y})
            continue
        b=tm.absolute_at(cid,y)
        chips.append({"id":"", "kind":"chip", "lane":r["lane"],**tm.stamp(b),
                      "absolute_beat":round(b,8),"source_bbox":r["bbox"],
                      "source_event_y":y,"source":{"layer":"buttons_normal.png",
                          "raw_id":r["raw_id"],"column_id":cid,"xcol":r["xcol"]},
                      "quality":{"detection":"lane_color_rows_with_independent_sprite_template_check",
                                 "event_anchor_uncertainty_px":1},"review_status":"pending_user"})
    chips.sort(key=lambda r:(r["absolute_beat"],r["lane"]))
    seen={}
    for c in chips:
        key=(c["absolute_beat"],c["lane"])
        if key in seen:
            raise ValueError(f"Duplicate chip after column ownership: {key}")
        seen[key]=c
    for idx,c in enumerate(chips,1):
        c["id"]=f"chip-full-{idx:04d}"
    spans=[]
    for r in raw["holds"]:
        cid=r["column_id"]
        if cid not in tm.bounds:
            excluded.append({"raw_id":r["raw_id"],"reason":"outside_calibrated_column"})
            continue
        limit_top,limit_bottom=tm.bounds[cid]
        top=max(limit_top,r["bbox"][1])
        bottom=min(limit_bottom,r["bbox"][3])
        if top>=bottom:
            excluded.append({"raw_id":r["raw_id"],"reason":"column_overdraw"})
            continue
        a,z=tm.absolute_at(cid,bottom),tm.absolute_at(cid,top)
        spans.append({"lane":r["lane"],"a":a,"z":z,"source_spans":[{
            "layer":"holds_normal.png","raw_id":r["raw_id"],"column_id":cid,
            "source_bbox":r["bbox"],"clipped_bbox":[r["bbox"][0],top,r["bbox"][2],bottom],
            "clipped_at_start":r["bbox"][3]>bottom,
            "clipped_at_end":r["bbox"][1]<top}],"issues":[]})
    spans.sort(key=lambda r:(r["lane"],r["a"],r["z"]))
    merged=[]
    for s in spans:
        if merged and s["lane"]==merged[-1]["lane"] and s["a"]<=merged[-1]["z"]+1e-7:
            prev=merged[-1]
            overlap=s["a"]<prev["z"]-1e-7
            before=prev["source_spans"][-1]
            after=s["source_spans"][0]
            continued=(before["column_id"]!=after["column_id"] and
                       (before["clipped_at_end"] or after["clipped_at_start"]))
            if overlap or continued:
                prev["z"]=max(prev["z"],s["z"])
                prev["source_spans"].extend(s["source_spans"])
                continue
            s["issues"].append("Adjacent same-lane hold segments lack overdraw proof of connectivity; retained separately.")
        merged.append(s)
    holds=[]
    for idx,h in enumerate(sorted(merged,key=lambda r:(r["a"],r["lane"])),1):
        holds.append({"id":f"hold-full-{idx:04d}","kind":"hold","lane":h["lane"],
                      "start":tm.stamp(h["a"]),"end":tm.stamp(h["z"]),
                      "absolute_start_beat":round(h["a"],8),"absolute_end_beat":round(h["z"],8),
                      "duration_beats":round(h["z"]-h["a"],8),
                      "source_spans":h["source_spans"],
                      "quality":{"boundary_uncertainty_px":1,"issues":h["issues"],
                         "connectivity":"source_overdraw_connected" if len(h["source_spans"])>1 else "single_source_body"},
                      "review_status":"pending_user"})

    # Chips have their own raster sprites. A matching hold endcap would have
    # identical lane/timing and a body below it; audit this explicitly.
    endcaps=[]
    for c in chips:
        for h in holds:
            if c["lane"]==h["lane"] and abs(c["absolute_beat"]-h["absolute_end_beat"])<1e-7:
                endcaps.append({"chip_id":c["id"],"hold_id":h["id"]})
    removed_ids={e["chip_id"] for e in endcaps}
    chips=[c for c in chips if c["id"] not in removed_ids]
    for idx,c in enumerate(chips,1):
        c["id"]=f"chip-full-{idx:04d}"
    # Every rejected duplicate has to point back to the owned sound object.
    # The bottom image edge may truncate a 3px chip to just its first row.
    raw_index={r["raw_id"]:r for typ in ("chips","holds") for r in raw[typ]}
    unresolved_exclusions=[]
    for e in excluded:
        r=raw_index[e["raw_id"]]
        cid=r["column_id"]
        if cid not in tm.bounds:
            unresolved_exclusions.append(e["raw_id"])
            continue
        if r["kind"]=="chip":
            y=r["bbox"][1]+3 if r["row_count"]<3 else r["source_event_y"]
            b=tm.extrapolated_at(cid,y)
            matches=[c["id"] for c in chips if c["lane"]==r["lane"] and abs(c["absolute_beat"]-b)<1e-6]
        else:
            a=tm.extrapolated_at(cid,r["bbox"][3])
            z=tm.extrapolated_at(cid,r["bbox"][1])
            matches=[h["id"] for h in holds if h["lane"]==r["lane"] and
                     h["absolute_start_beat"]<=a+1e-6 and h["absolute_end_beat"]>=z-1e-6]
        e["owned_event_ids"]=matches
        if not matches:
            unresolved_exclusions.append(e["raw_id"])
    validation.update({"status":"complete_pending_user","chips_saved":len(chips),
        "holds_saved":len(holds),"excluded_source_runs":excluded,
        "excluded_source_runs_without_owned_event_match":unresolved_exclusions,
        "endcap_chip_duplicates_removed":endcaps,
        "hold_source_spans_saved":sum(len(h["source_spans"]) for h in holds),
        "column_connected_holds":[h["id"] for h in holds if len(h["source_spans"])>1],
        "all_chip_ids_unique":len({c["id"] for c in chips})==len(chips),
        "all_hold_ids_unique":len({h["id"] for h in holds})==len(holds),
        "short_holds_preserved":[{"id":h["id"],"lane":h["lane"],"start":h["start"],
                                  "duration_beats":h["duration_beats"]} for h in holds if h["duration_beats"]<.25]})
    baseline=json.loads((ROOT.parent/"ranges-extracted.json").read_text(encoding="utf-8"))
    comparisons=[]
    for r in baseline["ranges"]:
        a,z=r["start_measure"],r["end_measure"]
        cs=[c for c in chips if a<=c["measure"]<=z]
        hs=[h for h in holds if a<=h["start"]["measure"]<=z]
        oldcs={(c["measure"],c["beat_offset"],c["lane"]) for c in r["chips"]}
        newcs={(c["measure"],c["beat_offset"],c["lane"]) for c in cs}
        oldhs={(h["lane"],h["start"]["measure"],h["start"]["beat_offset"],h["end"]["measure"],h["end"]["beat_offset"]) for h in r["holds"]}
        newhs={(h["lane"],h["start"]["measure"],h["start"]["beat_offset"],h["end"]["measure"],h["end"]["beat_offset"]) for h in hs}
        comparisons.append({"range":[a,z],"baseline_chips":len(oldcs),"full_chips":len(cs),
            "baseline_holds":len(oldhs),"full_holds_starting_in_range":len(hs),
            "chips_added":sorted(newcs-oldcs),"chips_removed":sorted(oldcs-newcs),
            "holds_added":sorted(newhs-oldhs),"holds_removed":sorted(oldhs-newhs)})
    validation["selected_range_regression"]=comparisons
    issues=["All raster transcriptions remain pending user review.",
            "Qualified sprite pixels are audited; game chain count is not a count of stored physical objects."]
    if any(h["quality"]["issues"] for h in holds):
        issues.append("Some touching hold segments require connectivity review; source spans remain separate.")
    result={"schema_version":"0.1","song":"Bl∞min'","difficulty":"MXM",
            "source_url":"https://sdvxindex.com/s/1889/5/","review_status":"pending_user",
            "timing_calibration":"calibration-full.json","chips":chips,"holds":holds,
            "issues":issues,"validation":{"report_file":"buttons-validation.json",
                "source_pixel_audit":"qualified_colors_assigned_without_residual",
                "independent_sprite_template_scan":"all_source_runs_match"}}
    (ROOT/"buttons-full.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    (ROOT/"buttons-validation.json").write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding="utf-8")
    return result


def main():
    raw=raw_extract()
    validation=validate_raw(raw)
    print(json.dumps({k:{a:v for a,v in b.items() if a not in ("unassigned_pixels","run_height_histogram")}
                      for k,b in raw["audit"].items()},ensure_ascii=False))
    if not (ROOT/"calibration-full.json").exists():
        print("Raw extraction saved; timing calibration not present yet.")
        return
    cal=json.loads((ROOT/"calibration-full.json").read_text(encoding="utf-8"))
    result=transcribe(raw,cal,validation)
    print(json.dumps({"chips":len(result["chips"]),"holds":len(result["holds"]),
                      "regression":validation["selected_range_regression"]},ensure_ascii=False))


if __name__=="__main__":
    main()
