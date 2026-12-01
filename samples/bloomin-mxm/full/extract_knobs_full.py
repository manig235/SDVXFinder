"""Conservative full-chart raster knob transcription with retained evidence.

No fingering or difficulty conclusions are embedded here. All extracted events
remain pending user review. Stationary paths carry connectivity, not movement.
"""
from pathlib import Path
from collections import Counter, defaultdict
from statistics import median, linear_regression
import json
import math
from bisect import bisect_right
from PIL import Image, ImageDraw

ROOT = Path(__file__).parent
SOURCE = ROOT.parent / "source"
THRESHOLD = 80
TOLERANCE_PX = 1.2
MEASURE_STARTS = {}
MEASURE_ORDER = []
BEAT_ORDER = []


def score(t):
    return MEASURE_STARTS[t['measure']] + t['beat_offset']


def stamp(b):
    i = max(0, bisect_right(BEAT_ORDER, b + 1e-8)-1)
    m = MEASURE_ORDER[i]
    q = b - MEASURE_STARTS[m]
    if abs(q) < 1e-7: q = 0.0
    return {'measure': m, 'beat_offset': round(q, 6)}


def snap_position(p):
    q = round(p * 16) / 16
    return q if abs(q - p) * 46 <= .6 else round(p, 6)


def spans_at(px, y, xcol):
    xs = [x for x in range(max(0, xcol - 24), min(4570, xcol + 82)) if px[x, y][3] > THRESHOLD]
    spans = []
    for x in xs:
        if not spans or x != spans[-1][1]: spans.append([x, x + 1])
        else: spans[-1][1] = x + 1
    return spans


def rdp(points, tolerance=TOLERANCE_PX / 46):
    if len(points) < 3: return points
    a, z = points[0], points[-1]
    if z[0] <= a[0]: return [a, z]
    errors = [abs(p[1] - (a[1] + (z[1] - a[1]) * (p[0] - a[0]) / (z[0] - a[0]))) for p in points[1:-1]]
    error = max(errors, default=0)
    if error <= tolerance: return [a, z]
    i = errors.index(error) + 1
    return rdp(points[:i+1], tolerance)[:-1] + rdp(points[i:], tolerance)


def residual_px(raw, simplified):
    error = 0
    j = 0
    for t, p in raw:
        while j + 1 < len(simplified)-1 and simplified[j+1][0] < t: j += 1
        a, b = simplified[j:j+2]
        if b[0] <= a[0]: continue
        fit = a[1] + (b[1]-a[1])*(t-a[0])/(b[0]-a[0])
        error = max(error, abs(p-fit)*46)
    return error


def preserve_reversals(points):
    """Keep raw turning plateaus: an x-error bound does not bound turn time."""
    if len(points)<5:return rdp(points),[]
    xs=[median(p[1] for p in points[max(0,i-2):min(len(points),i+3)]) for i in range(len(points))]
    direction=0;peak=0;value=xs[0];indices=[];evidence=[]
    for i,x in enumerate(xs[1:],1):
        if direction==0:
            if abs(x-value)*46>=2:
                direction=1 if x>value else -1;peak=i;value=x
        elif (direction>0 and x>=value) or (direction<0 and x<=value):
            peak=i;value=x
        elif (value-x)*direction*46>=2:
            first=peak
            while first>0 and abs(xs[first-1]-value)*46<=.25:first-=1
            node=(first+peak)//2
            if 0<node<len(points)-1:
                indices.append(node)
                evidence.append({'time':stamp(points[node][0]),'plateau_start':stamp(points[first][0]),
                                 'plateau_end':stamp(points[peak][0]),'position':points[node][1],
                                 'time_uncertainty_source_rows':(peak-first)/2+1,
                                 'basis':'median_center_trace_extremum_plateau_prominence_2px'})
            direction=-direction;peak=i;value=x
    result=[];bounds=[0]+sorted(set(indices))+[len(points)-1]
    for a,b in zip(bounds,bounds[1:]):
        part=rdp(points[a:b+1]);result.extend(part if not result else part[1:])
    return result,evidence


