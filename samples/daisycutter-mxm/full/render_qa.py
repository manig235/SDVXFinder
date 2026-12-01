"""Compare all source measures against reconstructed event geometry."""
from pathlib import Path
from PIL import Image,ImageDraw
import json
import math

ROOT=Path(__file__).parent;SAMPLE=ROOT.parent;SOURCE=SAMPLE/'source'

def main():
    chart=json.loads((ROOT/'chart-full.json').read_text(encoding='utf-8'))
    source=Image.open(SOURCE/'composite.png').convert('RGB')
    lane=Image.open(SOURCE/'lane.png').convert('RGBA');canvas=Image.new('RGBA',lane.size,'#15171b');canvas.alpha_composite(lane)
    canvas.alpha_composite(Image.open(SOURCE/'text_normal.png').convert('RGBA'))
    d=ImageDraw.Draw(canvas);colors={'left':'#38bdf8','right':'#f472b6'}
    y=lambda p:18431-p['quarter_beat']*48
    for h in chart['holds']:
        lo={'BT-A':56,'BT-B':66,'BT-C':76,'BT-D':86,'FX-L':56,'FX-R':76}[h['lane']]
        width=9 if h['lane'].startswith('BT') else 19
        d.rectangle((lo,y(h['end']),lo+width-1,y(h['start'])-1),fill='#eaf5ff' if h['lane'].startswith('BT') else '#e48418')
    for c in chart['chips']:
        lo={'BT-A':56,'BT-B':66,'BT-C':76,'BT-D':86,'FX-L':56,'FX-R':76}[c['lane']];width=9 if c['lane'].startswith('BT') else 19
        d.rectangle((lo,y(c)-3,lo+width-1,y(c)-1),fill='#eaf5ff' if c['lane'].startswith('BT') else '#ff9800')
    for p in chart['knob_paths']:
        d.line([(52+q['position']*46,y(q)) for q in p['points']],fill=colors[p['knob']],width=6)
    for s in chart['slams']:
        d.line((52+s['from_position']*46,y(s)-3,52+s['to_position']*46,y(s)-3),fill=colors[s['knob']],width=6)
    canvas=canvas.convert('RGB');blocks=math.ceil(len(chart['measures'])/4)
    for page in range(math.ceil(blocks/6)):
        sheet=Image.new('RGB',(6*312,815),'#15171b');dr=ImageDraw.Draw(sheet)
        for j in range(6):
            block=page*6+j
            if block>=blocks:break
            first=1+block*4;last=min(96,first+3);bottom=18431-(first-1)*192+10;top=max(0,18431-last*192-8)
            dr.text((j*312+4,3),f'm{first:02d}-{last:02d} SOURCE | REBUILT',fill='white')
            sheet.paste(source.crop((0,top,151,min(source.height,bottom))),(j*312,25))
            sheet.paste(canvas.crop((0,top,151,min(canvas.height,bottom))),(j*312+156,25))
        sheet.save(ROOT/f'qa-page-{page+1}.png')
    print(f'Saved {math.ceil(blocks/6)} all-chart source/reconstruction QA pages')

if __name__=='__main__':main()
