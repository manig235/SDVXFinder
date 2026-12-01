/* Independent, read-only evidence DB and real-browser report audit.
 * Usage: node tools/check_db_report.cjs
 * Optional: SDVX_PYTHON, SDVX_PLAYWRIGHT_MODULE, SDVX_BROWSER.
 * Writes only db/audit-database.json and db/report-qa*.png.
 */
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const output = path.join(root, 'db');
const python = process.env.SDVX_PYTHON || 'python';
const databaseFile = execFileSync(python, ['-c', 'from tools.database_paths import ROOT,database_path; print(database_path(ROOT/"db/sdvx-patterns.sqlite"))'], {cwd:root, encoding:'utf8'}).trim();
const databaseCheck = String.raw`
import hashlib,json,math,sqlite3,sys
from pathlib import Path
from collections import Counter
root=Path(sys.argv[1]);sys.path.insert(0,str(root/'tools'))
from chart_metrics import measure_metrics
from database_paths import database_path,sqlite_uri
keys=['daisycutter-mxm','dyscontrolled-galaxy-mxm','bi-mxm','chrono-diver-pendulums-mxm']
kinds={'chips':'chip','holds':'hold','slams':'slam','knob_paths':'knob_path','knob_moves':'knob_move','knob_connections':'knob_connection'}
con=sqlite3.connect(sqlite_uri(database_path(root/'db/sdvx-patterns.sqlite')),uri=True)
con.row_factory=sqlite3.Row
errors=[];summaries=[];checks=Counter()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def check(ok,kind,**context):
    checks[kind]+=1
    if not ok:errors.append({'check':kind,**context})
def equal(actual,expected,kind,**context):check(actual==expected,kind,**context)
def endpoints(kind,e):
    if kind in ('chip','slam'):return e,e
    if kind=='knob_path':return e['points'][0],e['points'][-1]
    return e['start'],e['end']
integrity=con.execute('PRAGMA integrity_check').fetchone()[0]
fk=[dict(r) for r in con.execute('PRAGMA foreign_key_check')]
equal(integrity,'ok','sqlite_integrity');equal(fk,[],'sqlite_foreign_keys')
dbkeys=[r[0] for r in con.execute('SELECT chart_key FROM charts ORDER BY id')]
equal(dbkeys,keys,'chart_keys')
for key in keys:
    prefix=root/'samples'/key;chart=read(prefix/'full/chart-full.json');metrics=read(prefix/'metrics.json')
    row=con.execute('SELECT * FROM charts WHERE chart_key=?',(key,)).fetchone();cid=row['id']
    equal(json.loads(row['chart_json']),chart,'whole_chart_lossless',chart=key)
    equal(json.loads(row['metadata_json']),read(prefix/'song.json'),'metadata_lossless',chart=key)
    equal(json.loads(row['analysis_json']),read(prefix/'analysis.json'),'analysis_lossless',chart=key)
    equal(metrics,measure_metrics(chart),'metrics_file_reproducible',chart=key)
    measuremap={m['measure']:m for m in chart['measures']}
    mrows=list(con.execute('SELECT * FROM measures WHERE chart_id=? ORDER BY number',(cid,)))
    equal(len(mrows),len(measuremap),'measure_count',chart=key)
    for m in mrows:
        original=measuremap[m['number']]
        equal(json.loads(m['raw_json']),original,'measure_lossless',chart=key,measure=m['number'])
        equal((m['start_q'],m['length_q']),(original['quarter_beat_start'],original['beats_per_measure']),'measure_columns',chart=key,measure=m['number'])
    tempos=sorted(chart['tempo_events'],key=lambda t:t['quarter_beat'])
    def seconds(beat):
        total=0
        for i,t in enumerate(tempos):
            if beat<=t['quarter_beat']:break
            finish=min(beat,tempos[i+1]['quarter_beat'] if i+1<len(tempos) else beat)
            total+=(finish-t['quarter_beat'])*60/t['bpm']
        return total
    trows=list(con.execute('SELECT * FROM tempo_events WHERE chart_id=? ORDER BY seq',(cid,)))
    equal([json.loads(t['raw_json']) for t in trows],chart['tempo_events'],'tempo_lossless',chart=key)
    all_events={e['id']:(kind,e) for plural,kind in kinds.items() for e in chart[plural]}
    equal(len(all_events),sum(len(chart[k]) for k in kinds),'unique_event_ids',chart=key)
    erows=list(con.execute('SELECT * FROM events WHERE chart_id=?',(cid,)))
    equal(len(erows),len(all_events),'event_count',chart=key)
    pointcount=0
    for e in erows:
        original=all_events.get(e['id']);check(original is not None,'event_id_exists',chart=key,event=e['id'])
        if original is None:continue
        kind,original=original;a,z=endpoints(kind,original)
        equal(json.loads(e['raw_json']),original,'event_geometry_quality_provenance_lossless',chart=key,event=e['id'])
        equal((e['kind'],e['lane'],e['knob'],e['start_measure'],e['start_beat'],e['start_q'],e['end_measure'],e['end_beat'],e['end_q'],e['direction']),
              (kind,original.get('lane'),original.get('knob'),a['measure'],a['beat_offset'],a['quarter_beat'],z['measure'],z['beat_offset'],z['quarter_beat'],original.get('direction')),'event_columns',chart=key,event=e['id'])
        points=original['points'] if kind=='knob_path' else ([a] if kind in ('chip','slam') else [a,z])
        for p in points:
            m=measuremap.get(p['measure']);context={'chart':key,'event':e['id']}
            check(m is not None,'point_measure_exists',**context)
            check(all(math.isfinite(p[f]) for f in ['quarter_beat','beat_offset','seconds_from_chart_start']),'point_finite_time',**context)
            if m:
                check(-1e-6<=p['beat_offset']<=m['beats_per_measure']+1e-5,'point_measure_bounds',**context)
                check(abs(m['quarter_beat_start']+p['beat_offset']-p['quarter_beat'])<=2e-5,'point_measure_time',**context)
            check(abs(seconds(p['quarter_beat'])-p['seconds_from_chart_start'])<=2e-5,'point_tempo_integral',**context)
        if kind not in ('chip','slam'):check(z['quarter_beat']>a['quarter_beat'],'event_positive_duration',chart=key,event=e['id'])
        if kind=='knob_path':
            krows=list(con.execute('SELECT * FROM knob_points WHERE chart_id=? AND path_id=? ORDER BY seq',(cid,e['id'])))
            equal([json.loads(p['raw_json']) for p in krows],original['points'],'knob_points_lossless',chart=key,event=e['id'])
            equal([p['seq'] for p in krows],list(range(len(krows))),'knob_points_sequence',chart=key,event=e['id'])
            pointcount+=len(krows)
            check(all(y['quarter_beat']>x['quarter_beat'] for x,y in zip(original['points'],original['points'][1:])),'knob_points_time_order',chart=key,event=e['id'])
            for p,kp in zip(original['points'],krows):equal((kp['measure'],kp['beat_offset'],kp['quarter_beat'],kp['position']),(p['measure'],p['beat_offset'],p['quarter_beat'],p['position']),'knob_point_columns',chart=key,event=e['id'])
        if kind=='knob_move':check(original.get('path_id') in all_events and all_events[original['path_id']][0]=='knob_path','move_path_reference',chart=key,event=e['id'])
        if kind=='knob_connection':
            for field,expected_kind in [('path_ids','knob_path'),('slam_ids','slam')]:
                for ref in original.get(field,[]):check(ref in all_events and all_events[ref][0]==expected_kind and all_events[ref][1].get('knob')==original['knob'],'connection_reference',chart=key,event=e['id'],reference=ref)
    equal(pointcount,con.execute('SELECT COUNT(*) FROM knob_points WHERE chart_id=?',(cid,)).fetchone()[0],'knob_point_count',chart=key)
    frows=list(con.execute('SELECT * FROM measure_features WHERE chart_id=? ORDER BY measure',(cid,)))
    equal([json.loads(r['raw_json']) for r in frows],metrics['per_measure'],'feature_lossless',chart=key)
    taps=[(e['quarter_beat'],e['lane'],'chip',e['id']) for e in chart['chips']]+[(e['start']['quarter_beat'],e['lane'],'hold',e['id']) for e in chart['holds']]
    for f in frows:
        m=measuremap[f['measure']];lo=m['quarter_beat_start'];hi=lo+m['beats_per_measure']
        local=[t for t in taps if lo-1e-5<=t[0]<hi-1e-5]
        slams=[s for s in chart['slams'] if lo-1e-5<=s['quarter_beat']<hi-1e-5]
        moves=[v for v in chart['knob_moves'] if v['start']['quarter_beat']<hi-1e-5 and v['end']['quarter_beat']>lo+1e-5]
        onset_counts=Counter(round(t[0],6) for t in local)
        independent={'chip_count':sum(t[2]=='chip' for t in local),'hold_start_count':sum(t[2]=='hold' for t in local),'button_start_count':len(local),'onset_count':len(onset_counts),'slam_count':len(slams),'max_chord':max(onset_counts.values(),default=0),'button_start_rate':round(len(local)/(seconds(hi)-seconds(lo)),6),
           'button_move_count':sum(any(v['start']['quarter_beat']-1e-5<=t[0]<=v['end']['quarter_beat']+1e-5 for v in moves) for t in local),
           'button_slam_count':sum(any(abs(s['quarter_beat']-t[0])<=1/24+1e-5 for s in chart['slams']) for t in local)}
        equal({k:f[k] for k in independent},independent,'independent_measure_features',chart=key,measure=f['measure'])
    analysis=read(prefix/'analysis.json')
    originals=analysis.get('observations',analysis.get('sections',analysis.get('features',analysis.get('patterns',[]))))
    expected_patterns=[]
    for index,item in enumerate(originals,1):
        measures=item.get('measures',[])
        spans=measures if measures and isinstance(measures[0],list) else [measures]
        for range_index,span in enumerate(spans):
            start=item.get('start_measure',span[0] if span else None)
            end=item.get('end_measure',span[-1] if span else start)
            pid=item.get('id','observation-%03d'%index)+('-range-%d'%(range_index+1) if len(spans)>1 else '')
            status=item.get('status',analysis.get('review_status',analysis.get('status','pending_user')))
            expected_patterns.append((pid,start,end,item.get('primary','미분류'),item.get('secondary',[]),item,status))
    prows=list(con.execute('SELECT * FROM patterns WHERE chart_id=? ORDER BY id',(cid,)))
    actual_patterns=[(p['id'],p['start_measure'],p['end_measure'],p['primary_label'],json.loads(p['secondary_json']),json.loads(p['evidence_json']),p['status']) for p in prows]
    equal(actual_patterns,sorted(expected_patterns,key=lambda p:p[0]),'patterns_labels_evidence_status_lossless',chart=key)
    for p in prows:
        check(p['start_measure'] in measuremap and p['end_measure'] in measuremap and p['start_measure']<=p['end_measure'],'pattern_range',chart=key,pattern=p['id'])
    source_rows=list(con.execute('SELECT * FROM sources WHERE chart_id=?',(cid,)))
    equal(sorted(s['path'] for s in source_rows),sorted(str(p.relative_to(root)).replace('\\','/') for p in (prefix/'source').glob('*.png')),'source_inventory_complete',chart=key)
    for source in source_rows:
        p=root/source['path'];data=p.read_bytes()
        equal((hashlib.sha256(data).hexdigest(),len(data)),(source['sha256'],source['bytes']),'source_sha256_and_bytes',chart=key,path=source['path'])
    summaries.append({'key':key,'event_counts':dict(Counter(e['kind'] for e in erows)),'measures':len(mrows),'knob_points':pointcount,'sources':len(source_rows),'button_starts':len(taps)})
queries=[];statement=''
for line in (root/'db/queries.sql').read_text(encoding='utf-8').splitlines(True):
    statement+=line
    if sqlite3.complete_statement(statement):
        cursor=con.execute(statement);rows=cursor.fetchall();queries.append({'index':len(queries)+1,'row_count':len(rows),'columns':[c[0] for c in cursor.description]});statement=''
check(not statement.strip(),'sql_queries_complete')
equal(len(queries),5,'sql_example_count')
counts={r[0]:con.execute('SELECT COUNT(*) FROM '+r[0]).fetchone()[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}
con.close()
print(json.dumps({'status':'pass' if not errors else 'fail','sqlite_integrity':integrity,'foreign_key_errors':fk,'table_counts':counts,'charts':summaries,'checks':dict(checks),'query_examples':queries,'error_count':len(errors),'errors':errors[:100]},ensure_ascii=False))
`;
function sha(file) {return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');}
function snapshot() {
  const names=['db/sdvx-patterns.sqlite','db/report.html','db/queries.sql','tools/build_chart_db.py','tools/chart_metrics.py','tools/db-report-template.html',...['daisycutter-mxm','dyscontrolled-galaxy-mxm','bi-mxm','chrono-diver-pendulums-mxm'].flatMap(k=>[`samples/${k}/full/chart-full.json`,`samples/${k}/song.json`,`samples/${k}/analysis.json`,`samples/${k}/metrics.json`])];
  return Object.fromEntries(names.map(p=>[p,sha(p === 'db/sdvx-patterns.sqlite' ? databaseFile : path.join(root,p))]));
}
async function browserCheck() {
  const playwright = require(process.env.SDVX_PLAYWRIGHT_MODULE || 'C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
  const executablePath=process.env.SDVX_BROWSER || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
  const browser=await playwright.chromium.launch({headless:true,executablePath});
  const page=await browser.newPage({viewport:{width:1440,height:1080},deviceScaleFactor:1});
  const errors=[],charts=[];page.on('pageerror',e=>errors.push(String(e)));page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
  try {
    await page.goto(pathToFileURL(path.join(output,'report.html')).href,{waitUntil:'load'});
    const data=await page.evaluate(()=>DATA);
    assert.equal(data.length,4);assert.equal(await page.locator('.card').count(),4);
    const axes=['button_start_rate','slam_count','button_move_count','button_slam_count'];
    for(let i=0;i<data.length;i++) {
      await page.locator('.card').nth(i).click();
      assert.equal(await page.locator('.card.active').count(),1);
      assert.equal(await page.locator('#title').innerText(),data[i].title+' MXM');
      assert.equal(await page.locator('#rows tr').count(),data[i].rows.length);
      const linked=await page.locator('#events').getAttribute('href');
      assert.equal(linked,'../samples/'+data[i].key+'/full/chart-full.json');
      const source=JSON.parse(fs.readFileSync(path.join(root,'samples',data[i].key,'full/chart-full.json'),'utf8'));
      const metrics=JSON.parse(fs.readFileSync(path.join(root,'samples',data[i].key,'metrics.json'),'utf8'));
      assert.deepEqual(data[i].rows,metrics.per_measure);
      assert.deepEqual(data[i].repetitions,metrics.same_lane_repetitions.slice(0,5));
      assert.deepEqual(data[i].trills,metrics.singleton_trills.slice(0,5));
      assert.deepEqual(data[i].totals,metrics.totals);
      assert.deepEqual(data[i].bpm,[...new Set(source.tempo_events.map(t=>t.bpm))].sort((a,b)=>a-b));
      assert.equal(data[i].level,source.displayed_level);
      assert.equal(await page.locator('#source').getAttribute('href'),source.source_url);
      for(const k of Object.keys(data[i].counts))assert.equal(data[i].counts[k],source[k].length);
      const box=await page.locator('#plot').boundingBox();
      for(const axis of axes) {
        await page.selectOption('#metric',axis);
        assert.equal(await page.locator('#metric').inputValue(),axis);
        const index=Math.floor(data[i].rows.length/2);
        const x=box.x+40+(index+0.5)*(box.width-48)/data[i].rows.length;
        await page.mouse.move(x,box.y+100);
        const text=await page.locator('#reading').innerText();
        assert.ok(text.startsWith(data[i].rows[index].measure+'마디 · '),text);
      }
      const chosen=Math.min(16,data[i].rows.length-1);
      await page.locator('#rows tr').nth(chosen).click();
      const reading=await page.locator('#reading').innerText();
      assert.ok(reading.startsWith(data[i].rows[chosen].measure+'마디 · '),reading);
      assert.ok(reading.includes('버튼 '+data[i].rows[chosen].button_start_count+'입력'),reading);
      await page.locator('#title').scrollIntoViewIfNeeded();
      const screenshot='report-qa-'+data[i].key+'.png';
      await page.screenshot({path:path.join(output,screenshot),fullPage:true});
      charts.push({key:data[i].key,selection:true,metric_axes:axes,hover:true,row_selection:true,rows:data[i].rows.length,embedded_data_matches_source:true,screenshot});
    }
    await page.setViewportSize({width:390,height:844});
    await page.locator('.card').first().click();
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
    assert.equal(overflow,false);
    await page.screenshot({path:path.join(output,'report-qa-mobile.png'),fullPage:true});
    return {status:errors.length?'fail':'pass',browser:await browser.version(),headless:true,source:'local file URL',chart_interactions:charts,javascript_errors:errors,mobile:{width:390,height:844,horizontal_document_overflow:overflow,screenshot:'report-qa-mobile.png'}};
  } finally {await browser.close();}
}
(async()=>{
  const before=snapshot();
  const audit={schema_version:'1.0.0',date:'2026-10-24',timezone:'Asia/Seoul',scope:'Independent normalized/raw preservation, time, metrics, SQL and actual report interaction QA; this does not validate difficulty or raster interpretation.',reproduce:'node tools/check_db_report.cjs',started_utc:new Date().toISOString(),input_sha256:before};
  try {audit.database=JSON.parse(execFileSync(python,['-c',databaseCheck,root],{encoding:'utf8',maxBuffer:32*1024*1024}));}catch(e){audit.database={status:'fail',error:String(e),stderr:String(e.stderr||'')};}
  try {audit.viewer=await browserCheck();}catch(e){audit.viewer={status:'fail',error:String(e),stack:e.stack};}
  const after=snapshot();audit.changed_during_audit=Object.keys(before).filter(k=>before[k]!==after[k]);
  audit.status=audit.database.status==='pass'&&audit.viewer.status==='pass'&&!audit.changed_during_audit.length?'pass':'fail';
  audit.completed_utc=new Date().toISOString();
  fs.writeFileSync(path.join(output,'audit-database.json'),JSON.stringify(audit,null,2)+'\n');
  console.log(JSON.stringify({status:audit.status,database:audit.database.status,viewer:audit.viewer.status,database_errors:audit.database.error_count,viewer_error:audit.viewer.error,changed_during_audit:audit.changed_during_audit,output:'db/audit-database.json'}));
  process.exitCode=audit.status==='pass'?0:1;
})().catch(e=>{console.error(e);process.exitCode=1;});