def continuation_fit(group,slam,endpoint_tolerance=.75):
    """Use the interior slope to undo the slam band's overlapping end cap.

    This model applies only when a straight interior fit extrapolates back to
    the independently detected slam destination within .75 source pixels.
    """
    if len(group)<14:return None
    interior=group[6:min(len(group)-3,30)]
    if len(interior)<8 or (max(v[1] for v in interior)-min(v[1] for v in interior))*46<2:return None
    slope,intercept=linear_regression([v[0]+.5 for v in interior],[v[1] for v in interior])
    residual=max(abs(v[1]-(slope*(v[0]+.5)+intercept))*46 for v in interior)
    endpoint_error=abs(slope*slam['event_y']+intercept-slam['to_position'])*46
    if residual>1.2 or endpoint_error>endpoint_tolerance:return None
    return {'slope_position_per_pixel_y':slope,'through_y':interior[-1][0],
            'fit_residual_px':residual,'extrapolated_endpoint_error_px':endpoint_error,
            'basis':'straight_interior_trace_extrapolated_to_slam_time'}


class Mapper:
    def __init__(self, calibration):
        global MEASURE_STARTS, MEASURE_ORDER, BEAT_ORDER
        self.columns = calibration['columns']
        self.segments = calibration['measure_segments']
        lengths = defaultdict(float)
        for s in self.segments: lengths[s['measure']] = max(lengths[s['measure']], s['beat_end'])
        # The supplied calibrated measure segments encode variable meter.
        # Never use measure*4: several measures contain two, three, or five beats.
        start = 0
        MEASURE_STARTS = {}
        if calibration.get('measures') and all('absolute_beat_start' in m for m in calibration['measures']):
            for m in calibration['measures']: MEASURE_STARTS[m['measure']]=m['absolute_beat_start']
            last_measure=calibration['measures'][-1]
            MEASURE_STARTS[last_measure['measure']+1]=last_measure['absolute_beat_end']
        else:
            for m in sorted(lengths):
                MEASURE_STARTS[m] = start
                start += lengths[m]
            MEASURE_STARTS[max(lengths)+1] = start
        MEASURE_ORDER = sorted(MEASURE_STARTS)
        BEAT_ORDER = [MEASURE_STARTS[m] for m in MEASURE_ORDER]
        self.by_column = defaultdict(list)
        for s in self.segments: self.by_column[s['column_id']].append(s)

    def at(self, y, col):
        segments = self.by_column[col['id']]
        matched = [s for s in segments if min(s['y_start'], s['y_end'])-1e-7 <= y <= max(s['y_start'], s['y_end'])+1e-7]
        s = min(matched or segments, key=lambda s: min(abs(y-s['y_start']), abs(y-s['y_end'])))
        b = s['beat_start'] + (s['beat_end']-s['beat_start'])*(y-s['y_start'])/(s['y_end']-s['y_start'])
        return MEASURE_STARTS[s['measure']]+b

    def bounds(self, col):
        lo = score(col.get('owned_start', {'measure':col['start_measure'], 'beat_offset':0}))
        hi = score(col.get('owned_end', {'measure':col['end_measure_exclusive'], 'beat_offset':0}))
        return lo, hi


def ribbons_from(rows):
    # Horizontal ribbon interiors are flat for six pixels in this renderer.
    # Requiring stable extents avoids interpreting steep timed slopes as slams.
    broad = [(y, lo, hi) for y, spans in sorted(rows.items()) for lo, hi in spans if hi-lo >= 13]
    groups = []
    for item in broad:
        if groups and item[0] == groups[-1][-1][0]+1 and abs(item[1]-groups[-1][-1][1]) <= 1 and abs(item[2]-groups[-1][-1][2]) <= 1:
            groups[-1].append(item)
        else: groups.append([item])
    ribbons = []
    for g in groups:
        if not 3 <= len(g) <= 8: continue
        drift_left = max(x[1] for x in g)-min(x[1] for x in g)
        drift_right = max(x[2] for x in g)-min(x[2] for x in g)
        # A timed slope can overlap one ribbon edge (notably measure 93).
        # Its other edge remains horizontal and the broad band remains six
        # pixels tall. Preserve the bottom-row extents as the event position.
        if not ((drift_left<=2 and drift_right<=2) or
                (min(x[2]-x[1] for x in g)>=18 and min(drift_left,drift_right)<=2 and max(drift_left,drift_right)<=6)): continue
        if min(x[2] for x in g)-max(x[1] for x in g)<13: continue
        ribbons.append({'y0':g[0][0], 'y1':g[-1][0]+1, 'x0':g[-1][1], 'x1':g[-1][2]})
    return ribbons


