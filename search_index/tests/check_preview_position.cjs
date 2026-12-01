// Rendering and selection must preserve the chart viewport unless explicitly moved.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('C:/Users/Manig/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base=process.argv[2]||'http://127.0.0.1:18766';
const output=path.resolve(__dirname,'../qa/preview-position-2026-10-25');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  let releasePreview;
  const errors=[];
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
    page.on('pageerror',e=>errors.push(e.message));
    const position=()=>page.locator('#chart-preview-scroll').evaluate(s=>({left:s.scrollLeft,top:s.scrollTop}));
    const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const same=(a,b)=>{assert(Math.abs(a.left-b.left)<1,JSON.stringify({a,b}));assert(Math.abs(a.top-b.top)<1,JSON.stringify({a,b}));};
    let notifyStarted;
    const blocked=new Promise(resolve=>{releasePreview=resolve;});
    const started=new Promise(resolve=>{notifyStarted=resolve;});
    await page.route('**/api/preview?**',async route=>{notifyStarted();await blocked;await route.continue();});
    await page.goto(base);await page.waitForSelector('.difficulty-choice');
    await page.locator('.difficulty-choice').first().click();await started;
    const loading=await position();releasePreview();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled&&document.querySelector('#chart-preview-columns canvas'));
    await settle();same(await position(),loading);
    await page.unroute('**/api/preview?**');
    assert.equal(await page.locator('#selection-snap option:checked').textContent(),'노트 기준');

    // Pan naturally, then complete a selection close to the viewport's left edge.
    const box=await page.locator('#chart-preview-scroll').boundingBox();
    await page.mouse.move(box.x+350,box.y+300);await page.mouse.down();
    await page.mouse.move(box.x+230,box.y+200,{steps:8});await page.mouse.up();
    const panned=await position();assert(panned.left>0&&panned.top>0);
    await page.locator('#selection-snap').selectOption('0.25');
    await page.mouse.click(box.x+150,box.y+80);await settle();
    same(await position(),panned);assert(await page.locator('#submit').isDisabled());
    await page.mouse.click(box.x+150,box.y+160);await settle();
    same(await position(),panned);assert(await page.locator('#submit').isEnabled());
    await page.locator('.options summary').click();await settle();same(await position(),panned);
    await page.setViewportSize({width:1280,height:900});await settle();same(await position(),panned);
    await page.keyboard.press('Escape');await page.locator('.difficulty-choice').first().click();
    await page.waitForFunction(()=>!document.querySelector('#submit').disabled);await settle();same(await position(),panned);

    // The explicit button still locates the selected phrase.
    await page.locator('#view-selection').click();await settle();
    const manual=await position();assert(Math.abs(manual.left-panned.left)>1||Math.abs(manual.top-panned.top)>1);
    await page.locator('.options summary').click();await page.setViewportSize({width:1440,height:1000});await settle();
    await page.screenshot({path:path.join(output,'desktop.png')});
    assert.deepEqual(errors,[]);
    const audit={status:'passed',url:base,loadingPosition:loading,positionAfterPan:panned,loadPreserved:true,firstClickPreserved:true,selectionCompletionPreserved:true,optionsResizePreserved:true,windowResizePreserved:true,reopenPreserved:true,manualLocate:true,label:'노트 기준',errors};
    fs.writeFileSync(path.join(output,'browser-audit.json'),JSON.stringify(audit,null,2));console.log(JSON.stringify(audit));
  }finally{releasePreview?.();await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
