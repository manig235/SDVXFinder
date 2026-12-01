"""Calibrate the continuous public raster from its printed bars and beat grid."""
from pathlib import Path
from collections import Counter
import json
from PIL import Image

HERE=Path(__file__).parent
SOURCE=HERE.parent/'source'

def glyphs(px,box,color):
    x0,y0,x1,y1=box
    used=[any(px[x,y][:3]==color and px[x,y][3]>128 for y in range(y0,y1)) for x in range(x0,x1)]
    out=[];start=None
    for i,on in enumerate(used+[False]):
        if on and start is None:start=i
        elif not on and start is not None:
            out.append(tuple(tuple(int(px[x,y][:3]==color and px[x,y][3]>128) for x in range(x0+start,x0+i)) for y in range(y0,y1)))
            start=None
    return out

def decode(px,box,color,templates):
    def run(g):
        if not g or not g[0]:return ''
        matches=[]
        for template,digit in templates.items():
            width=len(template[0])
            if len(g[0])>=width and all(tuple(r[:width])==t for r,t in zip(g,template)):
                rest=tuple(tuple(r[width:]) for r in g)
                while rest[0] and not any(r[0] for r in rest):rest=tuple(tuple(r[1:]) for r in rest)
                suffix=run(rest)
                if '?' not in suffix:matches.append(digit+suffix)
        return matches[0] if len(set(matches))==1 else '?'
    return ''.join(run(g) for g in glyphs(px,box,color))

def main():
    lane=Image.open(SOURCE/'lane.png').convert('RGBA');text=Image.open(SOURCE/'text_normal.png').convert('RGBA')
    w,h=lane.size;lp=lane.load();tp=text.load();xcol=48
    anchors=sorted([y for y in range(h) if lp[xcol+20,y]==(125,125,125,255)],reverse=True)
    templates={}
    for n,y in enumerate(anchors[:9],1):
        g=glyphs(tp,(xcol-30,y-7,xcol-1,y),(175,175,175));assert len(g)==1
        templates[g[0]]=str(n)
    zero=glyphs(tp,(xcol-30,anchors[9]-7,xcol-1,anchors[9]),(175,175,175))
    assert templates[zero[0]]=='1';templates[zero[1]]='0'
    labels=[int(decode(tp,(xcol-30,y-7,xcol-1,y),(175,175,175),templates)) for y in anchors]
    assert labels==list(range(1,len(labels)+1)),labels
    grid=sorted([y for y in range(h) if lp[xcol+20,y] in ((125,125,125,255),(34,34,34,255))],reverse=True)
    assert set(a-b for a,b in zip(grid,grid[1:]))=={48}
    measures=[];segments=[];beat=0
    for i,y in enumerate(anchors):
        end=anchors[i+1] if i+1<len(anchors) else 0
        rows=[r for r in grid if end<=r<=y]
        complete=i+1<len(anchors)
        count=len(rows)-1 if complete else 4
        assert not complete or y-end==count*48
        measures.append({'measure':labels[i],'beats_per_measure':count,'pixels_per_beat':48,
            'absolute_beat_start':beat,'global_beat_start':beat,'absolute_beat_end':beat+count,
            'global_beat_end':beat+count,'quarter_beat_start':beat,'grid_rows':rows,
            'meter_status':'image_inferred_pending_human_review' if complete else 'empty_tail_4_4_assumption',
            'source_column_id':0,'source_evidence':'printed gray measure labels and regular 48px quarter grid'})
        segments.append({'measure':labels[i],'beat_start':0.0,'beat_end':(y-end)/48,'column_id':0,
            'xcol':xcol,'y_start':y,'y_end':end,'pixels_per_beat':48,
            'absolute_beat_start':beat,'absolute_beat_end':beat+(y-end)/48})
        beat+=count
    tempos=[]
    for color in [(102,255,0),(125,195,255),(245,169,184)]:
        ys=[y for y in range(h) if any(tp[x,y][:3]==color and tp[x,y][3]>128 for x in range(xcol+55,w))]
        groups=[]
        for y in ys:
            if groups and y==groups[-1][-1]+1:groups[-1].append(y)
            else:groups.append([y])
        for group in groups:
            y=group[-1]+1;value=decode(tp,(xcol+55,y-7,w,y),color,templates)
            assert '?' not in value and value,(y,value)
            b=(anchors[0]-y)/48;n=int(b//4)+1
            tempos.append({'measure':n,'beat_offset':b-(n-1)*4,'absolute_beat':b,'bpm':int(value),
                'source_column_id':0,'source_y':y,'source_label_bbox':[xcol+55,y-7,w,y],
                'evidence':'exact bitmap glyph match of printed green BPM label'})
    endbeat=segments[-1]['absolute_beat_end'];last=measures[-1]['measure']
    cal={'schema_version':'1.0','chart':'Daisycutter MXM','source_image_size':[w,h],
        'columns':[{'id':0,'column_id':0,'column_index':0,'xcol':xcol,'lane_x':xcol,'lane_right':xcol+55,
            'start_measure':1,'end_measure_exclusive':last,'y_bottom':anchors[0],'y_top':0,
            'owned_start':{'measure':1,'beat_offset':0},
            'owned_end':{'measure':last,'beat_offset':segments[-1]['beat_end']},
            'anchors':[{'measure':n,'y':y} for n,y in zip(labels,anchors)]}],
        'measures':measures,'measure_segments':segments,'tempo_events':tempos,
        'chart_end':{'measure':last,'beat_offset':segments[-1]['beat_end'],'absolute_beat':endbeat,
            'meaning':'top boundary of supplied raster, inside an empty tail measure'},
        'review_status':'pending_user','uncertainties':['The final empty bar is clipped one pixel before its nominal 4/4 end; its meter is assumed only for the empty tail.','No audio synchronization offset or stop events can be recovered from the raster alone.'],
        'validation':{'printed_measure_labels_exactly_decoded':len(labels),'consecutive_measure_numbers_verified':True,
            'complete_measures_regular_quarter_grid':True,'pixels_per_quarter_beat':48,
            'tempo_labels_exactly_decoded':len(tempos)}}
    (HERE/'calibration-full.json').write_text(json.dumps(cal,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'measures':len(labels),'tempos':tempos,'end':cal['chart_end']}))

if __name__=='__main__':main()
