// End-to-end checks against a running local server and the current real catalog.
// node search_index/tests/check_web_features.cjs http://127.0.0.1:18768
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const output = path.resolve(__dirname, '..');
(async () => {
  const browser = await chromium.launch({headless:true, executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1100}});
    const errors=[];
    page.on('pageerror', e=>errors.push(e.message));
    const base = process.argv[2] || 'http://127.0.0.1:18768';
    await page.goto(base);
    await page.waitForSelector('.pattern-card');
    await page.waitForSelector('#chart-preview-columns canvas');

    await page.getByRole('button',{name:'상하트릴',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#pattern-term').value==='상하트릴' && document.querySelector('#pattern-list .tag:last-child')?.textContent==='상하트릴');
    assert(Number((await page.locator('#pattern-count').textContent()).replace(/[^0-9]/g,''))>0);
    await page.locator('#pattern-next').click();
    await page.waitForFunction(()=>document.querySelector('#pattern-page').textContent.startsWith('13–'));
    await page.getByRole('button',{name:'FX가 섞인 왕복계단',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#pattern-list .tag:last-child')?.textContent.includes('왕복계단'));
    assert(await page.locator('#pattern-list .primary-tag').evaluateAll(nodes=>nodes.every(n=>n.textContent.includes('FX'))));
    await page.locator('#pattern-list button').filter({hasText:'구절 선택'}).first().click();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled);
    assert.notEqual(await page.locator('#selected-title').textContent(),'Dyscontrolled Galaxy');

    // A known real phrase has repeat matches and a nontrivial hold/FX context.
    await page.locator('#song-filter').fill('Dyscontrolled Galaxy');
    await page.locator('#chart-list .chart-item').filter({hasText:'MXM'}).first().click();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled);
    await page.locator('#selection-snap').selectOption('0.25');
    await page.locator('#chart-preview-scroll').scrollIntoViewIfNeeded();
    const points = await page.locator('#chart-preview-columns canvas').first().evaluate(canvas=>{
      const d=canvas.chartData, box=canvas.getBoundingClientRect();
      const m=d.measures[0], height=d.measures.reduce((h,m)=>h+m[2]*m[3],0);
      return {x:box.left+96,y1:box.bottom-.5*m[3]/height*box.height,y2:box.bottom-1.5*m[3]/height*box.height};
    });
    await page.mouse.move(points.x,points.y1);await page.mouse.down();
    await page.mouse.move(points.x,points.y2,{steps:8});await page.mouse.up();
    assert.equal(await page.locator('#start').inputValue(),'16:0.5');
    assert.equal(await page.locator('#end').inputValue(),'16:1.5');
    // Reverse drags must produce the same ordered range.
    await page.mouse.move(points.x,points.y2);await page.mouse.down();
    await page.mouse.move(points.x,points.y1,{steps:8});await page.mouse.up();
    assert.equal(await page.locator('#start').inputValue(),'16:0.5');
    assert.equal(await page.locator('#end').inputValue(),'16:1.5');
    await page.mouse.click(points.x,points.y1);
    assert.equal(await page.locator('#start').inputValue(),'16:0.5');
    assert(Number((await page.locator('#end').inputValue()).split(':')[1])>.5);
    // Select through two independently rendered columns.
    await page.locator('#start').fill('16:0');await page.locator('#end').fill('24:0');await page.locator('#preview').click();
    await page.waitForFunction(()=>document.querySelectorAll('#chart-preview-columns canvas').length===2);
    await page.locator('#chart-preview-scroll').scrollIntoViewIfNeeded();
    const cross=await page.locator('#chart-preview-columns canvas').evaluateAll(canvases=>canvases.map(canvas=>{
      const d=canvas.chartData,b=canvas.getBoundingClientRect(),m=d.measures[0],h=d.measures.reduce((h,m)=>h+m[2]*m[3],0);
      return {x:b.left+96,y:b.bottom-.5*m[3]/h*b.height};
    }));
    await page.mouse.move(cross[0].x,cross[0].y);await page.mouse.down();
    await page.mouse.move(cross[1].x,cross[1].y,{steps:12});await page.mouse.up();
    assert.equal(await page.locator('#start').inputValue(),'16:0.5');assert.equal(await page.locator('#end').inputValue(),'20:0.5');
    await page.locator('#start').fill('16:0.5');await page.locator('#end').fill('16:1.5');await page.locator('#preview').click();
    await page.locator('#save-favorite').click();await page.locator('#save-practice').click();
    assert.equal(await page.locator('.saved-row').count(),1);
    await page.locator('.saved-row input[placeholder="연습 메모"]').fill('홀드와 FX 타이밍 연습');
    await page.locator('.saved-row input[placeholder="연습 메모"]').press('Tab');
    await page.getByLabel('연습 완료',{exact:true}).check();
    await page.reload();await page.waitForSelector('#chart-preview-columns canvas');
    assert.equal(await page.locator('.saved-row input[placeholder="연습 메모"]').inputValue(),'홀드와 FX 타이밍 연습');
    assert(await page.getByLabel('연습 완료',{exact:true}).isChecked());
    await page.getByRole('button',{name:'구절 열기',exact:true}).click();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled);
    assert.equal(await page.locator('#start').inputValue(),'16:0.5');
    const downloadPromise=page.waitForEvent('download');await page.locator('#saved-export').click();
    const backup=await downloadPromise, backupPath=path.join(output,'web-features-test-backup.json');await backup.saveAs(backupPath);
    await page.getByRole('button',{name:'목록에서 제거',exact:true}).click();assert.equal(await page.locator('.saved-row').count(),0);
    await page.locator('#saved-import').setInputFiles(backupPath);await page.waitForSelector('.saved-row');
    assert.equal(await page.locator('.saved-row input[placeholder="연습 메모"]').inputValue(),'홀드와 FX 타이밍 연습');

    await page.locator('#start').fill('16:0');await page.locator('#end').fill('17:0');
    await page.locator('#same-song').check();await page.locator('#submit').click();
    await page.waitForSelector('.result-card',{timeout:60000});
    await page.locator('.result-card').first().getByRole('button',{name:'원본과 나란히 비교'}).click();
    await page.waitForSelector('#compare-candidate-chart canvas');
    assert(await page.locator('#compare-query-chart canvas').count()>0);
    assert((await page.locator('#compare-query-meta').textContent()).includes('16분 간격 환산'));
    await page.locator('#comparison').screenshot({path:path.join(output,'web-features-comparison.png')});
    await page.locator('.result-card').first().getByRole('button',{name:'＋ 연습 목록',exact:true}).click();
    assert.equal(await page.locator('.saved-row').count(),2);

    // A direct sequence also needs a drawable reference in the comparison.
    await page.locator('#mode-sequence').click();await page.locator('#sequence').fill('A B C D');
    await page.locator('#submit').click();
    await page.waitForFunction(()=>document.querySelector('#result-summary').textContent.includes('Explicit sequence'),null,{timeout:60000});
    await page.locator('.result-card').first().getByRole('button',{name:'원본과 나란히 비교'}).click();
    await page.waitForFunction(()=>document.querySelector('#comparison-status').textContent.startsWith('BT·FX·홀드'));
    assert((await page.locator('#compare-query-title').textContent()).includes('Explicit sequence'));
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'mobile page overflows');
    await page.locator('#comparison').screenshot({path:path.join(output,'web-features-mobile.png')});
    assert.deepEqual(errors,[]);
    const report={status:'passed',checks:['pattern name and compound filters','pagination','classification to chart','click, forward/reverse drag and cross-column selection','favorite/practice deduplication','memo/completion persistence after reload','backup export and merge import','result save','real-chart and direct-sequence comparison','390px mobile layout'],page_errors:errors};
    fs.writeFileSync(path.join(output,'web-features-browser-audit.json'),JSON.stringify(report,null,2)+'\n');
    console.log(JSON.stringify(report));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
