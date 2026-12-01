// Real-catalog coverage and user-visible toggle behavior.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
(async()=>{
const app=fs.readFileSync('search_index/web_assets/app.js','utf8');
const html=fs.readFileSync('search_index/web_assets/index.html','utf8');
const catalog=JSON.parse(fs.readFileSync('search_index/qa/library-filters-2026-10-25/catalog.json','utf8')).charts;
const levelValues=[...html.matchAll(/data-level="([^"]+)"/g)].map(m=>m[1]);
assert.deepEqual(levelValues,['all','20','19','18','17','16','11-15','6-10','1-5']);
function node(tag,text){
  const n={tag,text,dataset:{},attrs:{},children:[],value:'',handlers:{},
    setAttribute(k,v){this.attrs[k]=v},addEventListener(k,v){this.handlers[k]=v},
    append(...children){this.children.push(...children)},
    querySelectorAll(selector){return descendants(this).filter(c=>selector==='button'?c.tag==='button':true)},
    replaceChildren(...children){this.children=children.flatMap(c=>c.tag==='fragment'?c.children:[c]);}};
  n.classList={toggle:(key,value)=>{n[key]=value}};return n;
}
function descendants(n){return n.children.flatMap(c=>[c,...descendants(c)])}
const levels=levelValues.map(v=>{const n=node('button');n.dataset.level=v;return n});
const elements=Object.fromEntries(['difficulty-filters','constant-filter','constant-options','constant-summary','song-filter','song-sort','filter-reset'].map(id=>[id,node(id)]));
let renders=0;
const c=vm.createContext({catalog,catalogComplete:true,catalogSummary:null,selectedLevels:new Set(),selectedConstants:new Set(),chartType:'all',catalogPage:0,el:node,
  ensureCatalogComplete:async()=>true,$:id=>elements[id],renderCatalog:()=>renders++,
  document:{createDocumentFragment:()=>node('fragment'),querySelectorAll:selector=>
    selector==='[data-level]'?levels:selector==='[data-chart-type]'?elements['difficulty-filters'].children:descendants(elements['constant-options']).filter(n=>n.dataset.constant)}});
vm.runInContext(app.slice(app.indexOf('const chartTypeKey ='),app.indexOf('function setDifficultyBadge(')),c);
vm.runInContext(app.slice(app.indexOf('async function refreshCatalogScope('),app.indexOf('async function loadInitialCatalog(')),c);
const scope=(ranges=[],type='all')=>{c.selectedLevels.clear();ranges.forEach(v=>c.selectedLevels.add(v));c.chartType=type;c.selectedConstants.clear()};
const matches=()=>catalog.filter(x=>c.matchesCatalogScope(x)&&c.matchesCatalogConstant(x));
assert.equal(matches().length,8659);
const expected={'20':37,'19':234,'18':793,'17':859,'16':752,'11-15':2882,'6-10':1675,'1-5':1427};
for(const [range,total] of Object.entries(expected)){scope([range]);assert.equal(matches().length,total)}
scope(['17','18']);assert.equal(matches().length,1652);
scope(['11-15','6-10','1-5']);assert.equal(matches().length,5984);
scope(['17','18','16']);c.selectedConstants.add(18.5);c.selectedConstants.add(18.6);
assert.deepEqual(matches().map(x=>x.key),catalog.filter(x=>Number(x.level)>=16&&Number(x.level)<19&&(Math.floor(Number(x.level))!==18||[18.5,18.6].includes(Number(x.level)))).map(x=>x.key));
assert.equal(matches().filter(x=>Math.floor(x.level)===17).length,859);
assert.equal(matches().filter(x=>Math.floor(x.level)===16).length,752);
c.updateConstantOptions();
assert.deepEqual([...c.selectedConstants],[18.5,18.6]);
assert(!descendants(elements['constant-options']).some(n=>n.dataset.constant&&n.dataset.constant!=='all'&&Number(n.dataset.constant)<17));
c.selectedLevels=new Set(['1-5']);c.updateConstantOptions();
assert.equal(elements['constant-filter'].hidden,true);assert.equal(c.selectedConstants.size,0);
assert.equal(elements['constant-options'].children.length,0);
// Progressive first-page summary exposes the same eligible constants.
scope(['18']);c.catalogComplete=false;c.catalogSummary={constants:catalog.map(({level,difficulty})=>({level,difficulty}))};c.updateConstantOptions();
assert(descendants(elements['constant-options']).some(n=>n.dataset.constant==='18.5'));
c.catalogComplete=true;c.catalogSummary=null;c.renderDifficultyFilters();
const types=elements['difficulty-filters'].children;
assert.deepEqual(types.map(b=>b.dataset.chartType),['all','NOV','ADV','EXH','MXM','INF','GRV','HVN','VVD','XCD','ULT','NABLA']);
c.chartType='NABLA';c.selectedLevels.clear();assert(c.matchesCatalogScope({difficulty:'∇',level:19}));
const start=app.indexOf("document.querySelectorAll('[data-level]').forEach(b=>b.onclick=");
vm.runInContext(app.slice(start,app.indexOf("$('catalog-back-ten').onclick=",start)),c);
const flush=()=>new Promise(setImmediate),clickLevel=async value=>{levels.find(b=>b.dataset.level===value).onclick();await flush()};
scope();c.catalogPage=8;await clickLevel('17');await clickLevel('18');
assert.equal(c.catalogPage,0);assert.deepEqual([...c.selectedLevels],['17','18']);
assert.deepEqual(levels.filter(b=>b.attrs['aria-pressed']==='true').map(b=>b.dataset.level),['18','17']);
const clickConstant=async(value,base)=>{const button=descendants(elements['constant-options']).find(b=>b.dataset.constant===String(value)&&b.dataset.constantLevel===String(base));assert(button);await elements['constant-options'].handlers.click({target:{closest:()=>button}})};
await clickConstant(18.5,18);await clickConstant(18.6,18);
assert.deepEqual([...c.selectedConstants],[18.5,18.6]);
await clickLevel('16');assert.deepEqual([...c.selectedConstants],[18.5,18.6]);
await clickConstant('all',18);assert.equal(c.selectedConstants.size,0);
await clickConstant(18.5,18);await clickConstant(18.5,18);assert.equal(c.selectedConstants.size,0);
await clickConstant(18.6,18);await clickLevel('18');assert.equal(c.selectedConstants.size,0);
await clickLevel('17');await clickLevel('16');assert.equal(c.selectedLevels.size,0);
assert.equal(levels.find(b=>b.dataset.level==='all').attrs['aria-pressed'],'true');
await clickLevel('1-5');await clickLevel('6-10');assert.equal(matches().length,3102);
await clickLevel('all');assert.equal(matches().length,8659);
await clickLevel('18');await clickConstant(18.5,18);
await elements['difficulty-filters'].handlers.click({target:{closest:()=>types.find(b=>b.dataset.chartType==='NOV')}});await flush();
assert.equal(c.selectedConstants.size,0);assert.equal(elements['constant-filter'].hidden,true);
elements['song-filter'].value='query';elements['song-sort'].value='level';c.catalogPage=9;
elements['filter-reset'].onclick();await flush();
assert.equal(c.selectedLevels.size,0);assert.equal(c.selectedConstants.size,0);assert.equal(c.chartType,'all');assert.equal(c.catalogPage,0);
assert.equal(elements['song-filter'].value,'');assert.equal(elements['song-sort'].value,'recent');assert(renders>10);
console.log('8,659-chart coverage, level unions/toggles, per-level multi-constants, low-level exclusion, summary loading, type changes and reset passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
