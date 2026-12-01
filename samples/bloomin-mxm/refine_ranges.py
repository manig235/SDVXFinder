"""Review the first-pass knob output using complete source columns.

Horizontal ribbons define instantaneous slams, including short isolated ones.
Trace gaps caused by ribbon thickness are attached to the event time. Geometry
is retained separately from directional movement events and active connections.
All output remains pending the user's review; these are calibrated image rules.
"""
from collections import defaultdict
from pathlib import Path
from statistics import median
import json
import math
from PIL import Image

ROOT=Path(__file__).parent
COLUMNS={35:1320,39:1445,55:1945,59:2070,91:3195,95:3320,99:3445,116:3945,120:4070}


def time_at(y,anchor):
    b=(972-y)/48
    return {"measure":anchor+math.floor((b+1e-8)/4),"beat_offset":round(b%4,6)}


def snap(x):
    nearest=round(x*16)/16
    return nearest if abs(x-nearest)*46<=1.25 else round(x,6)


def runs(px,y,xcol):
    xs=[x for x in range(xcol-24,xcol+82) if px[x,y][3]>80]
    out=[]
    for x in xs:
        if not out or x>out[-1][-1]+1:out.append([x])
        else:out[-1].append(x)
    return [(a[0],a[-1]+1) for a in out]


def rdp(points,tolerance=1.2/46):
    if len(points)<3:return points
    a,z=points[0],points[-1]
    errors=[abs(p[1]-(a[1]+(z[1]-a[1])*(p[0]-a[0])/(z[0]-a[0]))) for p in points[1:-1]]
    error=max(errors,default=0)
    if error<=tolerance:return [a,z]
    i=errors.index(error)+1
    return rdp(points[:i+1],tolerance)[:-1]+rdp(points[i:],tolerance)


