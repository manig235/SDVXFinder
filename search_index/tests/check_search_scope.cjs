const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1000}}), errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(process.argv[2]||'http://127.0.0.1:18768/');
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled);
    await page.locator('#start').fill('16:0');await page.locator('#end').fill('16:2');
    await page.locator('#same-song').uncheck();await page.locator('#submit').click();
    await page.getByRole('button',{name:'같은 곡의 다른 구절도 검색',exact:true}).waitFor();
    assert((await page.locator('#result-summary').textContent()).includes('같은 곡 전체 제외'));
    assert((await page.locator('#result-list h3').textContent()).startsWith('다른 곡에서'));
    // Retry uses the original result's query even if the form was subsequently edited.
    await page.locator('#end').fill('17:0');
    await page.getByRole('button',{name:'같은 곡의 다른 구절도 검색',exact:true}).click();
    await page.waitForSelector('.result-card');
    assert((await page.locator('#result-summary').textContent()).includes('16:0 → 16:2'));
    assert((await page.locator('#result-summary').textContent()).includes('같은 곡의 다른 구간 포함'));
    assert.equal(await page.locator('.result-card').count(),1);
    assert((await page.locator('.result-position').textContent()).includes('54:0 → 54:2'));
    assert(await page.locator('#same-song').isChecked());
    assert.deepEqual(errors,[]);
    await page.locator('#results').screenshot({path:path.resolve(__dirname,'../search-scope-regression.png')});
    const result={status:'passed',query:'Dyscontrolled Galaxy MXM 16:0–16:2',default_matches:0,same_song_match:'54:0–54:2',retry_preserves_original_query:true,page_errors:errors};
    fs.writeFileSync(path.resolve(__dirname,'../search-scope-regression.json'),JSON.stringify(result,null,2)+'\n');
    console.log(JSON.stringify(result));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
