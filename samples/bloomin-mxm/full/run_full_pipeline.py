"""Rebuild from local source PNGs and check all stored outputs."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys

ROOT=Path(__file__).parent
STEPS=['calibration_full.py','extract_buttons_full.py','extract_knobs_full.py',
       'assemble_chart.py','analyze_workload_full.py','validate_full.py','build_full_review.py']


def main():
    env={**os.environ,'PYTHONIOENCODING':'utf-8'}
    for script in STEPS:
        result=subprocess.run([sys.executable,str(ROOT/script)],cwd=ROOT,env=env,capture_output=True,text=True,encoding='utf-8')
        if result.returncode:
            print(result.stdout);print(result.stderr,file=sys.stderr)
            raise RuntimeError(f'Pipeline step failed: {script}')
        print(script+' OK')
    outputs=['chart-full.json','chart-full.schema.json','calibration-full.json','buttons-full.json',
             'raw-buttons-full.json','knobs-full.json','knob-traces-full.json','workload-features.json',
             'difficulty-evaluation-template.json','validation-final.json','audit-001-080.json','audit-081-135.json']
    manifest={'schema_version':'1.0.0','chart':"Bl∞min' MXM20",'primary_file':'chart-full.json',
              'rebuild_command':'python run_full_pipeline.py','source_files_directory':'../source',
              'status':'image_transcribed_pending_user_review',
              'difficulty_prediction_accuracy_measured':False,
              'files':[{'path':name,'bytes':(ROOT/name).stat().st_size,'sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest()} for name in outputs],
              'pipeline_scripts':STEPS}
    (ROOT/'dataset-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('dataset-manifest.json saved')


if __name__=='__main__':main()
