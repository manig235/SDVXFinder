"""Rebuild all derived transcription and analysis outputs from the saved PNGs."""
from pathlib import Path
from PIL import Image
import subprocess,sys,json
P=Path(__file__).parent;S=P.parent
for name in ['calibration_full.py','extract_buttons_full.py','extract_knobs_full.py']:
 subprocess.run([sys.executable,'-X','utf8',str(P/name)],check=True)
im=Image.new('RGBA',Image.open(S/'source/lane.png').size,'#101114')
for name in ['lane','holds_normal','laser_left_normal','laser_right_normal','laser_left_icon_normal','laser_right_icon_normal','text_normal','buttons_normal']:
 im.alpha_composite(Image.open(S/'source'/(name+'.png')).convert('RGBA'))
im.save(S/'source-composite.png');im.crop((1905,0,2280,1050)).save(S/'evidence-bt-b-repeat.png');im.crop((0,0,695,1050)).save(S/'inspect-first.png')
for name in ['assemble_chart.py','analyze_chart.py']:
 subprocess.run([sys.executable,'-X','utf8',str(P/name)],check=True)
v=json.loads((S/'validation.json').read_text(encoding='utf8'))
assert not v['structural_errors']
assert v['buttons']['chip_count_matches_source']
assert v['buttons']['unassigned_chip_pixels']==v['buttons']['unassigned_hold_pixels']==0
assert v['knobs']['unrepresented_source_rows']==v['knobs']['unresolved_slam_directions']==0
print('All automatic assertions passed; raster and timing uncertainties remain documented.')
