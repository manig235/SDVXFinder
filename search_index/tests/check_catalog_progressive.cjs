// Deterministic loading, retry and routing checks; uses real catalog payloads.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const qa='search_index/qa/catalog-progressive-2026-10-25/';
const first=JSON.parse(fs.readFileSync(qa+'initial.json','utf8'));
const rest=JSON.parse(fs.readFileSync(qa+'remainder.json','utf8'));
const app=fs.readFileSync('search_index/web_assets/app.js','utf8');
const clean=x=>JSON.parse(JSON.stringify(x)),flush=()=>new Promise(setImmediate);
const full={...rest,charts:[...first.charts,...rest.charts],metadata:{
  charts:{...first.metadata.charts,...rest.metadata.charts},songs:{...first.metadata.songs,...rest.metadata.songs}}};
function node(){return {children:[],dataset:{},textContent:'',classList:{toggle:()=>{}},append(...n){this.children.push(...n)}};}
function loader(api){
  const elements={},renders=[],frames=[],opened=[],library=[];
  const c=vm.createContext({URLSearchParams,Map,chartsPerPage:48,catalog:[],songMetadata:{charts:{},songs:{}},
    catalogSummary:null,catalogCursor:null,catalogComplete:false,catalogInitialPromise:null,catalogLoadPromise:null,
    api,el:node,$:id=>elements[id]||=(node()),requestAnimationFrame:fn=>frames.push(fn),
    renderCatalog:()=>renders.push({count:c.catalog.length,complete:c.catalogComplete}),
    renderDifficultyFilters:()=>{},updateConstantOptions:()=>{},updateFilterButtons:()=>{},applyRoute:()=>{},
    openChart:item=>opened.push(item.key),returnToLibrary:()=>library.push(true),location:{hash:'#library'}});
  vm.runInContext(app.slice(app.indexOf('function catalogStatus('),app.indexOf('function renderCatalogPager(')),c);
  return {c,elements,renders,frames,opened,library};
}
(async()=>{
  let resolveRest,calls=[];
  const pending=new Promise(resolve=>resolveRest=resolve);
  const state=loader(async url=>{calls.push(url);return clean(url.includes('initial=')?first:await pending)}),{c,frames,renders}=state;
  c.catalogInitialPromise=c.loadInitialCatalog();await c.catalogInitialPromise;
  assert.equal(calls.length,1);assert.equal(renders.length,1);assert.equal(c.catalogComplete,false);
  frames.shift()();assert.equal(calls.length,1);frames.shift()();await flush();
  assert.equal(calls.length,2);assert.equal(c.catalog.length,first.charts.length);
  // Opening an older deep link waits for the remaining list instead of rejecting it.
  c.location.hash='#chart/'+encodeURIComponent(rest.charts[0].key);
  vm.runInContext(app.slice(app.indexOf('function applyRoute('),app.indexOf('async function chooseChart(')),c);
  c.applyRoute();assert.equal(state.library.length,0);assert.equal(state.opened.length,0);
  const sameLoad=c.ensureCatalogComplete();assert.equal(calls.length,2);
  resolveRest(rest);assert.equal(await sameLoad,true);await flush();
  assert.equal(c.catalogComplete,true);assert.equal(c.catalog.length,8659);
  assert.equal(new Set(c.catalog.map(x=>x.key)).size,8659);
  assert.equal(Object.keys(c.songMetadata.charts).length,8659);
  assert.deepEqual(state.opened,[rest.charts[0].key]);assert.equal(calls.length,2);
  let failed=true;
  const retry=loader(async url=>{
    if(url.includes('initial='))return clean(first);
    if(failed){failed=false;throw Object.assign(new Error('temporary'),{status:503});}
    return clean(rest);
  });
  retry.c.catalogInitialPromise=retry.c.loadInitialCatalog();await retry.c.catalogInitialPromise;
  assert.equal(await retry.c.ensureCatalogComplete(),false);
  assert.equal(retry.c.catalog.length,first.charts.length);assert.equal(retry.c.catalogComplete,false);
  assert(retry.elements['library-status'].textContent.includes('temporary'));
  assert.equal(await retry.c.ensureCatalogComplete(),true);assert.equal(retry.c.catalog.length,8659);
  const changed=loader(async url=>{
    if(url.includes('initial='))return clean(first);
    if(url.includes('generation='))throw Object.assign(new Error('changed'),{status:400});
    return clean({...full,generation:full.generation+1});
  });
  changed.c.catalogInitialPromise=changed.c.loadInitialCatalog();await changed.c.catalogInitialPromise;
  assert.equal(await changed.c.ensureCatalogComplete(),true);
  assert.equal(changed.c.catalogCursor.generation,full.generation+1);
  assert.equal(changed.c.catalog.length,8659);

  // Real Korean collation must yield the same 48 cards before and after loading.
  const elements={'song-filter':{value:''},'constant-filter':{value:'all'},'song-sort':{value:'recent'},'song-count':node()};
  let cards=[],replacements=0,pages=0;
  elements['chart-list']={querySelectorAll:()=>cards,replaceChildren(fragment){cards=fragment.children;replacements++}};
  const layout=vm.createContext({catalog:clean(first.charts),songMetadata:clean(first.metadata),catalogSummary:first.summary,
    catalogCursor:first.pagination,catalogPage:0,catalogComplete:false,selectedLevels:new Set(),selectedConstants:new Set(),chartType:'all',chartsPerPage:48,
    $:id=>elements[id],fmt:String,matchesCatalogScope:()=>true,matchesCatalogConstant:()=>true,difficultyLabel:value=>value,el:node,
    document:{createDocumentFragment:node},renderCatalogPager:n=>pages=n});
  vm.runInContext(app.slice(app.indexOf('function catalogCardSignature('),app.indexOf('function chartCard(')),layout);
  layout.chartCard=c=>({key:c.key,dataset:{catalogSignature:layout.catalogCardSignature(c)}});
  vm.runInContext(app.slice(app.indexOf('function renderCatalog()'),app.indexOf('function catalogStatus(')),layout);
  layout.renderCatalog();const initialKeys=cards.map(c=>c.key);
  assert.equal(cards.length,48);assert.equal(pages,181);
  layout.catalog=clean(full.charts);layout.songMetadata=clean(full.metadata);layout.catalogComplete=true;layout.renderCatalog();
  assert.deepEqual(cards.map(c=>c.key),initialKeys);assert.equal(replacements,1);assert.equal(pages,181);
  layout.catalogComplete=false;elements['song-filter'].value='Evans';layout.renderCatalog();
  assert.equal(replacements,1); // No false "no matches" against a partial list.
  layout.catalogComplete=true;layout.renderCatalog();assert(cards.length>0&&cards.length<48);
  console.log('First paint, background loading, stable 48 cards, full filters, deep links, retry and generation refresh passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