def clip_points(points, low, high):
    if not points or points[-1][0] <= low or points[0][0] >= high: return []
    out = []
    for a, b in zip(points, points[1:]):
        if b[0] < low or a[0] > high or b[0] <= a[0]: continue
        for t in (max(a[0], low), min(b[0], high)):
            p = a[1]+(b[1]-a[1])*(t-a[0])/(b[0]-a[0])
            if not out or t>out[-1][0]+1e-7: out.append((t,p))
    return out


def resolve_direction_from_endpoints(ribbon, center, excluded, icon_px, xcol, height, lo, hi):
    """Resolve a missing direction only with independently located endpoints.

    Neighbor traces stop at another ribbon or a disconnection. The renderer's
    start marker has a nine-pixel horizontal cap and a narrow caret on the next
    row. Its center identifies the FROM endpoint, rather than an arrow direction.
    All accepted evidence must agree and lie within the existing 1.25px endpoint
    uncertainty. Other cases remain unresolved.
    """
    evidence=[]
    for name, ys in [('before', range(ribbon['y1'], min(height, ribbon['y1']+9))),
                     ('after', range(ribbon['y0']-1, max(-1, ribbon['y0']-10), -1))]:
        trace=[]
        for y in ys:
            if y in excluded or y not in center: break
            trace.append((y, center[y][0]))
        if not trace: continue
        position=median(p for _,p in trace[:3])
        near_lo=abs(position-lo)*46
        near_hi=abs(position-hi)*46
        if min(near_lo,near_hi)>1.25 or abs(near_lo-near_hi)<1e-7: continue
        direction=('right' if near_lo<near_hi else 'left') if name=='before' else ('right' if near_hi<near_lo else 'left')
        evidence.append({'basis':'contiguous_'+name+'_endpoint_trace', 'source_rows':[y for y,_ in trace[:3]],
                         'position':round(position,6),'endpoint_error_px':round(min(near_lo,near_hi),6),'direction':direction})
    for y in range(max(0,ribbon['y1']-1),min(height-1,ribbon['y1']+2)):
        for a,b in spans_at(icon_px,y,xcol):
            if b-a!=9: continue
            below=[x for x in range(a,b) if icon_px[x,y+1][3]>THRESHOLD]
            if not below or max(below)-min(below)+1>3 or abs((min(below)+max(below))/2-(a+4))>1:
                continue
            position=(a+4-(xcol+4))/46
            near_lo,near_hi=abs(position-lo)*46,abs(position-hi)*46
            if min(near_lo,near_hi)>1.25 or abs(near_lo-near_hi)<1e-7: continue
            evidence.append({'basis':'site_start_marker_from_endpoint','source_bbox':[a,y,b,y+2],
                             'position':round(position,6),'endpoint_error_px':round(min(near_lo,near_hi),6),
                             'direction':'right' if near_lo<near_hi else 'left'})
    directions={item['direction'] for item in evidence}
    return (next(iter(directions)),evidence) if len(directions)==1 else (None,evidence)


