"""Use uninterrupted original alpha runs to bridge rendered slam ribbon bands.

Connection musical endpoints are existing path endpoints and slam timestamps,
never the height of a cap or the six-pixel horizontal ribbon.
"""
from collections import defaultdict
from PIL import Image

def connections_from_raster(chart,cal,source):
    paths=chart['knob_paths'];slams=chart['slams'];segments=[]
    for knob in ['left','right']:
        im=Image.open(source/f'laser_{knob}_normal.png').convert('RGBA');px=im.load()
        for col in cal['columns']:
            cid=col['id'];xc=col['xcol'];groups=[]
            for y in range(im.height):
                if any(px[x,y][3]>80 for x in range(max(0,xc-24),min(im.width,xc+82))):
                    if groups and y==groups[-1][-1]+1:groups[-1].append(y)
                    else:groups.append([y])
            for ys in groups:
                lo,hi=ys[0],ys[-1]+1
                ps=[p for p in paths if p['knob']==knob and p['column_id']==cid and p['source_y_range'][0]<hi and p['source_y_range'][1]>lo]
                ss=[s for s in slams if s['knob']==knob and s['column_id']==cid and s['source_bbox'][1]<hi and s['source_bbox'][3]>lo]
                starts=[p['points'][0] for p in ps]+ss;ends=[p['points'][-1] for p in ps]+ss
                if not starts:continue
                a=min(starts,key=lambda x:x['quarter_beat']);b=max(ends,key=lambda x:x['quarter_beat'])
                if b['quarter_beat']<=a['quarter_beat']+1e-7:continue
                segments.append({'knob':knob,'start':dict(a),'end':dict(b),'path_ids':[p['id'] for p in ps],'slam_ids':[s['id'] for s in ss],'column_ids':[cid],'source_alpha_runs':[{'column_id':cid,'source_y_range':[lo,hi],'alpha_threshold':80}],'review_status':'pending_user','quality':'uninterrupted_original_same_knob_alpha_rows; musical endpoints from existing events'})
    merged=[]
    for s in sorted(segments,key=lambda x:(x['knob'],x['start']['quarter_beat'])):
        p=merged[-1] if merged else None
        # Merge at a draw-column seam only. Within-column components stay separate.
        if p and p['knob']==s['knob'] and abs(p['end']['quarter_beat']-s['start']['quarter_beat'])<1e-6 and p['column_ids'][-1]+1==s['column_ids'][0]:
            p['end']=s['end'];p['path_ids'].extend(s['path_ids']);p['slam_ids'].extend(s['slam_ids']);p['column_ids'].extend(s['column_ids']);p['source_alpha_runs'].extend(s['source_alpha_runs'])
        else:merged.append(s)
    for i,s in enumerate(merged,1):
        s['id']=f'knob-connection-{i:04d}'
        for key in ['start','end']:
            # A slam object used as an endpoint is reduced to a canonical time.
            s[key]={k:v for k,v in s[key].items() if k in ['measure','beat_offset','quarter_beat','seconds_from_chart_start','beat_offset_fraction','position']}
    return merged