def extract_column(im,knob,anchor,xcol):
    px=im.load(); rows={y:runs(px,y,xcol) for y in range(12,978)}
    # A horizontal ribbon has the same broad span on several adjacent rows.
    ribbons=[]
    for threshold in (18,13):
        flat=[(y,lo,hi) for y,spans in rows.items() for lo,hi in spans if hi-lo>=threshold]
        groups=[]
        for item in flat:
            if groups and item[0]==groups[-1][-1][0]+1:groups[-1].append(item)
            else:groups.append([item])
        for g in groups:
            lo=max(p[1] for p in g);hi=min(p[2] for p in g)
            if not 3<=len(g)<=8 or hi-lo<threshold:continue
            if threshold==13 and (max(p[1] for p in g)-min(p[1] for p in g)>2 or max(p[2] for p in g)-min(p[2] for p in g)>2):continue
            if any(abs(r['y1']-g[-1][0]-1)<=2 for r in ribbons):continue
            ribbons.append({"y0":g[0][0],"y1":g[-1][0]+1,"x0":g[-1][1],"x1":g[-1][2]})
    narrow={}
    for y,spans in rows.items():
        candidates=[(lo,hi) for lo,hi in spans if 6<=hi-lo<=14]
        if candidates:
            lo,hi=min(candidates,key=lambda p:abs((p[0]+p[1]-1)/2-(xcol+27)))
            narrow[y]=((lo+hi-1)/2-(xcol+4))/46
    slams=[]
    for ribbon in ribbons:
        lo=snap((ribbon["x0"]+4-(xcol+4))/46)
        hi=snap((ribbon["x1"]-5-(xcol+4))/46)
        if hi<=lo:continue
        past=[narrow[y] for y in range(ribbon["y1"],min(978,ribbon["y1"]+9)) if y in narrow]
        future=[narrow[y] for y in range(max(12,ribbon["y0"]-9),ribbon["y0"]) if y in narrow]
        pre=median(past[:3]) if past else None;post=median(future[-3:]) if future else None
        # The destination tail immediately above the ribbon belongs to this
        # slam. A prior isolated slam can leave an unrelated nearby tail.
        score_right=abs(post-hi) if post is not None else abs(pre-lo) if pre is not None else 0
        score_left=abs(post-lo) if post is not None else abs(pre-hi) if pre is not None else 0
        direction="right" if score_right<score_left else "left"
        p0,p1=(lo,hi) if direction=="right" else (hi,lo)
        slams.append({"kind":"slam","knob":knob,**time_at(ribbon["y1"],anchor),
                      "from_position":p0,"to_position":p1,"direction":direction,
                      "source_bbox":[ribbon["x0"],ribbon["y0"],ribbon["x1"],ribbon["y1"]],
                      "extraction":"flat_ribbon_extents_and_adjacent_trace", "event_y":ribbon["y1"],
                      "quality":{"time_uncertainty_px":1,"position_uncertainty_px":1.25,
                                 "direction_evidence":"before_and_after" if past and future else "one_adjacent_trace" if past or future else "unresolved"},
                      "review_status":"pending_user"})
    excluded={y for r in ribbons for y in range(r["y0"],r["y1"])}
    # Narrow decorative tails directly following isolated slams are under 1/4
    # beat long. They do not imply a held knob or timed movement.
    groups=[]
    for y,p in sorted(narrow.items(),reverse=True):
        if y in excluded:continue
        if not groups or groups[-1][-1][0]-y>2 or abs(p-groups[-1][-1][1])>.3:groups.append([])
        groups[-1].append((y,p))
    paths=[]
    for group in groups:
        if len(group)<2:continue
        ys=[p[0] for p in group];ps=[p[1] for p in group]
        if max(ys)-min(ys)<13 and max(ps)-min(ps)<.04:continue
        points=[((972-(y+.5))/48,p) for y,p in group]
        # Fill the gap occupied by the drawn ribbon with its instantaneous
        # destination; the graphic thickness has no musical duration.
        preceding=[s for s in slams if 0<=s["event_y"]-(max(ys)+1)<=9]
        following=[s for s in slams if 0<=min(ys)-s["event_y"]<=2]
        if preceding:
            s=min(preceding,key=lambda s:s["event_y"]-max(ys));points.insert(0,((972-s["event_y"])/48,s["to_position"]))
        else:points[0]=((972-(max(ys)+1))/48,snap(points[0][1]))
        if following:
            s=min(following,key=lambda s:min(ys)-s["event_y"]);points.append(((972-s["event_y"])/48,s["from_position"]))
        else:points[-1]=((972-min(ys))/48,snap(points[-1][1]))
        # Rounding jitter cannot create a change of movement direction.
        reduced=rdp(points)
        if max(ps)-min(ps)<.04:
            pos=snap(median(ps));reduced=[(points[0][0],pos),(points[-1][0],pos)]
        # Musical corners close to a quarter-beat line are inferred on that
        # line; the unsnapped per-row evidence remains in ranges-traces.json.
        calibrated=[]
        for b,p in reduced:
            q=round(b*4)/4
            if abs(b-q)*48<=2:b=q
            calibrated.append((b,snap(p)))
        control=[{"measure":anchor+math.floor((b+1e-8)/4),"beat_offset":round(b%4,6),"position":round(p,6)} for b,p in calibrated]
        paths.append({"knob":knob,"shape":"stationary" if max(ps)-min(ps)<.04 else "polyline",
                      "direction":"stationary" if max(ps)-min(ps)<.04 else "variable",
                      "points":control,"review_status":"pending_user",
                      "quality":{"source_rows":len(group),"simplification_tolerance_px":1.2,"corner_time_uncertainty_px":2}})
    return paths,slams


def clip_path(path,low,high):
    points=[(p['measure']*4+p['beat_offset'],p['position']) for p in path['points']]
    if points[-1][0]<=low or points[0][0]>=high:return None
    result=[]
    for a,b in zip(points,points[1:]):
        if b[0]<low or a[0]>high:continue
        for t in (max(a[0],low),min(b[0],high)):
            if b[0]<=a[0]:continue
            pos=a[1]+(b[1]-a[1])*(t-a[0])/(b[0]-a[0])
            if not result or t>result[-1][0]+1e-7:result.append((t,pos))
    if len(result)<2:return None
    out=dict(path)
    out['points']=[{'measure':math.floor((b+1e-8)/4),'beat_offset':round(b%4,6),'position':round(p,6)} for b,p in result]
    return out


