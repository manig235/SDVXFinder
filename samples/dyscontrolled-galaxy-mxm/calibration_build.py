
def build():
    lane = Image.open(SOURCE / 'lane.png').convert('RGBA')
    text = Image.open(SOURCE / 'text_normal.png').convert('RGBA')
    lp,tp=lane.load(),text.load()
    templates=_digit_templates(tp)
    cols=[];measure_records={};provisional=[]
    count=(lane.width-70)//125
    for ci in range(count):
        xcol=70+ci*125
        rows=[y for y in range(lane.height) if lp[xcol+20,y]==(125,125,125,255)]
        anchors=[]
        for y in sorted(rows,reverse=True):
            label=_decode(tp,(xcol-30,y-7,xcol-1,y),(175,175,175),templates)
            assert label and '?' not in label,(ci,y,label)
            anchors.append({'measure':int(label),'y':y,'source_label_bbox':[xcol-30,y-7,xcol-1,y]})
        assert all(b['measure']==a['measure']+1 for a,b in zip(anchors,anchors[1:])),anchors
        grid=sorted([y for y in range(lane.height) if lp[xcol+20,y] in ((125,125,125,255),(34,34,34,255))],reverse=True)
        top=next(y for y in range(lane.height) if lp[xcol+20,y][3]>128)
        col={'id':ci,'column_id':ci,'column_index':ci,'xcol':xcol,'lane_x':xcol,'lane_right':xcol+55,'start_measure':anchors[0]['measure'],'printed_last_measure':anchors[-1]['measure'],'anchors':anchors,'grid_rows':grid,'lane_image_top':top,'y_bottom':972}
        cols.append(col)
        for a,b in zip(anchors,anchors[1:]):
            nodes=[y for y in grid if b['y']<=y<=a['y']]
            intervals=[u-v for u,v in zip(nodes,nodes[1:])]
            assert len(set(intervals))==1,(ci,a,intervals)
            beats=len(nodes)-1;scale=intervals[0]
            record={'measure':a['measure'],'beats_per_measure':beats,'pixels_per_beat':scale,'grid_rows':nodes,'source_column_id':ci,'source_evidence':'exact printed measure glyphs plus measured quarter grid lines'}
            if a['measure'] in measure_records:assert measure_records[a['measure']]['beats_per_measure']==beats
            measure_records[a['measure']]=record
            provisional.append({'measure':a['measure'],'beat_start':0.,'beat_end':float(beats),'column_id':ci,'xcol':xcol,'y_start':a['y'],'y_end':b['y'],'pixels_per_beat':scale})
    last=cols[-1];tail=last['anchors'][-1];n=tail['measure']
    assert sorted(measure_records)==list(range(1,n))
    # Only 1.25 beats of the final, empty measure are rendered.
    scale=measure_records[n-1]['pixels_per_beat'];tail_beats=(tail['y']-last['lane_image_top'])/scale
    measure_records[n]={'measure':n,'beats_per_measure':4,'pixels_per_beat':scale,'grid_rows':[y for y in last['grid_rows'] if y<=tail['y']],'source_column_id':last['id'],'source_evidence':'partial empty tail; preceding meter carried only for time indexing','uncertainty':'empty_tail_full_meter_unconfirmed'}
    provisional.append({'measure':n,'beat_start':0.,'beat_end':tail_beats,'column_id':last['id'],'xcol':last['xcol'],'y_start':tail['y'],'y_end':last['lane_image_top'],'pixels_per_beat':scale,'partial_empty_tail':True})
    total=0.;measures=[]
    for number in sorted(measure_records):
        m=measure_records[number];m['absolute_beat_start']=total;m['global_beat_start']=total
        total+=m['beats_per_measure'];m['absolute_beat_end']=total;m['global_beat_end']=total;m['meter_status']='image_inferred_pending_human_review';measures.append(m)
    for s in provisional:
        m=measures[s['measure']-1];s['absolute_beat_start']=m['absolute_beat_start']+s['beat_start'];s['absolute_beat_end']=m['absolute_beat_start']+s['beat_end']
    cal={'schema_version':'1.0','chart':'Dyscontrolled Galaxy MXM 19.8','source_image_size':list(lane.size),'columns':cols,'measures':measures,'measure_segments':provisional,'tempo_events':[],'review_status':'pending_user','chart_end':{'measure':n,'beat_offset':tail_beats,'meaning':'rendered lane end, not synchronized audio end'},'uncertainties':['Source PNG transcription is pending human review.','Final empty tail meter is unconfirmed; its visible duration is measured.','Audio offset and stops are not encoded by these PNG layers.']}
    for i,col in enumerate(cols):
        end=cols[i+1]['start_measure'] if i+1<len(cols) else n
        col['end_measure_exclusive']=end;col['owned_start']={'measure':col['start_measure'],'beat_offset':0.};col['owned_end']={'measure':end,'beat_offset':tail_beats if i==len(cols)-1 else 0.}
        col['y_top']=time_to_pixel(cal,end,tail_beats if i==len(cols)-1 else 0.,column_id=i)['y']
    for col in cols:
        for color in [(102,255,0),(125,195,255),(245,169,184)]:
            ys=[y for y in range(lane.height) if any(tp[x,y][:3]==color and tp[x,y][3]>128 for x in range(col['xcol']+55,min(col['xcol']+100,lane.width)))]
            groups=[]
            for y in ys:
                if groups and y==groups[-1][-1]+1:groups[-1].append(y)
                else:groups.append([y])
            for group in groups:
                y=group[-1]+1;box=[col['xcol']+55,y-7,col['xcol']+100,y]
                value=_decode(tp,box,color,templates)
                assert value and '?' not in value,(col['id'],y,value)
                cal['tempo_events'].append({**pixel_to_time(cal,col['id'],y),'bpm':int(value),'source_column_id':col['id'],'source_y':y,'source_label_bbox':box,'evidence':'exact glyph match of printed BPM label'})
    cal['tempo_events']=list({(e['absolute_beat'],e['bpm']):e for e in cal['tempo_events']}.values());cal['tempo_events'].sort(key=lambda e:e['absolute_beat'])
    cal['chart_end']['absolute_beat']=global_beat(cal,cal['chart_end'])
    error=0.;tests=0
    for s in provisional:
        for step in range(int((s['beat_end']-s['beat_start'])*4)+1):
            b=s['beat_start']+step/4;y=s['y_start']-(b-s['beat_start'])*s['pixels_per_beat'];point=pixel_to_time(cal,s['column_id'],y)
            error=max(error,abs(global_beat(cal,point)-(s['absolute_beat_start']+step/4)));tests+=1
    assert error<1e-7
    cal['validation']={'printed_measure_labels_exactly_decoded':sum(len(c['anchors']) for c in cols),'all_complete_measures_regular_quarter_spacing':True,'consecutive_measure_labels_verified':True,'beat_point_roundtrips':tests,'maximum_absolute_beat_roundtrip_error':error,'tempo_labels_exactly_decoded':len(cal['tempo_events'])}
    CALIBRATION_PATH.write_text(json.dumps(cal,ensure_ascii=False,indent=2),encoding='utf8')
    return cal

if __name__=='__main__':
    cal=build()
    print(json.dumps({'columns':len(cal['columns']),'measures':len(cal['measures']),'tempo_events':cal['tempo_events'],'non4':[(m['measure'],m['beats_per_measure']) for m in cal['measures'] if m['beats_per_measure']!=4]}))
