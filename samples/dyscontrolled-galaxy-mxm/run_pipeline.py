"""Reproduce the locally saved PNG transcription and analysis (Python >=3.10, Pillow)."""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).parent
for file in ['full/calibration_full.py','full/extract_buttons_full.py','full/extract_knobs_full.py','full/assemble_chart.py','analyze_chart.py']:
    subprocess.run([sys.executable,str(ROOT/file)],check=True)
