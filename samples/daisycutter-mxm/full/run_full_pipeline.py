"""Rebuild every derived event/analysis file from the retained source layers."""
from pathlib import Path
import json
import hashlib
import subprocess
import sys

ROOT=Path(__file__).parent
STEPS=['calibration_full.py','extract_buttons_full.py','extract_knobs_full.py','assemble_chart.py','render_qa.py']

def main():
    for step in STEPS:
        subprocess.run([sys.executable,str(ROOT/step)],check=True)
    names=['calibration-full.json','raw-buttons-full.json','buttons-full.json','knobs-full.json','knob-traces-full.json','chart-full.json','knob-simplification.json','validation-full.json']
    manifest={'chart':'Daisycutter MXM','status':'full_raster_transcription_pending_human_review',
        'source_manifest':'../source/manifest.json','rebuild':'python full/run_full_pipeline.py',
        'scripts':STEPS,'files':[{'path':n,'sha256':hashlib.sha256((ROOT/n).read_bytes()).hexdigest(),'bytes':(ROOT/n).stat().st_size} for n in names]}
    (ROOT/'dataset-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')

if __name__=='__main__':main()