def extract_column(im, knob, col, mapper):
    xcol = col['xcol']; px = im.load()
    rows = {y:spans_at(px,y,xcol) for y in range(0,978)}
    evidence = {'column_id':col['id'], 'xcol':xcol, 'knob':knob, 'alpha_threshold':THRESHOLD,
                'rows':[[y, spans] for y,spans in rows.items() if spans]}
    issues = []; low, high = mapper.bounds(col)
    # Mapping extends into the few pixels of end decorations, then ownership
    # clips actual events and paths to the calibrated column interval.
    ribbons = ribbons_from(rows)
    excluded = {y for r in ribbons for y in range(r['y0'],r['y1'])}
    center = {}; reconstructed_split_rows=[]
    multiple = []
    for y,spans in rows.items():
        choices = [(a,b) for a,b in spans if b-a >= 6]
        if y in excluded: continue
        # Antialiased caps and steep curves can leave several short alpha runs
        # inside the renderer's normal 6..12px stroke envelope. Reconstruct their
        # measured outer envelope rather than dropping the row for lack of one
        # individually wide run. Original spans remain in the trace evidence.
        if not choices and len(spans)>1:
            a,b=spans[0][0],spans[-1][1]
            if 6<=b-a<=12 and sum(z-x for x,z in spans)>=3:
                choices=[(a,b)]
                reconstructed_split_rows.append({'source_y':y,'source_spans':spans,'envelope':[a,b],
                    'basis':'fragmented_alpha_within_normal_stroke_width'})
        if not choices: continue
        if len(choices)>1: multiple.append(y)
        a,b = min(choices,key=lambda q:abs((q[0]+q[1]-1)/2-(xcol+27)))
        center[y] = (((a+b-1)/2-(xcol+4))/46, b-a)
    if multiple: issues.append({'kind':'multiple_row_spans', 'column_id':col['id'], 'knob':knob, 'source_rows':multiple})
    if reconstructed_split_rows:
        evidence['reconstructed_split_rows']=reconstructed_split_rows
    slams = []
    icon_px=Image.open(SOURCE/f'laser_{knob}_icon_normal.png').convert('RGBA').load()
    for r in ribbons:
        lo = snap_position((r['x0']+4-(xcol+4))/46)
        hi = snap_position((r['x1']-5-(xcol+4))/46)
        if hi <= lo: continue
        # Positive time is upward. The small tail above an isolated slam is
        # particularly useful destination evidence, even without an icon.
        pre = [(y,center[y][0]) for y in range(r['y1'],min(978,r['y1']+9)) if y in center]
        post = [(y,center[y][0]) for y in range(r['y0']-1,max(-1,r['y0']-10),-1) if y in center]
        p0 = median([p for _,p in pre[:3]]) if pre else None
        p1 = median([p for _,p in post[:3]]) if post else None
        sr = abs(p1-hi) if p1 is not None else abs(p0-lo) if p0 is not None else 0
        sl = abs(p1-lo) if p1 is not None else abs(p0-hi) if p0 is not None else 0
        direction = 'right' if sr < sl else 'left' if sl < sr else None
        resolution=[]
        if direction is None:
            direction,resolution=resolve_direction_from_endpoints(r,center,excluded,icon_px,xcol,im.height,lo,hi)
        t = mapper.at(r['y1'],col)
        if not low-1e-7 <= t < high-1e-7: continue
        if direction is None:
            issues.append({'kind':'unresolved_slam_direction','column_id':col['id'],'knob':knob,**stamp(t),'source_bbox':[r['x0'],r['y0'],r['x1'],r['y1']]})
        event = {'kind':'slam','knob':knob,**stamp(t),'from_position':lo if direction=='right' else hi if direction=='left' else None,
                 'to_position':hi if direction=='right' else lo if direction=='left' else None, 'direction':direction,
                 'source_bbox':[r['x0'],r['y0'],r['x1'],r['y1']], 'column_id':col['id'],'event_y':r['y1'],
                 'position_extents':[lo,hi], 'quality':{'time_uncertainty_px':1,'position_uncertainty_px':1.25,
                     'direction_evidence':'after_trace' if post else 'before_trace' if pre else 'unresolved',
                     'direction_score_margin_px':round(abs(sr-sl)*46,4),
                     'before_position':None if p0 is None else round(p0,6),'after_position':None if p1 is None else round(p1,6)},
                 'review_status':'pending_user'}
        if resolution:
            event['quality']['direction_resolution']=resolution
            if direction is not None:
                event['quality']['direction_evidence']='independently_matched_endpoints'
        slams.append(event)
    # Narrow pieces are split at ribbons, gaps, and real discontinuities.
    groups=[]
    for y,(p,width) in sorted(center.items(),reverse=True):
        if not groups or groups[-1][-1][0]-y>2 or abs(groups[-1][-1][1]-p)>.3: groups.append([])
        groups[-1].append((y,p,width))
    paths=[]; decorations=[]; represented_rows=set(excluded)
    for g in groups:
        ys=[p[0] for p in g]; ps=[p[1] for p in g]
        adjacent=[s for s in slams if s['to_position'] is not None and 0 <= s['event_y']-(max(ys)+1)<=9]
        before=[s for s in adjacent if abs(s['to_position']-ps[0])*46<3]
        after=[s for s in slams if s['from_position'] is not None and 0 <= min(ys)-s['event_y']<=2 and abs(s['from_position']-ps[-1])*46<3]
        if len(g)<2 or (max(ys)-min(ys)<13 and max(ps)-min(ps)<.04 and not (before and after)):
            decorations.append({'source_y_range':[min(ys),max(ys)+1], 'reason':'short_stationary_tail_or_endpoint_decoration', 'rows':len(g)})
            represented_rows.update(ys); continue
        points=[(mapper.at(y+.5,col),p) for y,p,_ in g]
        original_points=list(points);fit=None;onset_ambiguity=None
        if adjacent:
            candidate=min(adjacent,key=lambda s:s['event_y']-max(ys))
            fit=continuation_fit(g,candidate)
            if fit is None:
                diagnostic=continuation_fit(g,candidate,endpoint_tolerance=4)
                if diagnostic:
                    onset_ambiguity={'slam_time':{key:candidate[key] for key in ['measure','beat_offset']},
                                     'interior_fit':diagnostic,'decision':'Measured geometry retained; actual pause versus renderer end-cap timing needs user review.'}
                    issues.append({'kind':'post_slam_motion_onset_ambiguous','knob':knob,'column_id':col['id'],
                                   **stamp(mapper.at(candidate['event_y'],col)),
                                   'source_y_range':[min(ys),max(ys)+1],'detail':onset_ambiguity})
            if fit:
                before=[candidate]
                points=[(mapper.at(y+.5,col),candidate['to_position']+fit['slope_position_per_pixel_y']*(y+.5-candidate['event_y']))
                        if y>=fit['through_y'] else (mapper.at(y+.5,col),p) for y,p,_ in g]
        if before:
            s=min(before,key=lambda s:s['event_y']-max(ys));points.insert(0,(mapper.at(s['event_y'],col),s['to_position']))
        else:points[0]=(mapper.at(max(ys)+1,col),points[0][1])
        if after:
            s=min(after,key=lambda s:min(ys)-s['event_y']);points.append((mapper.at(s['event_y'],col),s['from_position']))
        else:points[-1]=(mapper.at(min(ys),col),points[-1][1])
        # Keep each calibrated tempo boundary in the shape. RDP is performed
        # in musical time, with a measured pixel residual, including curves.
        if any(b[0]<a[0] for a,b in zip(points,points[1:])):
            issues.append({'kind':'nonmonotone_mapping','column_id':col['id'],'knob':knob,'source_y_range':[min(ys),max(ys)+1]});continue
        stationary=max(ps)-min(ps)<.04
        reduced,reversals=preserve_reversals(points)
        if stationary:
            pos=median(ps);reduced=[(points[0][0],pos),(points[-1][0],pos)]
        residual=residual_px(points,reduced)
        clipped=clip_points(reduced,low,high)
        represented_rows.update(ys)
        if len(clipped)<2: continue
        controls=[{**stamp(t),'position':round(p,6)} for t,p in clipped]
        stationary=stationary or len({p['position'] for p in controls})==1
        paths.append({'knob':knob,'shape':'stationary' if stationary else 'polyline','direction':'stationary' if stationary else 'variable',
                      'points':controls,'column_id':col['id'],'source_y_range':[min(ys),max(ys)+1],
                      'quality':{'source_rows':len(g),'simplification_tolerance_px':TOLERANCE_PX,
                                 'measured_max_horizontal_residual_px':round(residual,6),
                                 'raw_rendered_center_residual_px':round(residual_px(original_points,reduced),6),
                                 'corner_time_uncertainty_px':None,
                                 'timing_note':'Horizontal simplification error does not imply a temporal error bound; direction changes use raw extrema plateaus.',
                                 'reversal_evidence':reversals,'start_continuation_fit':fit,
                                 'post_slam_onset_ambiguity':onset_ambiguity,
                                 'max_source_row_width_px':max(p[2] for p in g)},'review_status':'pending_user'})
    active_rows={y for y,spans in rows.items() if spans and low-1e-7<=mapper.at(y+.5,col)<high-1e-7}
    unrepresented=sorted(active_rows-represented_rows)
    if unrepresented:issues.append({'kind':'unrepresented_alpha_rows','column_id':col['id'],'knob':knob,'source_rows':unrepresented})
    evidence['classified_decorations']=decorations
    evidence['coverage']={'owned_nonempty_rows':len(active_rows),'unrepresented_rows':unrepresented}
    return paths,slams,evidence,issues


