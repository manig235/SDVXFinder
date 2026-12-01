const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {pathToFileURL} = require('node:url');
const {chromium} = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out = __dirname;
(async()=>{
  const report=JSON.parse(fs.readFileSync(path.join(out,'report.json'),'utf8'));
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  const page=await browser.newPage({viewport:{width:1440,height:1120},deviceScaleFactor:1});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(pathToFileURL(path.join(out,'report.html')).href);
  const snapshots=[];
  for(const cat of report.categories){
    await page.locator(`[data-cat="${cat.id}"]`).click();
    assert.equal(await page.locator('#title').textContent(),cat.label);
    assert.equal(await page.locator('.card').count(),cat.examples.length);
    assert.equal(await page.locator('svg.diagram').count(),cat.examples.length);
    assert.equal(await page.locator('[aria-selected="true"]').count(),1);
    assert(await page.locator('.diagram').evaluateAll(nodes=>nodes.every(n=>n.querySelectorAll('rect').length>0)));
    for(let i=0;i<cat.examples.length;i++){
      const r=cat.examples[i],lo=r.display_context.start.quarter_beat,hi=r.display_context.end.quarter_beat;
      const svg=page.locator('svg.diagram').nth(i);
      assert.equal(await svg.locator('.hold-start').count(),r.holds.filter(h=>h.start_q>=lo&&h.start_q<=hi).length,'all hold starts visible including range edges');
      assert.equal(await svg.locator('.hold-end').count(),r.holds.filter(h=>h.end_q>=lo&&h.end_q<=hi).length,'all hold ends visible including range edges');
    }
    if(cat.id==='boundary_offset'){
      assert.equal(await page.locator('.detail-diagram').count(),cat.examples.length);
      assert.equal(await page.locator('.boundary-summary').count(),cat.examples.length);
      assert(await page.locator('svg.diagram').evaluateAll(nodes=>nodes.every(n=>n.querySelectorAll('.hold-body.target-hold').length>0)));
      assert(await page.locator('.long-note-entry.target-entry').count()>=cat.examples.length);
    }
    await page.locator('#subtype').selectOption(cat.examples[0].subtype);
    assert.equal(await page.locator('.card').count(),cat.examples.filter(r=>r.subtype===cat.examples[0].subtype).length);
    await page.locator('#subtype').selectOption('');
    await page.locator('.card details').first().locator('summary').click();
    assert(await page.locator('.card table').first().isVisible());
    await page.locator('.card details').first().locator('summary').click();
    const screenshot=path.join(out,`qa-${cat.id}.png`);
    await page.screenshot({path:screenshot,fullPage:true});
    snapshots.push(path.basename(screenshot));
  }
  await page.setViewportSize({width:390,height:844});
  for(const cat of report.categories){
    await page.locator(`[data-cat="${cat.id}"]`).click();
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'mobile overflow: '+cat.id);
    const overlap=await page.locator('.card').evaluateAll(cards=>cards.some(c=>{const s=c.querySelector('.sequence').getBoundingClientRect(),h=c.querySelector('.cardhead').getBoundingClientRect();return s.top<h.bottom}));
    assert(!overlap,'mobile card overlap: '+cat.id);
  }
  await page.screenshot({path:path.join(out,'qa-mobile.png'),fullPage:true});
  assert.deepEqual(errors,[]);
  const result={status:'passed',categories:report.categories.length,desktop_cards_checked:report.categories.reduce((n,c)=>n+c.examples.length,0),mobile_width:390,page_errors:errors,snapshots};
  fs.writeFileSync(path.join(out,'browser-audit.json'),JSON.stringify(result,null,2)+'\n');
  await browser.close();
  console.log(JSON.stringify(result));
})().catch(e=>{console.error(e);process.exitCode=1});
