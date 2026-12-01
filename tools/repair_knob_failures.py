"""Audit and retry only the frozen knob-coverage/direction failure cohort.

No validation assertions are disabled. All source images are reused, and the
original failed outputs are retained under corpus/qa/knob-repair/before/.
"""
from pathlib import Path
import argparse
import contextlib
import hashlib
import io
import json
import shutil
import sys
import traceback

import build_corpus
import transcribe_continuous_chart as pipeline

PROJECT = Path(__file__).resolve().parents[1]
QA = PROJECT / 'corpus/qa/knob-repair'
REFERENCE = PROJECT / 'samples/bloomin-mxm/full/extract_knobs_full.py'
GEOMETRY = ['slams', 'knob_paths', 'knob_moves', 'knob_connections', 'issues']


def targets():
    frozen=QA/'targets.json'
    if frozen.exists():return build_corpus.read(frozen)['chart_keys']
    queue=PROJECT/'corpus/failure-queue.json'
    keys=[record['chart_key'] for record in build_corpus.read(queue)['records']
          if "assert kv['unrepresented_source_rows']" in record['status_record'].get('error', '')]
    build_corpus.save(frozen,{'failure_queue_sha256':build_corpus.sha256(queue),'chart_keys':keys})
    return keys


def retry():
    manifest = build_corpus.read(PROJECT/'corpus/manifest.json')
    by_key = {row['chart_key']: row for row in manifest['charts']}
    results=[]
    for key in targets():
        candidate=by_key[key]
        root=PROJECT/candidate['sample_dir']
        backup=QA/'before'/key
        backup.mkdir(parents=True,exist_ok=True)
        for name in ['knobs-full.json','knobs-validation.json','knob-traces-full.json']:
            if not (backup/name).exists():
                shutil.copy2(root/'full'/name,backup/name)
        result=build_corpus.process_chart(candidate)
        validation=build_corpus.read(root/'full/knobs-validation.json')
        traces=build_corpus.read(root/'full/knob-traces-full.json')['traces']
        knobs=build_corpus.read(root/'full/knobs-full.json')
        row={'chart_key':key,'status':result['status'],
             'unrepresented_source_rows':validation['unrepresented_source_rows'],
             'unresolved_slam_directions':validation['unresolved_slam_directions'],
             'reconstructed_split_rows':sum(len(t.get('reconstructed_split_rows',[])) for t in traces),
             'independently_resolved_slams':sum('direction_resolution' in s['quality'] for s in knobs['slams']),
             'remaining_issues':[i for i in knobs['issues'] if i['kind'] in ['unrepresented_alpha_rows','unresolved_slam_direction']],
             'error':result.get('error')}
        results.append(row)
        build_corpus.save(QA/'retry-report.json',{'reference_sha256':build_corpus.sha256(REFERENCE),'results':results})
        print(json.dumps(row,ensure_ascii=True),flush=True)
    return results


def regress():
    keys=[row['key'] for row in build_corpus.read(PROJECT/'benchmarks/2026-10-24-random-18-19/selection.json')['selected']]
    keys+=['bloomin-mxm','daisycutter-mxm','kamui-mxm','everlasting-message-ult','akasha-mxm','feels-seasickness-mxm']
    report=[]
    for key in keys:
        original=PROJECT/'samples'/key
        if not (original/'full/knobs-full.json').exists():continue
        destination=QA/'regression'/key
        destination.mkdir(parents=True,exist_ok=True)
        shutil.copy2(original/'full/calibration-full.json',destination/'calibration-full.json')
        baseline=build_corpus.read(original/'full/knobs-full.json')
        calibration=build_corpus.read(destination/'calibration-full.json')
        width,height=calibration['source_image_size'] if 'source_image_size' in calibration else __import__('PIL.Image',fromlist=['Image']).open(original/'source/lane.png').size
        code=REFERENCE.read_text(encoding='utf-8').replace('978',str(height)).replace('4570',str(width))
        code=code.replace('sdvxindex raster layers, chart 1889/5',baseline['source'])
        code=code.replace('    render_qa(mapper,data)','    # QA writes JSON only.')
        generated=destination/'extract_knobs_full.py'
        generated.write_text(code,encoding='utf-8')
        module=pipeline.load_module('knob_repair_regression_'+key.replace('-','_'),generated)
        module.ROOT,module.SOURCE=destination,original/'source'
        try:
            with contextlib.redirect_stdout(io.StringIO()):module.main()
            actual=build_corpus.read(destination/'knobs-full.json')
            validation=build_corpus.read(destination/'knobs-validation.json')
            differences={field:{'before_count':len(baseline[field]),'after_count':len(actual[field])}
                         for field in GEOMETRY if baseline[field]!=actual[field]}
            def geometry(data):
                return {field:[{k:v for k,v in event.items() if k!='quality'} for event in data[field]]
                        for field in GEOMETRY if field!='issues'}
            row={'chart_key':key,'geometry_and_quality_identical':not differences,
                           'geometry_identical':geometry(baseline)==geometry(actual),
                           'differences':differences,'unrepresented_source_rows':validation['unrepresented_source_rows'],
                           'unresolved_slam_directions':validation['unresolved_slam_directions']}
            if differences:
                before_reference=QA/'extract_knobs_full.before.py'
                before_destination=QA/'regression'/(key+'-before-reference')
                before_destination.mkdir(parents=True,exist_ok=True)
                shutil.copy2(destination/'calibration-full.json',before_destination/'calibration-full.json')
                before_code=before_reference.read_text(encoding='utf-8').replace('978',str(height)).replace('4570',str(width))
                before_code=before_code.replace('sdvxindex raster layers, chart 1889/5',baseline['source'])
                before_code=before_code.replace('    render_qa(mapper,data)','    # QA JSON only.')
                before_generated=before_destination/'extract_knobs_full.py'
                before_generated.write_text(before_code,encoding='utf-8')
                before_module=pipeline.load_module('knob_repair_before_'+key.replace('-','_'),before_generated)
                before_module.ROOT,before_module.SOURCE=before_destination,original/'source'
                with contextlib.redirect_stdout(io.StringIO()):before_module.main()
                before_data=build_corpus.read(before_destination/'knobs-full.json')
                row['before_reference_and_after_identical']=all(before_data[field]==actual[field] for field in GEOMETRY)
                row['historical_quality_difference']='Saved sample output differs from the common pre-patch reference; compare the reference before and after the repair separately.'
            report.append(row)
        except Exception:
            report.append({'chart_key':key,'error':traceback.format_exc()})
        print(json.dumps(report[-1],ensure_ascii=True),flush=True)
        build_corpus.save(QA/'regression-report.json',{'reference_sha256':build_corpus.sha256(REFERENCE),'results':report})
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['retry','regress'])
    args=parser.parse_args()
    QA.mkdir(parents=True,exist_ok=True)
    retry() if args.mode=='retry' else regress()