def make_connections(paths,slams):
    connections=[];issues=[]
    for knob in ('left','right'):
        items=sorted([p for p in paths if p['knob']==knob],key=lambda p:score(p['points'][0]))
        for p in items:
            a,b=p['points'][0],p['points'][-1]
            previous=connections[-1] if connections and connections[-1]['knob']==knob else None
            gap=score(a)-score(previous['end']) if previous else None
            matched_slam=previous and [s for s in slams if s['knob']==knob and abs(score(s)-score(a))<.04 and s['from_position'] is not None and abs(s['from_position']-previous['end']['position'])*46<=2 and abs(s['to_position']-a['position'])*46<=2]
            close_position=previous and abs(previous['end']['position']-a['position'])*46<=2
            if previous and abs(gap)<=.025 and (close_position or matched_slam):
                previous['end']=b;previous['path_ids'].append(p['id'])
                if previous['column_ids'][-1]!=p['column_id']:previous['column_ids'].append(p['column_id'])
                if matched_slam:previous['slam_ids'].extend(s['id'] for s in matched_slam)
            else:
                connections.append({'id':f"knob-connection-{len(connections)+1:04d}",'knob':knob,'start':a,'end':b,
                                    'path_ids':[p['id']],'column_ids':[p['column_id']],'slam_ids':[],'review_status':'pending_user'})
                if previous and abs(gap)<=.025 and not close_position and not matched_slam:
                    issues.append({'kind':'unexplained_adjacent_path_discontinuity','knob':knob,'before':previous['id'],'after_path':p['id'],'time':a})
    return connections,issues


