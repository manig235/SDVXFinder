from pathlib import Path
import importlib.util,json,copy
from PIL import Image
from collections import Counter
HERE=Path(__file__).parent;SOURCE=HERE.parent/'source'
def _glyphs(px, box, color):
    x0, y0, x1, y1 = box
    used = [any(px[x, y][:3] == color and px[x, y][3] > 128
                for y in range(y0, y1)) for x in range(x0, x1)]
    result = []
    start = None
    for i, on in enumerate(used + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            result.append(tuple(tuple(int(px[x, y][:3] == color and px[x, y][3] > 128)
                                      for x in range(x0+start, x0+i))
                                for y in range(y0, y1)))
            start = None
    return result


def _digit_templates(text_px):
    gray = (175, 175, 175)
    # Individual, visually checked printed measure numbers.
    examples = {1: (70, 1044), 2: (70, 852), 3: (70, 660),
                4: (70, 468), 5: (195, 852), 6: (195, 708),
                7: (195, 516), 8: (195, 348), 9: (320, 852)}
    templates = {}
    for digit, (xcol, y) in examples.items():
        glyphs = _glyphs(text_px, (xcol-30, y-7, xcol-1, y), gray)
        assert len(glyphs) == 1, (digit, glyphs)
        templates[glyphs[0]] = str(digit)
    zero = _glyphs(text_px, (320-30, 708-7, 320-1, 708), gray)
    assert len(zero) == 2
    assert templates[zero[0]] == "1"
    templates[zero[1]] = "0"
    return templates


def _decode(px, box, color, templates):
    glyphs = _glyphs(px, box, color)
    def decode_run(run):
        if not run or not run[0]:
            return ""
        matches=[]
        for glyph,digit in templates.items():
            w=len(glyph[0])
            if len(run[0]) >= w and all(tuple(row[:w])==grow for row,grow in zip(run,glyph)):
                rest=tuple(tuple(row[w:]) for row in run)
                while rest[0] and not any(row[0] for row in rest):
                    rest=tuple(tuple(row[1:]) for row in rest)
                suffix=decode_run(rest)
                if "?" not in suffix:
                    matches.append(digit+suffix)
        return matches[0] if len(set(matches))==1 else "?"
    return "".join(decode_run(glyph) for glyph in glyphs)



def build():
 lane=Image.open(SOURCE/'lane.png').convert('RGBA');text=Image.open(SOURCE/'text_normal.png').convert('RGBA');lp,tp=lane.load(),text.load()
 templates=_digit_templates(tp);cols=[];mr={};segs=[]
 for ci in range((lane.width-70)//125):
  xcol=70+ci*125;ys=[y for y in range(lane.height) if lp[xcol+20,y]==(125,125,125,255)]
  if not ys:continue
  anchors=[]
  for y in sorted(ys,reverse=True):
   label=_decode(tp,(xcol-30,y-7,xcol-1,y),(175,175,175),templates)
   assert label and '?' not in label,(ci,y,label)
   anchors.append({'measure':int(label),'y':y,'source_label_bbox':[xcol-30,y-7,xcol-1,y]})
  assert all(b['measure']==a['measure']+1 for a,b in zip(anchors,anchors[1:])),anchors
  grid=sorted([y for y in range(lane.height) if lp[xcol+20,y] in [(125,125,125,255),(34,34,34,255)]],reverse=True)
  col={'id':ci,'column_id':ci,'column_index':ci,'xcol':xcol,'lane_x':xcol,'lane_right':xcol+55,'start_measure':anchors[0]['measure'],'printed_last_measure':anchors[-1]['measure'],'anchors':anchors,'grid_rows':grid,'lane_image_top':next(y for y in range(lane.height) if lp[xcol+20,y][3]>128),'y_bottom':anchors[0]['y']}
  cols.append(col)
  for a,b in zip(anchors,anchors[1:]):
   beats=(a['y']-b['y'])/48
   r={'measure':a['measure'],'beats_per_measure':beats,'pixels_per_beat':48,'grid_rows':[y for y in grid if b['y']<=y<=a['y']],'source_column_id':ci,'source_evidence':'exact printed measure glyph match; 48 px quarter grid pitch; measure endpoint can occur on half-quarter','meter_status':'image_inferred_pending_human_review','complete_measure':True}
   if a['measure'] in mr:assert mr[a['measure']]['beats_per_measure']==beats
   mr[a['measure']]=r
   segs.append({'measure':a['measure'],'beat_start':0.,'beat_end':beats,'column_id':ci,'xcol':xcol,'y_start':a['y'],'y_end':b['y'],'pixels_per_beat':48})
 last=cols[-1];a=last['anchors'][-1];length=(a['y']-last['lane_image_top'])/48
 mr[a['measure']]={'measure':a['measure'],'beats_per_measure':length,'pixels_per_beat':48,'grid_rows':[y for y in last['grid_rows'] if y<=a['y']],'source_column_id':last['id'],'source_evidence':'observed final rendered tail only; full meter unconfirmed','meter_status':'partial_rendered_tail','complete_measure':False}
 segs.append({'measure':a['measure'],'beat_start':0.,'beat_end':length,'column_id':last['id'],'xcol':last['xcol'],'y_start':a['y'],'y_end':last['lane_image_top'],'pixels_per_beat':48,'partial_tail':True})
 measures=[];beat=0.
 for n in range(1,max(mr)+1):
  m=mr[n];m['absolute_beat_start']=beat;m['global_beat_start']=beat;beat+=m['beats_per_measure'];m['absolute_beat_end']=beat;m['global_beat_end']=beat;measures.append(m)
 for s in segs:s['absolute_beat_start']=mr[s['measure']]['absolute_beat_start']+s['beat_start'];s['absolute_beat_end']=mr[s['measure']]['absolute_beat_start']+s['beat_end']
 cal={'schema_version':'1.0','chart':'び MXM','source_image_size':list(lane.size),'columns':cols,'measures':measures,'measure_segments':segs,'tempo_events':[{'measure':1,'beat_offset':0.,'absolute_beat':0.,'bpm':169,'source_column_id':0,'source_y':1044,'source_label_bbox':[125,1037,170,1044],'evidence':'printed green BPM 169 plus source song metadata'}],'chart_end':{'measure':a['measure'],'beat_offset':length,'absolute_beat':beat,'meaning':'rendered lane end; audio end not confirmed'},'uncertainties':['All raster transcriptions pending human review.','Audio offset and stops are not encoded.','Final rendered tail is partial; complete time signature unconfirmed.','Fractional measure lengths derive from constant 48 px quarter grid, not a 4/4 assumption.'],'review_status':'pending_user'}
 for i,c in enumerate(cols):
  end=cols[i+1]['start_measure'] if i+1<len(cols) else a['measure'];off=length if i==len(cols)-1 else 0.
  c.update({'end_measure_exclusive':end,'owned_start':{'measure':c['start_measure'],'beat_offset':0.},'owned_end':{'measure':end,'beat_offset':off},'y_top':last['lane_image_top'] if i==len(cols)-1 else c['anchors'][-1]['y']})
 assert _decode(tp,(125,1037,170,1044),(102,255,0),templates)=='169'
 cal['validation']={'printed_measure_labels_exactly_decoded':sum(len(c['anchors']) for c in cols),'consecutive_measure_numbers_verified':True,'quarter_grid_pitch_px':48,'grid_interval_histogram':dict(Counter(a-b for c in cols for a,b in zip(c['grid_rows'],c['grid_rows'][1:]))),'measure_count':len(measures),'columns':len(cols)}
 (HERE/'calibration-full.json').write_text(json.dumps(cal,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(cal['validation']));print('non4',[(m['measure'],m['beats_per_measure']) for m in measures if m['beats_per_measure']!=4]);return cal
if __name__=='__main__':build()
