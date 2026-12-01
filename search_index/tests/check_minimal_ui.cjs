// Run against the local real catalog: node search_index/tests/check_minimal_ui.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const output = path.resolve(__dirname, '../qa/minimal-ui-2026-10-25');
const base = process.argv[2] || 'http://127.0.0.1:18766';

(async () => {
  fs.mkdirSync(output, {recursive:true});
  const browser = await chromium.launch({headless:true, executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  const errors = [], requests = [];
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1100}, reducedMotion:'reduce'});
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => requests.push(new URL(r.url()).pathname));
    await page.goto(base);
    await page.waitForFunction(() => !document.querySelector('#submit').disabled && document.querySelector('#chart-preview-columns canvas'));
    assert.equal(await page.locator('.panel:visible').count(), 2);
    assert.equal(await page.locator('body').evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(0, 0, 0)');
    assert.equal(await page.locator('#results').isVisible(), false);
    assert.equal(await page.locator('.options').getAttribute('open'), null);
    await page.screenshot({path:path.join(output,'desktop.png'),fullPage:true});

    // The core exact-search flow still works without pattern or training initialization.
    await page.locator('#end').fill('16:2');
    await page.locator('#preview').click();
    await page.waitForSelector('#chart-preview-columns canvas');
    await page.locator('.options summary').click();
    await page.locator('#same-song').check();
    const exactResponse = page.waitForResponse(r => r.url().endsWith('/api/search'));
    await page.locator('#submit').click();
    const exact = await (await exactResponse).json();
    assert(exact.results.length>0);
    await page.waitForSelector('.result-card');
    assert.equal(await page.locator('#results').isVisible(), true);
    const first = page.locator('.result-card').first();
    await first.getByRole('button',{name:'원본과 나란히 비교',exact:true}).click();
    await page.waitForSelector('#compare-query-chart canvas');
    await page.waitForSelector('#compare-candidate-chart canvas');
    await page.screenshot({path:path.join(output,'comparison.png')});
    await page.locator('#comparison-close').click();
    await first.getByRole('button',{name:'이 구절로 다시 검색 ↗',exact:true}).click();
    await page.waitForFunction(() => !document.querySelector('#submit').disabled && document.activeElement.id==='selected-title');
    const candidate = exact.results[0].candidate;
    assert.equal(await page.locator('#selected-title').textContent(), candidate.song);
    assert.equal(await page.locator('#start').inputValue(), `${candidate.start.measure}:${candidate.start.beat_offset}`);

    await page.locator('#mode-sequence').click();
    const sequenceResponse = page.waitForResponse(r => r.url().endsWith('/api/search'));
    await page.locator('#submit').click();
    const sequence = await (await sequenceResponse).json();
    assert(sequence.results.length>0);
    await page.waitForFunction(() => !document.querySelector('#submit').disabled);
    assert.equal(await page.locator('#result-list button').filter({hasText:/관심|연습|비슷한 구조/}).count(), 0);
    assert(!requests.includes('/api/patterns'));
    assert(!requests.includes('/api/similar'));
    assert(!requests.includes('/training.js'));

    const mobile = await browser.newPage({viewport:{width:390,height:844}, reducedMotion:'reduce'});
    mobile.on('pageerror', e => errors.push(e.message));
    await mobile.goto(base);
    await mobile.waitForFunction(() => !document.querySelector('#submit').disabled);
    assert.equal(await mobile.locator('.panel:visible').count(), 2);
    assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth>innerWidth), false);
    await mobile.locator('#song-filter').fill('Daisycutter');
    await mobile.locator('#chart-list .chart-item').first().click();
    await mobile.waitForFunction(() => !document.querySelector('#submit').disabled && document.querySelector('#selected-title').textContent==='Daisycutter');
    await mobile.screenshot({path:path.join(output,'mobile.png'),fullPage:true});
    await mobile.locator('#search-form').scrollIntoViewIfNeeded();
    await mobile.screenshot({path:path.join(output,'mobile-query.png')});
    assert.deepEqual(errors, []);
    const audit={initialPanels:2,blackBackground:true,exactMatches:exact.metrics.matches_before_limit,comparison:true,resultNavigation:true,explicitSequenceMatches:sequence.metrics.matches_before_limit,noPatternOrTrainingRequests:true,mobileChartSelection:true,mobileOverflow:false,errors};
    fs.writeFileSync(path.join(output,'browser-audit.json'),JSON.stringify(audit,null,2));
    console.log(JSON.stringify(audit));
  } finally {await browser.close();}
})().catch(e => {console.error(e);process.exit(1);});