def render_qa(mapper, data):
    """Contact sheets compare source knob layers against event reconstruction."""
    lane=Image.open(SOURCE/'lane.png').convert('RGBA')
    source=Image.new('RGBA',lane.size,'#15171b')
    source.alpha_composite(lane)
    for k in ('left','right'):
        source.alpha_composite(Image.open(SOURCE/f'laser_{k}_normal.png').convert('RGBA'))
        source.alpha_composite(Image.open(SOURCE/f'laser_{k}_icon_normal.png').convert('RGBA'))
    colors={'left':'#38bdf8','right':'#f472b6'}
    def y_at(point,cid):
        b=score(point)
        segments=mapper.by_column[cid]
        candidates=[s for s in segments if MEASURE_STARTS[s['measure']]+s['beat_start']-1e-7<=b<=MEASURE_STARTS[s['measure']]+s['beat_end']+1e-7]
        s=min(candidates or segments,key=lambda s:min(abs(b-(MEASURE_STARTS[s['measure']]+s['beat_start'])),abs(b-(MEASURE_STARTS[s['measure']]+s['beat_end']))))
        q=b-MEASURE_STARTS[s['measure']]
        return s['y_start']+(s['y_end']-s['y_start'])*(q-s['beat_start'])/(s['beat_end']-s['beat_start'])
    for page in range(math.ceil(len(mapper.columns)/6)):
        canvas=Image.new('RGB',(6*238,1034),'#15171b');draw=ImageDraw.Draw(canvas)
        for j,col in enumerate(mapper.columns[page*6:page*6+6]):
            x=j*238;cid=col['id'];xcol=col['xcol'];offset=xcol-24
            draw.text((x+3,4),f"col {cid}: m{col['start_measure']}-{col['end_measure_exclusive']}",fill='white')
            draw.text((x+3,21),'SOURCE',fill='#a1a1aa');draw.text((x+120,21),'CONVERTED',fill='#a1a1aa')
            canvas.paste(source.crop((offset,0,xcol+82,978)),(x,42))
            rebuilt=Image.new('RGB',(106,978),'#15171b');d=ImageDraw.Draw(rebuilt)
            for s in mapper.by_column[cid]:
                for q in range(math.ceil(s['beat_start']),math.floor(s['beat_end'])+1):
                    y=s['y_start']+(s['y_end']-s['y_start'])*(q-s['beat_start'])/(s['beat_end']-s['beat_start'])
                    d.line((20,y,79,y),fill='#30343d')
            for p in data['knob_paths']:
                if p['column_id']!=cid:continue
                pts=[(28+q['position']*46,y_at(q,cid)) for q in p['points']]
                d.line(pts,fill=colors[p['knob']],width=5)
            for s in data['slams']:
                if s['column_id']!=cid:continue
                y=s['event_y'];a=28+s['from_position']*46;b=28+s['to_position']*46
                d.line((a,y-3,b,y-3),fill=colors[s['knob']],width=5)
                sign=1 if b>a else -1
                d.line((b-sign*3,y-7,b,y-3,b-sign*3,y+1),fill='white',width=1)
            canvas.paste(rebuilt,(x+120,42))
        canvas.save(ROOT/f'inspect-knobs-page-{page+1}.png')


