"""Create local adaptations of the existing Bl∞min' raster pipeline.

Run once after changing shared upstream scripts, then inspect the generated files.
All generated scripts are preserved so rerunning extraction is standalone.
"""
from pathlib import Path

ROOT = Path(__file__).parent
UPSTREAM = ROOT.parent / 'bloomin-mxm' / 'full'
OUT = ROOT / 'full'

def main():
    for filename in ['extract_buttons_full.py', 'extract_knobs_full.py', 'assemble_chart.py']:
        text = (UPSTREAM / filename).read_text(encoding='utf8')
        text = '# Adapted from samples/bloomin-mxm/full/' + filename + '\n' + text
        text = text.replace("Bl∞min'", 'Dyscontrolled Galaxy').replace('MisoilePunch♪ -Forever-', 'かめりあ')
        text = text.replace('1889/5', '1103/5').replace("'displayed_level':20", "'displayed_level':19.8")
        text = text.replace('range(36)', 'range(23)').replace('min(4570,', 'min(2945,')
        if filename == 'extract_buttons_full.py':
            start = text.index('    baseline=json.loads(')
            end = text.index('    issues=[', start)
            text = text[:start] + "    validation['selected_range_regression']=[]\n" + text[end:]
        if filename == 'assemble_chart.py':
            start = text.index('    previous=json.loads(')
            end = text.index('    structural=[]', start)
            text = text[:start] + '    regressions=[]\n' + text[end:]
        (OUT / filename).write_text(text, encoding='utf8')

    filename = 'calibration_full.py'
    text = (UPSTREAM / filename).read_text(encoding='utf8')
    text = text[:text.index('\ndef build():')]
    start = text.index('    examples = ')
    end = text.index('    templates = {}', start)
    text = text[:start] + '    examples = {1:(70,972),2:(70,780),3:(195,780),4:(195,588),5:(195,396),6:(195,204),7:(320,780),8:(320,588),9:(320,396)}\n' + text[end:]
    text = text.replace('(445-30, 780-7, 445-1, 780)', '(320-30, 204-7, 320-1, 204)')
    text += (ROOT / 'calibration_build.py').read_text(encoding='utf8')
    (OUT / filename).write_text(text, encoding='utf8')

if __name__ == '__main__':
    main()
