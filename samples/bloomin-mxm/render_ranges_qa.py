"""Pixel-aligned static comparisons for source/event review."""
from pathlib import Path
import json
from PIL import Image, ImageDraw, ImageFont
from build_ranges_review import COLUMNS

ROOT=Path(__file__).parent
font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',14)
data=json.loads((ROOT/'ranges-reviewed.json').read_text(encoding='utf-8'))
src=Image.open(ROOT/'source-composite.png').convert('RGB')
absolute=lambda p:4*p['measure']+p['beat_offset']
for r in data['ranges']:
    tiles=[]
    for m in range(r['start_measure'],r['end_measure']+1,2):
        n=min(2,r['end_measure']-m+1);a=m*4;z=a+4*n
        im=Image.new('RGB',(340,420),'#15171b');d=ImageDraw.Draw(im)
        d.text((8,4),f'{m}-{m+n-1} SOURCE',font=font,fill='white');d.text((168,4),'EVENTS',font=font,fill='white')
        y=lambda b:408-(b-a)*48
        x=lambda p:168+43+p*46
        for j in range(n):
            first,last,center=next(c for c in COLUMNS if c[0]<=m+j<c[1]);bottom=972-(m+j-first)*192
            crop=src.crop((center-66,bottom-192,center+60,bottom));im.paste(crop,(8,int(y((m+j+1)*4))))
        for i in range(5):d.line([(x(i/4),y(a)),(x(i/4),y(z))],fill='#555555')
        for b in range(a,z+1):d.line([(168,y(b)),(294,y(b))],fill='#555555');d.text((300,y(b)-9),f'{b//4}:{b%4+1}',font=font,fill='white')
        for p in r['knob_paths']:
            points=[(x(v['position']),y(absolute(v))) for v in p['points']]
            if any(a<=absolute(v)<=z for v in p['points']):d.line(points,fill='#00aaff' if p['knob']=='left' else '#ff66cc',width=3)
        for s in r['slams']:
            b=absolute(s)
            if a<=b<z:
                c='#00aaff' if s['knob']=='left' else '#ff66cc';d.line([(x(s['from_position']),y(b)),(x(s['to_position']),y(b))],fill=c,width=4)
                d.text((x(s['to_position'])-4,y(b)+2),'>' if s['direction']=='right' else '<',font=font,fill=c)
        for h in r['holds']:
            b,e=absolute(h['start']),absolute(h['end'])
            if e<a or b>z:continue
            fx=h['lane'].startswith('FX');c=.25 if h['lane']=='FX-L' else .75 if h['lane']=='FX-R' else ('ABCD'.index(h['lane'][-1])+.5)/4
            w=20 if fx else 8
            d.rectangle((x(c)-w/2,y(min(e,z)),x(c)+w/2,y(max(b,a))),fill='#aa6600' if fx else '#cccccc')
        for c in r['chips']:
            b=absolute(c)
            if a<=b<z:
                fx=c['lane'].startswith('FX');p=.25 if c['lane']=='FX-L' else .75 if c['lane']=='FX-R' else ('ABCD'.index(c['lane'][-1])+.5)/4;w=20 if fx else 8
                d.rectangle((x(p)-w/2,y(b)-2,x(p)+w/2,y(b)),fill='#ff8800' if fx else 'white')
        # Crop marks outside this time window, including neighboring connections.
        d.rectangle((136,0,340,23),fill='#15171b');d.text((168,4),'EVENTS',font=font,fill='white')
        tiles.append(im)
    out=Image.new('RGB',(340*len(tiles),420),'#15171b')
    for i,tile in enumerate(tiles):out.paste(tile,(340*i,0))
    out.save(ROOT/f"qa-{r['start_measure']:03d}-{r['end_measure']:03d}.png")
