// Integration check of the user-named category against the real local catalog.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
(async () => {
  const browser = await chromium.launch({headless:true, executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1100}});
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(process.argv[2] || 'http://127.0.0.1:18766');
    await page.getByRole('button', {name:'FX 복합 동타', exact:true}).click();
    await page.waitForFunction(() => document.querySelector('#pattern-list .tag:last-child')?.textContent === 'FX 복합 동타');
    assert.equal(await page.locator('#pattern-category').inputValue(), 'fx_compound_chord');
    assert((await page.locator('#pattern-category-count').textContent()).includes('11개'));
    await page.locator('#pattern-term').fill('9TH5IN');
    await page.locator('#pattern-form').evaluate(form => form.requestSubmit());
    await page.waitForFunction(() => [...document.querySelectorAll('#pattern-list .pattern-card')].some(c => c.textContent.includes('9TH5IN MXM')));
    await page.locator('#song-filter').fill('9TH5IN');
    await page.locator('#chart-list .chart-item').filter({hasText:'MXM'}).first().click();
    await page.waitForFunction(() => !document.querySelector('#submit').disabled);
    await page.locator('#start').fill('101:3');
    await page.locator('#end').fill('102:1');
    await page.locator('#similar-current').click();
    await page.waitForFunction(() => document.querySelector('#similar-descriptor').textContent.includes('FX 복합 동타') && document.querySelectorAll('#similar-list .pattern-card').length > 0);
    assert((await page.locator('#similar-list').textContent()).includes('Halloween Is Chaos'));
    await page.locator('#similar-min').fill('0.97');
    await page.locator('#similar-max').fill('1.02');
    await page.locator('#similar-target').fill('1');
    await page.locator('#similar-again').click();
    await page.waitForFunction(() => document.querySelector('#similar-list').textContent.includes('ULTRACHARGE'));
    await page.locator('#similar-rhythm').selectOption('relative');
    await page.locator('#similar-hold').selectOption('any');
    await page.locator('#similar-min').fill('1.04');
    await page.locator('#similar-max').fill('1.08');
    await page.locator('#similar-target').fill('1.06');
    await page.locator('#similar-again').click();
    await page.waitForFunction(() => document.querySelector('#similar-list').textContent.includes('Any％'));
    await page.locator('#similar-panel').screenshot({path:path.resolve(__dirname,'../fx-compound-similar.png')});
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    assert.deepEqual(errors, []);
    const report = {status:'passed',target_url:process.argv[2] || 'http://127.0.0.1:18766',checks:['category button','name search with 9TH5IN','short attached selection classification','Halloween default candidates','ULTRACHARGE near-original-speed candidates','Any% relative rhythm with hold differences permitted','mobile width'],page_errors:errors};
    fs.writeFileSync(path.resolve(__dirname,'../fx-compound-browser-audit.json'),JSON.stringify(report,null,2)+'\n');
    console.log(JSON.stringify(report));
  } finally {await browser.close();}
})().catch(e => {console.error(e);process.exitCode=1;});