def verify_icons(mapper, data):
    """Independent marker coverage check; markers are not slam detectors."""
    result=Counter();unmatched=[]
    for knob in ('left','right'):
        px=Image.open(SOURCE/f'laser_{knob}_icon_normal.png').convert('RGBA').load()
        for col in mapper.columns:
            xcol=col['xcol'];groups=[]
            for y in range(978):
                xs=[x for x in range(xcol-24,xcol+82) if px[x,y][3]>THRESHOLD]
                if not xs:continue
                if not groups or y>groups[-1][-1][0]+1:groups.append([])
                groups[-1].append((y,min(xs),max(xs)+1))
            low,high=mapper.bounds(col)
            for group in groups:
                y=group[0][0];t=mapper.at(y,col)
                if not low-1e-7<=t<high-1e-7:continue
                result['owned_icons']+=1
                slams=[s for s in data['slams'] if s['knob']==knob and s['column_id']==col['id'] and abs(s['event_y']-y)<=2]
                starts=[p for p in data['knob_paths'] if p['knob']==knob and p['column_id']==col['id'] and abs(score(p['points'][0])-t)<=.05]
                if slams:result['matched_slam']+=1
                elif starts:result['matched_path_start']+=1
                else:
                    result['unmatched']+=1
                    unmatched.append({'kind':'unmatched_knob_icon','knob':knob,'column_id':col['id'],**stamp(t),
                                      'source_bbox':[min(v[1] for v in group),y,max(v[2] for v in group),group[-1][0]+1]})
    return dict(result),unmatched


