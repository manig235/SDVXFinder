// Run against the local real catalog: node search_index/tests/check_compact_ui.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const output = path.resolve(__dirname, '../qa/compact-ui-2026-10-25');
const storageKey = 'sdvx-helper.phrases.v1';
const at = p => `${p.measure}:${Number(p.beat_offset.toFixed(8))}`;

(async () => {
  fs.mkdirSync(output, {recursive:true});
  const browser = await chromium.launch({headless:true, executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  const errors = [];
  const base = process.argv[2] || 'http://127.0.0.1:18766';
  try {
    const context = await browser.newContext({viewport:{width:1440,height:1000}, reducedMotion:'reduce'});
    const page = await context.newPage();
    page.on('pageerror', e => errors.push(e.message));
    const response = page.waitForResponse(r => r.url().includes('/api/patterns?'));
    await page.goto(base);
    const first = (await (await response).json()).results[0];
    const expected = {chart_key:first.chart_key, start:at(first.start), end:at(first.search_end)};
    await page.waitForSelector('#chart-preview-columns canvas');
    await page.waitForFunction(() => !document.querySelector('#submit').disabled);
    const favorite = page.locator('#pattern-list .favorite-button').first();
    const selection = await page.locator('#selected-title').textContent();
    const stored = () => page.evaluate(key => JSON.parse(localStorage.getItem(key)).items, storageKey);

    // Saving a phrase uses its real exclusive end and does not navigate.
    await favorite.click();
    assert.equal(await favorite.getAttribute('aria-pressed'), 'true');
    let entries = await stored();
    assert.deepEqual(Object.fromEntries(Object.keys(expected).map(k => [k,entries[0][k]])), expected);
    assert.equal(await page.locator('#selected-title').textContent(), selection);
    assert.equal(await page.evaluate(() => scrollY), 0);

    // Unstarring preserves an existing practice entry and its note.
    await page.locator('#saved-list').getByRole('checkbox', {name:'연습',exact:true}).check();
    const note = page.locator('#saved-list input[placeholder="연습 메모"]');
    await note.fill('Preserve this note');
    await note.press('Tab');
    await favorite.click();
    entries = await stored();
    assert.equal(entries.length, 1);
    assert.equal(entries[0].favorite, false);
    assert.equal(entries[0].practice, true);
    assert.equal(entries[0].note, 'Preserve this note');
    await favorite.click();
    await page.reload();
    await page.waitForSelector('#pattern-list .favorite-button[aria-pressed="true"]');
    await page.waitForSelector('#chart-preview-columns canvas');
    await page.waitForFunction(() => !document.querySelector('#submit').disabled);
    await page.screenshot({path:path.join(output,'desktop-top.png')});

    // Hold back preview loading: scrolling must wait for the destination layout.
    let releasePreview, previewStarted;
    const blocked = new Promise(resolve => {releasePreview=resolve;});
    const started = new Promise(resolve => {previewStarted=resolve;});
    await page.route('**/api/preview?**', async route => {previewStarted();await blocked;await route.continue();});
    await page.locator('#pattern-list .pattern-title').first().click();
    await started;
    assert.equal(await page.evaluate(() => scrollY), 0);
    releasePreview();
    await page.waitForFunction(() => !document.querySelector('#submit').disabled && document.querySelector('#chart-preview-columns canvas'));
    await page.waitForFunction(() => {
      const top=document.querySelector('#search-form').getBoundingClientRect().top;
      return top>=0 && top<=22;
    });
    assert.equal(await page.locator('#selected-title').textContent(), first.song);
    assert.equal(await page.locator('#start').inputValue(), expected.start);
    assert.equal(await page.locator('#end').inputValue(), expected.end);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'selected-title');
    await page.screenshot({path:path.join(output,'title-navigation.png')});
    await page.unroute('**/api/preview?**');

    // Storage failures stay visible and do not falsely switch the star off.
    await page.evaluate(() => {window.originalSetItem=Storage.prototype.setItem;Storage.prototype.setItem=()=>{throw new Error('Storage unavailable');};});
    await favorite.click();
    assert.equal(await favorite.getAttribute('aria-pressed'), 'true');
    assert(await page.locator('#saved-status.error').isVisible());
    await page.evaluate(() => {Storage.prototype.setItem=window.originalSetItem;});
    await page.locator('#saved-list').getByRole('button',{name:'목록에서 제거',exact:true}).click();
    assert.equal(await favorite.getAttribute('aria-pressed'), 'false');
    assert.equal((await stored()).length, 0);

    const mobile = await browser.newPage({viewport:{width:390,height:844}, reducedMotion:'reduce', hasTouch:true});
    mobile.on('pageerror', e => errors.push(e.message));
    await mobile.goto(base);
    await mobile.waitForSelector('#pattern-list .pattern-title');
    await mobile.waitForFunction(() => !document.querySelector('#submit').disabled);
    const mobileOverflow = await mobile.evaluate(() => document.documentElement.scrollWidth>innerWidth);
    assert.equal(mobileOverflow, false);
    await mobile.screenshot({path:path.join(output,'mobile-top.png')});
    await mobile.locator('#pattern-list .pattern-title').first().tap();
    await mobile.waitForFunction(() => !document.querySelector('#submit').disabled && document.activeElement.id==='selected-title');
    assert.equal(await mobile.locator('#start').inputValue(), expected.start);
    assert.equal(await mobile.locator('#end').inputValue(), expected.end);
    assert((await mobile.locator('#search-form').boundingBox()).y<25);
    await mobile.screenshot({path:path.join(output,'mobile-navigation.png')});
    assert.deepEqual(errors, []);
    const audit={favoriteToggle:true,practiceAndNotePreserved:true,reloadPersistence:true,delayedPreviewNavigation:true,mobileNavigation:true,storageFailureVisible:true,mobileOverflow,errors};
    fs.writeFileSync(path.join(output,'browser-audit.json'),JSON.stringify(audit,null,2));
    console.log(JSON.stringify(audit));
  } finally {await browser.close();}
})().catch(e => {console.error(e);process.exit(1);});
