// Exercise the generated comparison and check the analysis against concrete examples.
const fs = require('fs');
const path = require('path');
const assert = require('assert/strict');
const { chromium } = require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root = __dirname;
const viz = 'C:/Users/Manig/.codex/visualizations/2026/10/23/01a1697d-f509-7cd3-b1d9-cabfd81b02fa';
const data = JSON.parse(fs.readFileSync(path.join(root, 'pattern-features.json'), 'utf8'));
assert.deepEqual(data.ranges.map(r => [r.exported.chips, r.raster_reference.chips, r.missing_chips.length]), [[42,42,0],[88,88,0],[103,103,0],[59,59,0]]);
assert(data.ranges.every(r => !r.extra_chips.length && !r.duplicate_chips));
const measure = n => data.ranges.flatMap(r => r.per_measure).find(m => m.measure === n);
assert.equal(measure(55).four_key_stairs[0].interval_beats, '1/4');
assert.equal(measure(117).trills[0].count, 12);
assert.equal(measure(117).trills[0].interval_beats, '1/3');
assert.equal(measure(119).trills[0].count, 12);
assert.equal(measure(119).trills[0].interval_beats, '1/6');
assert(data.ranges[2].reference_hold_intervals.some(h => h.lane === 'FX-R' && h.start.measure === 98 && h.start.beat_offset === 2 && h.end.measure === 99 && h.end.beat_offset === 0));
assert(data.ranges.every(r => !r.hold_interval_disagreements.exported_only.length && !r.hold_interval_disagreements.reference_only.length));
assert.deepEqual(data.ranges[1].identical_button_measures, [[55,57]]);

(async () => {
  const browser = await chromium.launch({headless:true, channel:'chrome'});
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto('file:///' + viz + '/bloomin-pattern-analysis-preview.html');
    const frame = page.frameLocator('iframe');
    await frame.locator('.pattern-chart [data-chart-frame]').waitFor();
    for (const width of [736, 360, 320]) {
      await page.setViewportSize({width, height:1100});
      for (const m of [55, 93, 98, 117, 119, 120]) {
        await frame.locator('.example-select').selectOption(String(m));
        await frame.locator('.time-select').evaluate(e => { e.value=e.max; e.dispatchEvent(new Event('input',{bubbles:true})); });
        const state = await frame.locator('#bloomin-pattern-analysis').evaluate(root => {
          const chart = root.querySelector('.pattern-chart');
          const labels = [...chart.querySelectorAll('text')].map(e => ({text:e.textContent, box:e.getBoundingClientRect().toJSON()}));
          return {scroll:document.documentElement.scrollWidth, width:window.innerWidth,
            source:root.querySelector('.source-chart image').getAttribute('href').startsWith('data:image/png;base64,'),
            readout:root.querySelector('.selected-detail').textContent, motif:root.querySelector('.motif').textContent,
            chart:chart.getBoundingClientRect().toJSON(), labels};
        });
        assert(state.scroll <= state.width + 1, `overflow at ${width}, measure ${m}`);
        assert(state.source);
        assert(state.readout.length > 5);
        for (const label of state.labels) {
          assert(label.box.x >= state.chart.x - 1 && label.box.right <= state.chart.right + 1,
            `label ${label.text} outside chart at ${width}, measure ${m}`);
        }
        if (m === 120) assert(state.readout.includes('BT-B') && state.readout.includes('FX-L'));
      }
      await frame.locator('.example-select').selectOption(width===736?'55':'119');
      await page.screenshot({path:path.join(viz, `pattern-analysis-${width}.png`), fullPage:true});
    }
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({feature_assertions:'passed', widths:[736,360,320], examples_exercised:18, page_errors:errors}));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode=1; });