def main():
    calibration=json.loads((ROOT/'calibration-full.json').read_text(encoding='utf-8'))
    mapper=Mapper(calibration)
    images={k:Image.open(SOURCE/f'laser_{k}_normal.png').convert('RGBA') for k in ('left','right')}
    paths=[];slams=[];traces=[];issues=[]
    for col in mapper.columns:
        for knob,im in images.items():
            p,s,e,i=extract_column(im,knob,col,mapper)
            paths.extend(p);slams.extend(s);traces.append(e);issues.extend(i)
    paths.sort(key=lambda p:(score(p['points'][0]),p['knob']))
    slams.sort(key=lambda s:(score(s),s['knob']))
    for i,p in enumerate(paths):p['id']=f'knob-path-{i+1:04d}'
    for i,s in enumerate(slams):s['id']=f'slam-{i+1:04d}'
    moves=[]
    for p in paths:
        if p['shape']=='stationary':continue
        for a,b in zip(p['points'],p['points'][1:]):
            delta=b['position']-a['position']
            if abs(delta)*46<.7:continue
            direction='right' if delta>0 else 'left'
            if moves and moves[-1]['path_id']==p['id'] and moves[-1]['direction']==direction and moves[-1]['end']==a:
                moves[-1]['end']=b
            else:moves.append({'id':f'move-{len(moves)+1:04d}','kind':'move','knob':p['knob'],'start':a,'end':b,'direction':direction,'path_id':p['id'],'column_id':p['column_id'],'review_status':'pending_user'})
    moves.sort(key=lambda m:(score(m['start']),m['knob']))
    connections,join_issues=make_connections(paths,slams);issues.extend(join_issues)
    data={'schema_version':'0.6','source':'sdvxindex raster layers, chart 1889/5','review_status':'pending_user',
          'slams':slams,'knob_paths':paths,'knob_moves':moves,'knob_connections':connections,'issues':issues,
          'notes':['Knob identity and motion direction are independent.','Stationary geometry preserves active connectivity without stationary move events.',
                   'Original per-row spans are retained in knob-traces-full.json.','Curve geometry is retained as bounded-error polylines; move directions do not replace that geometry.',
                   'Direction reversal times preserve raw extrema plateaus; horizontal geometry error is not a bound on timing.',
                   'Post-slam motion is extrapolated only when interior slope matches the slam node within .75 source pixels; other onsets remain flagged.',
                   'Position 0..1 is the normal knob extent; extended positions are preserved.','No fingering or gameplay difficulty is asserted by extraction.']}
    icon_counts,icon_issues=verify_icons(mapper,data)
    issues.extend(icon_issues)
    validation={'columns':len(mapper.columns),'counts':{'slams':len(slams),'paths':len(paths),'moves':len(moves),'connections':len(connections)},
                'issues_by_kind':dict(Counter(i['kind'] for i in issues)),
                'unresolved_slam_directions':sum(s['direction'] is None for s in slams),
                'maximum_simplification_residual_px':max((p['quality']['measured_max_horizontal_residual_px'] for p in paths),default=0),
                'maximum_raw_rendered_center_residual_px':max((p['quality']['raw_rendered_center_residual_px'] for p in paths),default=0),
                'extrapolated_post_slam_paths':sum(p['quality']['start_continuation_fit'] is not None for p in paths),
                'ambiguous_post_slam_motion_onsets':sum(p['quality']['post_slam_onset_ambiguity'] is not None for p in paths),
                'unrepresented_source_rows':sum(len(t['coverage']['unrepresented_rows']) for t in traces),
                'source_nonempty_rows':sum(t['coverage']['owned_nonempty_rows'] for t in traces),
                'range_slam_counts':{f'{a}-{b}':sum(a<=s['measure']<=b for s in slams) for a,b in [(35,40),(55,60),(91,100),(116,120)]},
                'independent_icon_coverage':icon_counts,
                'all_pending_user_review':True}
    (ROOT/'knobs-full.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    (ROOT/'knob-traces-full.json').write_text(json.dumps({'schema_version':'0.5','position_reference':'xcol+4 .. xcol+50 (46px)','traces':traces},ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    (ROOT/'knobs-validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
    render_qa(mapper,data)
    print(json.dumps(validation,ensure_ascii=False))


if __name__=='__main__':main()