def main():
    data=json.loads((ROOT/"ranges-extracted.json").read_text(encoding="utf-8"))
    images={k:Image.open(ROOT/"source"/f"laser_{k}_normal.png").convert("RGBA") for k in ("left","right")}
    all_paths=[];all_slams=[]
    for anchor,xcol in COLUMNS.items():
        for knob,im in images.items():
            paths,slams=extract_column(im,knob,anchor,xcol)
            owner_end=anchor+(5 if anchor==99 else 4)
            all_paths.extend(q for p in paths if (q:=clip_path(p,anchor*4,owner_end*4)))
            all_slams.extend(s for s in slams if anchor<=s["measure"]<owner_end)
    for r in data["ranges"]:
        low=r["start_measure"]*4;high=(r["end_measure"]+1)*4
        for h in r['holds']:
            a=h['start']['measure']*4+h['start']['beat_offset'];b=h['end']['measure']*4+h['end']['beat_offset']
            h['quality']['issue']=None if low<=a<b<=high else 'continues_across_requested_range_boundary'
        for c in r['chips']:
            q=c['beat_offset']
            c['quality']['grid']='sixteenth' if abs(q*4-round(q*4))<1e-5 else 'triplet' if abs(q*3-round(q*3))<1e-5 else 'sixteenth_triplet' if abs(q*6-round(q*6))<1e-5 else 'image_grid'
        r["slams"]=[s for s in all_slams if low<=s["measure"]*4+s["beat_offset"]<high]
        r["knob_paths"]=[q for p in all_paths if (q:=clip_path(p,low,high))]
        r["issues"]=[]
        if r["start_measure"]==91:r["issues"].append({"measure":93,"message":"93마디: 레인 밖 이동과 방향 전환의 위치·순서 확인"})
        if r["start_measure"]==116:r["issues"].append({"measure":116,"message":"116~119마디: 짧은 직각의 방향·시점 확인"})
        r['slams'].sort(key=lambda s:(s['measure'],s['beat_offset'],s['knob']))
        r['knob_paths'].sort(key=lambda p:(p['points'][0]['measure'],p['points'][0]['beat_offset'],p['knob']))
        for i,s in enumerate(r["slams"]):s["id"]=f"slam-{r['start_measure']}-{i+1:03d}"
        # Store movement direction for each monotone piece, independently of
        # the geometry used to render a connected path.
        moves=[]
        for i,p in enumerate(r["knob_paths"]):
            p["id"]=f"connection-{r['start_measure']}-{i+1:03d}"
            for a,b in zip(p["points"],p["points"][1:]):
                if abs(b["position"]-a["position"])*46<.7:continue
                move={"knob":p["knob"],"kind":"move","start":a,"end":b,"direction":"right" if b["position"]>a["position"] else "left","review_status":"pending_user"}
                if moves and moves[-1]['knob']==move['knob'] and moves[-1]['direction']==move['direction'] and moves[-1]['end']==a:moves[-1]['end']=b
                else:moves.append(move)
        r["knob_moves"]=sorted(moves,key=lambda m:(m['start']['measure'],m['start']['beat_offset'],m['knob']))
        r["knob_connections"]=[{"id":p["id"],"knob":p["knob"],"start":p["points"][0],"end":p["points"][-1],"review_status":"pending_user"} for p in r["knob_paths"]]
        r["patterns"]=None;r["fingering"]=None
        print(json.dumps({"range":[r["start_measure"],r["end_measure"]],"chips":len(r["chips"]),"holds":len(r["holds"]),"slams":len(r["slams"]),"connections":len(r["knob_paths"]),"moves":len(moves)}))
    data["schema_version"]="0.4"
    data["notes"]=["Calibrated image conversion; all results pending user review.","Stationary geometry is retained for rendering and active connectivity; stationary movement events are omitted.","Knob movements store direction per monotone piece; ribbon thickness does not add musical time.","Positions outside 0..1 preserve extended knob geometry.","Motion corners within 2px of a quarter-beat line are inferred on that line; retain source traces for review."]
    (ROOT/"ranges-reviewed.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=="__main__":main()
