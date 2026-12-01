// Chart-only overlay: selection, search, comparison, and mobile layout.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base=process.argv[2]||'http://127.0.0.1:18766';
const output=path.resolve(__dirname,'../qa/overlay-trim-2026-10-25');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  const errors=[];
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(base);await page.waitForSelector('.song-card');
    await page.locator('#song-filter').fill('Dyscontrolled Galaxy');
    await page.locator('.difficulty-choice').filter({hasText:'MXM'}).first().click();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled&&document.querySelector('#chart-preview-columns canvas'));
    assert.equal(await page.locator('#mode-chart,#mode-sequence,#start,#end,#sequence').count(),0);
    assert.equal(await page.locator('#selected-meta').textContent(),'MXM 19.8');
    assert.equal(await page.locator('#chart-stats').textContent(),'BPM 161');
    await page.screenshot({path:path.join(output,'desktop.png')});

    // Choose 16:0 -> 16:2 through real pointer events, without numeric inputs.
    await page.locator('#view-selection').click();
    await page.locator('#selection-snap').selectOption('0.25');
    const points=await page.locator('#chart-preview-columns canvas').evaluateAll(nodes=>{
      const canvas=nodes.find(c=>c.chartData.measures.some(m=>m[0]===16));
      const d=canvas.chartData,box=canvas.getBoundingClientRect();
      const m=d.measures.find(m=>m[0]===16),height=d.measures.reduce((h,m)=>h+m[2]*m[3],0);
      const y=q=>{let bottom=height;for(const row of d.measures){if(q<=row[1]+row[2])return bottom-(q-row[1])*row[3];bottom-=row[2]*row[3];}return 0;};
      return [0,2].map(offset=>({x:box.left+96,y:Math.min(box.bottom-2,box.top+y(m[1]+offset)*box.height/height)}));
    });
    await page.mouse.click(points[0].x,points[0].y);
    assert.equal(await page.locator('#submit').isDisabled(),true);
    await page.mouse.click(points[1].x,points[1].y);
    assert.equal(await page.locator('#submit').isEnabled(),true);
    assert((await page.locator('#preview-info').textContent()).startsWith('16:0 → 16:2'));
    await page.locator('.options summary').click();
    await page.locator('#same-song').check();
    const response=page.waitForResponse(r=>r.url().endsWith('/api/search'));
    await page.locator('#submit').click();
    const search=await response,result=await search.json(),request=search.request().postDataJSON();
    assert.equal(request.mode,'chart');assert.equal(request.start,'16:0');assert.equal(request.end,'16:2');
    assert(result.results.length>0);
    await page.waitForSelector('.result-card');
    const firstResult=page.locator('.result-item').first();
    assert.equal(await firstResult.locator('.song-card').count(),1);
    assert.equal(await firstResult.locator('.difficulty-choice').count(),1);
    assert.equal(await firstResult.locator('details,.tags,.result-position,.result-metrics').count(),0);
    assert((await firstResult.locator('.result-footer').textContent()).startsWith('속도 비율 '));
    await page.locator('#results').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(output,'results.png')});
    await firstResult.getByRole('button',{name:'비교',exact:true}).click();
    await page.waitForSelector('#compare-query-chart canvas');await page.waitForSelector('#compare-candidate-chart canvas');
    await page.locator('#comparison-close').click();
    await page.locator('.result-card .song-title').first().click();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled&&document.activeElement.id==='selected-title');
    const candidate=result.results[0].candidate;
    assert((await page.locator('#preview-info').textContent()).startsWith(`${candidate.start.measure}:${candidate.start.beat_offset} → ${candidate.end.measure}:${candidate.end.beat_offset}`));
    await page.keyboard.press('Escape');assert.equal(await page.locator('#editor-dialog').isVisible(),false);
    assert.equal(await page.locator('#song-filter').inputValue(),'Dyscontrolled Galaxy');

    const mobile=await browser.newPage({viewport:{width:390,height:844},reducedMotion:'reduce'});
    mobile.on('pageerror',e=>errors.push(e.message));
    await mobile.goto(base);await mobile.waitForSelector('.difficulty-choice');await mobile.locator('.difficulty-choice').first().click();
    await mobile.waitForFunction(()=>!document.querySelector('#submit').disabled);
    assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert((await mobile.locator('#chart-preview-scroll').boundingBox()).height>350);
    assert(await mobile.locator('#library-back').isVisible());assert(await mobile.locator('#submit').isVisible());
    await mobile.screenshot({path:path.join(output,'mobile.png')});
    // Render the same real response at phone width and exercise its comparison button.
    await mobile.evaluate(data=>showResults(data),result);
    await mobile.locator('#results').scrollIntoViewIfNeeded();
    assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert.equal(await mobile.locator('#result-list').evaluate(n=>n.scrollWidth>n.clientWidth),false);
    await mobile.screenshot({path:path.join(output,'mobile-results.png')});
    await mobile.locator('.result-item').first().getByRole('button',{name:'비교',exact:true}).click();
    await mobile.waitForSelector('#compare-candidate-chart canvas');
    await mobile.locator('#library-back').click();assert.equal(await mobile.locator('#editor-dialog').isVisible(),false);
    assert.deepEqual(errors,[]);
    const audit={status:'passed',url:base,pointerRange:'16:0 -> 16:2',numericInputsRemoved:true,searchMatches:result.metrics.matches_before_limit,resultSongCards:true,comparison:true,resultRangeNavigation:true,escape:true,mobile:true,mobileResultComparison:true,errors};
    fs.writeFileSync(path.join(output,'browser-audit.json'),JSON.stringify(audit,null,2));console.log(JSON.stringify(audit));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
