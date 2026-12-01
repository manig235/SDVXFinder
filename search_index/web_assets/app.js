'use strict';
const $ = id => document.getElementById(id);
const lanes = ['BT-A','BT-B','BT-C','BT-D','FX-L','FX-R'];
let catalog = [], selected = null, chart = null, chartType = 'all';
const selectedLevels = new Set(), selectedConstants = new Set();
let chartRequest = 0, busy = false, chartLoading = false;
let songMetadata={charts:{},songs:{}}, catalogPage=0, view='library', libraryScroll=0;
let catalogComplete=false,catalogSummary=null,catalogCursor=null,catalogLoadPromise=null,catalogInitialPromise=null;
const chartsPerPage=48;
const resultsPerPage=20;
let resultSet=null, searchRequest=0;
const compactCatalogPager=window.matchMedia('(max-width:1000px)');
let catalogPageCount=1;
let selection={start:'16:0',end:'17:0'};
const fmt = (n, digits = 3) => Number(n).toLocaleString('ko-KR', {maximumFractionDigits: digits});
const fmtRange = (low, high, digits = 3) => {
  const a=fmt(low,digits),b=fmt(high,digits);
  return a===b?a:`${a}~${b}`;
};
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
function status(text, error = false) { $('query-status').textContent = text; $('query-status').classList.toggle('error', error); $('query-status').classList.toggle('sr-only', !error); }
async function api(url, body, options={}) {
  const response = await fetch(url, {...options,...(body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {})});
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error || `HTTP ${response.status}`),{status:response.status});
  return data;
}
function updateSubmit() { $('submit').disabled = busy || !chart || chartLoading || selectionAnchor!==null; }
const chartTypeKey = value => value==='∇'?'NABLA':value;
const difficultyLabel = value => chartTypeKey(value)==='NABLA'?'NBL':value;
function matchesCatalogScope(c){
  if(chartType!=='all'&&chartTypeKey(c.difficulty)!==chartType)return false;
  if(!selectedLevels.size)return true;
  if(c.level==null||!Number.isFinite(Number(c.level)))return false;
  const value=Math.floor(Number(c.level));
  return [...selectedLevels].some(range=>{const [low,high=low]=range.split('-').map(Number);return value>=low&&value<=high;});
}
function matchesCatalogConstant(c){
  const value=Number(c.level),base=Math.floor(value);
  if(c.level==null||!Number.isFinite(value)||base<17)return true;
  const narrowed=[...selectedConstants].filter(v=>Math.floor(v)===base);
  return !narrowed.length||selectedConstants.has(value);
}
function updateFilterButtons(){
  const mark=(button,active)=>{button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));};
  document.querySelectorAll('[data-level]').forEach(b=>mark(b,b.dataset.level==='all'?!selectedLevels.size:selectedLevels.has(b.dataset.level)));
  document.querySelectorAll('[data-chart-type]').forEach(b=>mark(b,b.dataset.chartType===chartType));
  document.querySelectorAll('[data-constant]').forEach(b=>{
    const active=b.dataset.constant==='all'?![...selectedConstants].some(v=>Math.floor(v)===Number(b.dataset.constantLevel)):selectedConstants.has(Number(b.dataset.constant));
    mark(b,active);
  });
  $('constant-summary').textContent=selectedConstants.size?`${selectedConstants.size}개 선택`:'전체';
}
function renderDifficultyFilters(){
  const preferred=['NOV','ADV','EXH','MXM','INF','GRV','HVN','VVD','XCD','ULT','NABLA'];
  const present=new Set((catalogSummary?.difficulties||catalog.map(c=>c.difficulty)).map(chartTypeKey).filter(Boolean));
  const types=[...preferred.filter(t=>present.has(t)),...[...present].filter(t=>!preferred.includes(t)).sort()];
  if([...$('difficulty-filters').querySelectorAll('button')].map(b=>b.dataset.chartType).join('|')===['all',...types].join('|')){updateFilterButtons();return;}
  const fragment=document.createDocumentFragment();
  for(const type of ['all',...types]){
    const button=el('button',type==='all'?'전체':difficultyLabel(type));button.type='button';button.dataset.chartType=type;
    if(type!=='all')button.dataset.difficulty=type;
    fragment.append(button);
  }
  $('difficulty-filters').replaceChildren(fragment);updateFilterButtons();
}
function updateConstantOptions() {
  const source=catalogComplete?catalog:(catalogSummary?.constants||catalog);
  const values=[...new Set(source.filter(c=>c.level!=null && Number.isFinite(Number(c.level)) && Number(c.level)>=17 &&
    matchesCatalogScope(c)).map(c=>Number(c.level)))].sort((a,b)=>a-b);
  for(const value of selectedConstants)if(!values.includes(value))selectedConstants.delete(value);
  const fragment=document.createDocumentFragment();
  for(const base of [...new Set(values.map(Math.floor))]){
    const group=el('div',undefined,'constant-group'),heading=el('h3',`${base}레벨`),buttons=el('div',undefined,'filters constant-buttons');
    buttons.setAttribute('role','group');buttons.setAttribute('aria-label',`${base}레벨 세부 상수`);
    for(const value of ['all',...values.filter(v=>Math.floor(v)===base)]){
      const button=el('button',value==='all'?'전체':Number(value).toFixed(1));button.type='button';
      button.dataset.constant=String(value);button.dataset.constantLevel=String(base);buttons.append(button);
    }
    group.append(heading,buttons);fragment.append(group);
  }
  $('constant-options').replaceChildren(fragment);
  $('constant-filter').hidden=!values.length;
  updateFilterButtons();
}
function setDifficultyBadge(badge,c){
  badge.dataset.difficulty=c.difficulty;
  badge.replaceChildren(el('span',difficultyLabel(c.difficulty),'difficulty-type'),el('strong',c.level==null?'—':String(c.level)));
}
function difficultyBadge(c){
  const badge=el('span',undefined,'difficulty-badge');setDifficultyBadge(badge,c);return badge;
}
function catalogCardSignature(c){
  const metadata=songMetadata.charts[c.key]||{};
  return JSON.stringify([c,metadata,songMetadata.songs[metadata.song_id]||{}]);
}
function chartCard(c,open=null){
  const metadata=songMetadata.charts[c.key]||{},song=songMetadata.songs[metadata.song_id]||{};
  const card=el('article',undefined,'song-card');card.dataset.difficulty=c.difficulty;card.dataset.catalogSignature=catalogCardSignature(c);
  const link=chartLink(c,'','song-card-link',open),jacket=el('span',undefined,'song-jacket');
  const fallback=el('span','♪','jacket-fallback');fallback.setAttribute('aria-hidden','true');jacket.append(fallback);
  if(metadata.jacket_url){const img=el('img');img.src=metadata.jacket_url;img.alt='';img.width=104;img.height=104;img.loading='lazy';img.decoding='async';img.referrerPolicy='no-referrer';img.onerror=()=>img.remove();jacket.append(img);}
  const info=el('div',undefined,'song-info'),heading=el('h2');
  const title=el('span',c.title,'song-title');title.title=c.title;
  const artist=el('p',c.artist||'','song-artist');artist.title=c.artist||'';
  heading.append(title);info.append(heading,artist);
  if(song.bpm)info.append(el('span',`BPM ${song.bpm}`,'song-bpm'));
  link.append(jacket,info,difficultyBadge(c));card.append(link);return card;
}
function renderCatalog() {
  const term = $('song-filter').value.trim().toLocaleLowerCase();
  if(!catalogComplete&&(term||selectedConstants.size||selectedLevels.size||chartType!=='all'||catalogPage||$('song-sort').value!=='recent'))return;
  const filtered = catalog.filter(c => matchesCatalogScope(c) &&
    matchesCatalogConstant(c) &&
    `${c.title} ${c.artist} ${c.difficulty} ${difficultyLabel(c.difficulty)} ${c.key}`.toLocaleLowerCase().includes(term));
  const songId=c=>songMetadata.charts[c.key]?.song_id||c.key;
  const date=c=>songMetadata.songs[songId(c)]?.date||'';
  const byTitle=(a,b)=>a.title.localeCompare(b.title,'ko')||(Number(b.level)||0)-(Number(a.level)||0)||a.key.localeCompare(b.key);
  filtered.sort($('song-sort').value==='title'?byTitle:$('song-sort').value==='level'?
    (a,b)=>(Number(b.level)||0)-(Number(a.level)||0)||byTitle(a,b):
    (a,b)=>date(b).localeCompare(date(a))||byTitle(a,b));
  catalogPage=Math.max(0,Math.min(catalogPage,Math.ceil(filtered.length/chartsPerPage)-1));
  $('song-count').textContent=`총 ${fmt(catalogComplete?new Set(filtered.map(songId)).size:catalogSummary?.songs||0,0)}곡`;
  const visible=filtered.slice(catalogPage*chartsPerPage,(catalogPage+1)*chartsPerPage);
  const unchanged=visible.length>0&&visible.map(catalogCardSignature).join('|')===[...$('chart-list').querySelectorAll('.song-card')].map(a=>a.dataset.catalogSignature).join('|');
  const fragment = document.createDocumentFragment();
  if(!unchanged)for(const c of visible)fragment.append(chartCard(c));
  if (!filtered.length) fragment.append(el('p','조건에 맞는 채보가 없습니다.','empty'));
  if(!unchanged)$('chart-list').replaceChildren(fragment);
  renderCatalogPager(Math.max(1,Math.ceil((catalogComplete?filtered.length:catalogCursor?.total||catalog.length)/chartsPerPage)));
}
function catalogStatus(text,error=false,retry=null){
  const target=$('library-status');target.classList.toggle('error',error);target.textContent=text;
  if(retry){const button=el('button','다시 불러오기','text-link');button.type='button';button.onclick=retry;target.append(' ',button);}
}
function mergeCatalogMetadata(metadata){
  Object.assign(songMetadata.charts,metadata.charts);Object.assign(songMetadata.songs,metadata.songs);
}
async function loadRemainingCatalog(){
  catalogStatus('나머지 목록을 불러오는 중…');
  try{
    while(catalogCursor.has_more){
      let data;
      try{data=await api('/api/catalog?'+new URLSearchParams({offset:catalogCursor.next_offset,limit:10000,generation:catalogCursor.generation}),null,{priority:'low'});}
      catch(e){
        if(e.status!==400)throw e;
        // A new index arrived between requests: replace with one fresh snapshot.
        data=await api('/api/catalog?limit=10000',null,{priority:'low'});catalog=[];songMetadata={charts:{},songs:{}};
      }
      const byKey=new Map(catalog.map(c=>[c.key,c]));
      for(const c of data.charts)byKey.set(c.key,c);
      catalog=[...byKey.values()];mergeCatalogMetadata(data.metadata);catalogSummary=data.summary;
      catalogCursor={...data.pagination,generation:data.generation};
    }
    catalogComplete=true;catalogStatus('');$('connection').textContent='DB 연결됨';
    renderDifficultyFilters();updateConstantOptions();renderCatalog();
  }catch(e){catalogStatus(`나머지 목록을 불러오지 못했습니다. ${e.message}`,true,()=>ensureCatalogComplete());throw e;}
  finally{catalogLoadPromise=null;}
}
async function ensureCatalogComplete(){
  try{
    await catalogInitialPromise;
    if(!catalogComplete)await(catalogLoadPromise ||= loadRemainingCatalog());
    return true;
  }catch{return false;}
}
async function refreshCatalogScope(){
  updateFilterButtons();
  if(await ensureCatalogComplete()){updateConstantOptions();renderCatalog();}
}
async function loadInitialCatalog(){
  const data=await api('/api/catalog?initial='+chartsPerPage);
  catalog=data.charts;songMetadata=data.metadata;catalogSummary=data.summary;
  catalogCursor={...data.pagination,generation:data.generation};catalogComplete=!catalogCursor.has_more;
  catalogStatus('');
  renderDifficultyFilters();updateConstantOptions();renderCatalog();applyRoute();
  $('connection').textContent=catalogComplete?'DB 연결됨':'목록 불러오는 중';
  if(!catalogComplete){
    catalogStatus('나머지 목록을 불러오는 중…');
    // Give the first 48 cards a paint before starting the larger request.
    requestAnimationFrame(()=>requestAnimationFrame(()=>ensureCatalogComplete()));
  }
}
function startCatalogLoading(){
  catalogInitialPromise=loadInitialCatalog().catch(e=>{
    $('connection').textContent='DB 연결 실패';catalogStatus(e.message,true,startCatalogLoading);throw e;
  });
  catalogInitialPromise.catch(()=>{});
}
function renderCatalogPager(pageCount){
  catalogPageCount=pageCount;
  const groupSize=compactCatalogPager.matches?5:10;
  const start=Math.floor(catalogPage/groupSize)*groupSize,end=Math.min(start+groupSize,pageCount);
  const fragment=document.createDocumentFragment();
  for(let page=start;page<end;page++){
    const button=el('button',String(page+1),'page-button');button.type='button';button.dataset.page=String(page);
    button.setAttribute('aria-label',`${page+1}페이지로 이동`);
    if(page===catalogPage)button.setAttribute('aria-current','page');
    fragment.append(button);
  }
  $('catalog-pages').replaceChildren(fragment);
  $('catalog-back-ten').disabled=$('catalog-prev').disabled=catalogPage===0;
  $('catalog-forward-ten').disabled=$('catalog-next').disabled=catalogPage>=pageCount-1;
}
async function goToCatalogPage(page){
  const next=Math.max(0,Math.min(page,catalogPageCount-1));
  if(next===catalogPage)return;
  catalogPage=next;
  if(await ensureCatalogComplete()){renderCatalog();$('library-title').scrollIntoView({block:'start'});}
}
function chartLink(c,text,cls,open=null){
  const link=el('a',text,cls);link.href='#chart/'+encodeURIComponent(c.key);link.dataset.chartKey=c.key;
  link.onclick=event=>{
    if(event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    event.preventDefault();if(open)open();else openChart(c);
  };
  return link;
}
const fixedEditorMedia=window.matchMedia('(max-width:720px), (pointer:coarse)');
let editorFrameWidth=0,editorFrameRequest=0;
function releaseEditorFrame(){
  if(editorFrameRequest)cancelAnimationFrame(editorFrameRequest);
  editorFrameRequest=0;editorFrameWidth=0;
  const dialog=$('editor-dialog');
  dialog.classList.remove('fixed-chart-frame');
  dialog.style.removeProperty('--editor-open-height');
  dialog.style.removeProperty('--chart-open-height');
}
function freezeEditorFrame(){
  const dialog=$('editor-dialog');
  if(view!=='chart'||!dialog.open||dialog.classList.contains('chart-expanded')||chartLoading||!fixedEditorMedia.matches||editorFrameWidth)return;
  const stage=dialog.querySelector('.chart-stage');
  // Capture after the title, selection and controls have their initial layout.
  dialog.style.setProperty('--editor-open-height',`${dialog.getBoundingClientRect().height}px`);
  dialog.style.setProperty('--chart-open-height',`${stage.getBoundingClientRect().height}px`);
  editorFrameWidth=window.innerWidth;
  dialog.classList.add('fixed-chart-frame');
}
function resizeEditorFrame(){
  if(view!=='chart'||!$('editor-dialog').open)return;
  // Mobile browser chrome changes height while scrolling; keep the chart still.
  if(editorFrameWidth&&fixedEditorMedia.matches&&Math.abs(window.innerWidth-editorFrameWidth)<2)return;
  releaseEditorFrame();
  editorFrameRequest=requestAnimationFrame(()=>{editorFrameRequest=0;freezeEditorFrame();});
}
window.addEventListener('resize',resizeEditorFrame);
fixedEditorMedia.addEventListener('change',resizeEditorFrame);
function showView(next){
  if(view==='library'&&next!=='library')libraryScroll=window.scrollY;
  view=next;document.body.classList.toggle('editor-open',next==='chart');
  if(next==='chart'&&!$('editor-dialog').open)$('editor-dialog').showModal();
  if(next!=='chart'){
    setPreviewExpanded(false);
    releaseEditorFrame();
    if($('editor-dialog').open)$('editor-dialog').close();
  }
}
function returnToLibrary(push=true){
  if(push&&location.hash!=='#library')history.pushState(null,'','#library');
  showView('library');document.title='SDVX Helper · 곡 선택';
  requestAnimationFrame(()=>{
    window.scrollTo({top:libraryScroll,behavior:'instant'});
    const previous=[...$('chart-list').querySelectorAll('.song-card-link')].find(a=>a.dataset.chartKey===selected?.key);
    (previous||$('library-title')).focus({preventScroll:true});
  });
}
async function openChart(c,range=null,push=true){
  const hash='#chart/'+encodeURIComponent(c.key);
  if(push&&location.hash!==hash)history.pushState(null,'',hash);
  showView('chart');$('editor-body').scrollTop=0;
  document.title=`${c.title} ${difficultyLabel(c.difficulty)} · SDVX Helper`;
  if(!chart||selected?.key!==c.key||range){
    clearResults();
    $('results').hidden=true;$('comparison').hidden=true;
    await chooseChart(c,range);
  }else paintSelection();
  if(view==='chart'&&selected?.key===c.key){
    freezeEditorFrame();
    $('selected-title').focus({preventScroll:true});
  }
}
function applyRoute(){
  let key='';
  try{if(location.hash.startsWith('#chart/'))key=decodeURIComponent(location.hash.slice(7));}catch{}
  const item=catalog.find(c=>c.key===key);
  if(key&&!item&&!catalogComplete){ensureCatalogComplete().then(ok=>{if(ok)applyRoute();});return;}
  if(item)openChart(item,null,false);
  else{
    returnToLibrary(false);
    catalogStatus(key?'이 채보는 현재 라이브러리에 없습니다.':'',Boolean(key));
  }
}
async function chooseChart(c, range) {
  const request = ++chartRequest;
  selectionAnchor=null;
  previewSelectionPin=null;
  selected = c; chart = null; chartLoading = true; updateSubmit(); renderCatalog();
  $('editor-dialog').dataset.difficulty=c.difficulty;
  $('selected-title').textContent = c.title;
  $('selected-title').title = c.title;
  setDifficultyBadge($('selected-meta'),c);
  $('chart-stats').textContent = 'BPM —';
  const date=songMetadata.songs[songMetadata.charts[c.key]?.song_id]?.date;
  $('selected-date').textContent=`수록일: ${/^\d{4}-\d{2}-\d{2}$/.test(date||'')?date.replaceAll('-','/'):'—'}`;
  status('채보를 불러오는 중…'); draw();
  try {
    const data = await api('/api/chart?key=' + encodeURIComponent(c.key));
    if (request !== chartRequest) return;
    chart = data;
    $('selected-title').textContent = chart.song;
    $('selected-title').title = chart.song;
    const bpms=chart.tempos.map(t=>Number(t.bpm)).filter(bpm=>Number.isFinite(bpm)&&bpm>0);
    const low=Math.min(...bpms),high=Math.max(...bpms);
    $('chart-stats').textContent = `BPM ${!bpms.length?'—':low===high?fmt(low):`${fmt(low)}-${fmt(high)}`}`;
    if (range) { selection.start = range.start; selection.end = range.end; }
    else {
      const preferred = chart.measures.findIndex(m=>m.measure === 16);
      let i = Math.max(0, preferred);
      if (!chart.measures[i+1] || chart.measures[i+1].quarter_beat_start > chart.end) i = 0;
      selection.start = `${chart.measures[i].measure}:0`;
      const next = chart.measures[i+1];
      selection.end = next && next.quarter_beat_start <= chart.end ? `${next.measure}:0` : `${chart.measures[i].measure}:${Math.min(chart.measures[i].beats_per_measure, chart.end-chart.measures[i].quarter_beat_start)}`;
    }
    status('구절과 조건을 확인하고 검색해주세요.');
    await draw();
  } catch (e) { if (request === chartRequest) { status(e.message, true); } }
  finally { if (request === chartRequest) { chartLoading = false; updateSubmit(); } }
}
function position(text) {
  if (!/^\d+(?::\d+(?:\.\d+)?)?$/.test(text)) throw new Error('마디:박 형식으로 입력해주세요. 예: 16:0');
  const [measure, offset='0'] = text.split(':').map(Number);
  const m = chart.measures.find(m => m.measure === measure);
  if (!m || offset < 0 || offset > m.beats_per_measure) throw new Error('채보 범위 안의 마디와 박을 입력해주세요.');
  return m.quarter_beat_start + Number(offset);
}
let previewRequest = 0, previewCache = null, previewData = null;
let previewPaintFrame=0, selectionAnchor=null;
let previewSelectionPin=null;
const defaultPreviewScale=1.25;
const minPreviewScale=defaultPreviewScale*.05,maxPreviewScale=defaultPreviewScale*2;
let previewMeasuresPerColumn=8,previewLayoutMeasureCount=0;
let previewScale=defaultPreviewScale,previewLayoutHeight=0,previewLayoutWidth=0,previewLayoutFrame=0,previewLayoutSource=null;
function canvasY(d, q) {
  let bottom = d.measures.reduce((h,m)=>h+m[2]*m[3],0);
  for (const m of d.measures) { if (q <= m[1]+m[2]) return bottom-(q-m[1])*m[3]; bottom -= m[2]*m[3]; }
  return 0;
}
function paintChart(canvas, d, start, end, displayScale=2, rasterScale=displayScale*(window.devicePixelRatio || 1)) {
  renderChart(canvas, d, rasterScale,{displayScale});
  const c=canvas.getContext('2d'), height=d.measures.reduce((h,m)=>h+m[2]*m[3],0);
  const lo=Math.max(start,d.start), hi=Math.min(end,d.end), y=q=>canvasY(d,q);
  const theme=getComputedStyle(document.documentElement);
  const selectionColor=theme.getPropertyValue('--selection').trim();
  // Keep the whole chart readable; selection uses markers instead of dimming.
  if (hi > lo) {
  c.fillStyle=selectionColor;c.fillRect(4,y(hi),2,Math.max(1,y(lo)-y(hi)));
  for(const q of [start,end])if(q>=d.start&&q<=d.end){c.strokeStyle=selectionColor;c.lineWidth=.5;c.setLineDash([2,2]);c.beginPath();c.moveTo(20,Math.max(.5,Math.min(height-.5,y(q))));c.lineTo(75,Math.max(.5,Math.min(height-.5,y(q))));c.stroke();c.setLineDash([]);}
  }
}
function beatPosition(q) {
  const m = chart.measures.findLast(m=>m.quarter_beat_start<=q+1e-9) || chart.measures[0];
  return `${m.measure}:${Number(Math.max(0,q-m.quarter_beat_start).toFixed(8))}`;
}
function paintSelection() {
  const start=position(selection.start), end=position(selection.end);
  renderVisiblePreview();
  $('preview-info').textContent=selectionAnchor===null?`${selection.start} → ${selection.end} · ${fmt(end-start)}박`:
    `첫 지점 ${beatPosition(selectionAnchor)} · 두 번째 지점을 클릭하세요`;
}
function renderVisiblePreview() {
  if(!chart || !previewData)return;
  const viewport=$('chart-preview-scroll').getBoundingClientRect();
  // Raster quality changes only at power-of-two steps; CSS geometry stays fixed.
  const rasterScale=Math.max(.25,2**Math.ceil(Math.log2(previewScale*(window.devicePixelRatio||1))));
  const start=position(selection.start),end=position(selection.end),signature=`${start}|${end}|${selectionAnchor}|${rasterScale}`;
  for(const canvas of $('chart-preview-columns').querySelectorAll('canvas')){
    const box=canvas.getBoundingClientRect();
    if(box.right>=viewport.left-210 && box.left<=viewport.right+210){
      if(canvas.selectionSignature!==signature){paintChart(canvas,canvas.chartData,start,end,defaultPreviewScale,rasterScale);canvas.selectionSignature=signature;}
    }else if(canvas.selectionSignature){
      // Keep full-chart layout while releasing offscreen bitmap memory.
      canvas.width=1;canvas.height=1;canvas.selectionSignature=null;
    }
  }
  renderPreviewFirstPoint();
}
function renderPreviewFirstPoint(){
  let marker=$('preview-first-point');
  const canvas=selectionAnchor===null?null:previewPointCanvas(selectionAnchor,previewSelectionPin?.preferEnd);
  if(!canvas){marker?.remove();return;}
  if(!marker){
    marker=el('div',undefined,'preview-first-point');marker.id='preview-first-point';
    marker.setAttribute('aria-hidden','true');marker.append(el('span','첫 지점'));
  }
  canvas.parentElement.append(marker);
  // The marker belongs to the same fixed-size scene as the canvas.
  marker.style.top=`${canvas.offsetTop+canvasY(canvas.chartData,selectionAnchor)*defaultPreviewScale}px`;
  marker.style.left=`${15*defaultPreviewScale}px`;
  marker.style.width=`${65*defaultPreviewScale}px`;
  marker.style.fontSize=`${7*defaultPreviewScale}px`;
}
function showSelectedRange() {
  if(!chart||chartLoading)return;
  if(selectionAnchor!==null)previewSelectionPin=null;
  selectionAnchor=null;updateSubmit();focusSelectedRange();
  rememberPreviewSelection(position(selection.start));paintSelection();
}
function focusSelectedRange(){
  if(!chart)return;
  const start=position(selection.start),end=position(selection.end);
  const scroller=$('chart-preview-scroll'),viewport=scroller.getBoundingClientRect();
  const selectedCanvases=[...$('chart-preview-columns').querySelectorAll('canvas')]
    .filter(c=>c.chartData.start<end && c.chartData.end>start);
  if(!selectedCanvases.length)return;
  const first=selectedCanvases[0],last=selectedCanvases.at(-1);
  const a=first.getBoundingClientRect(),b=last.getBoundingClientRect();
  const left=a.left-viewport.left+scroller.scrollLeft;
  const width=b.right-a.left;
  scroller.scrollLeft=Math.max(0,left-(scroller.clientWidth-(width<=scroller.clientWidth-32?width:a.width))/2);
  const d=first.chartData,canvasTop=a.top-viewport.top+scroller.scrollTop;
  const top=canvasTop+canvasY(d,Math.min(end,d.end))*previewScale;
  const bottom=canvasTop+canvasY(d,Math.max(start,d.start))*previewScale;
  scroller.scrollTop=Math.max(0,bottom-top<=scroller.clientHeight-48?
    (top+bottom-scroller.clientHeight)/2:bottom-scroller.clientHeight+24);
  renderVisiblePreview();
}
async function draw() {
  const request = ++previewRequest;
  const columns = $('chart-preview-columns');
  if (!chart) { previewData=null;previewLayoutSource=null;columns.replaceChildren(); $('preview-info').textContent = '채보를 선택해주세요'; return; }
  try {
    const start = position(selection.start), end = position(selection.end);
    if (!(end > start && end <= chart.end + 1e-8)) throw new Error('종료 지점은 시작 뒤, 채보 끝 이내여야 합니다.');
    const lo=chart.measures[0].quarter_beat_start, hi=chart.end;
    const key = `${chart.key}|${lo}|${hi}`;
    $('preview-info').textContent = '채보를 그리는 중…';
    columns.replaceChildren();
    const data = previewCache?.key === key ? previewCache.data : await api('/api/preview?' + new URLSearchParams({key:chart.key,start:beatPosition(lo),end:beatPosition(hi)}));
    if (request !== previewRequest) return;
    previewCache = {key, data}; previewData=data;
    layoutPreview();
    paintSelection();
  } catch(e) { if(request===previewRequest){columns.replaceChildren(el('p',e.message,'empty'));$('preview-info').textContent='미리보기 불가';} }
}
function previewAnchor(x,y){
  const canvases=[...$('chart-preview-columns').querySelectorAll('canvas')];
  if(!canvases.length)return null;
  const canvas=canvases.reduce((best,c)=>{
    const distance=c=>{const r=c.getBoundingClientRect();return Math.max(r.left-x,0,x-r.right);};
    return !best||distance(c)<distance(best)?c:best;
  },null),box=canvas.getBoundingClientRect(),d=canvas.chartData;
  let remaining=Math.max(0,Math.min(box.height,box.bottom-y))/previewScale,q=d.end;
  for(const m of d.measures){const size=m[2]*m[3];if(remaining<=size){q=m[1]+remaining/m[3];break;}remaining-=size;}
  return {q,x,y,lane:Math.max(0,Math.min(1,(x-box.left)/box.width))};
}
function centerPreviewAnchor(){
  const box=$('chart-preview-scroll').getBoundingClientRect();
  return previewAnchor(box.left+box.width/2,box.top+box.height/2);
}
function previewPointCanvas(q,preferEnd=false){
  const canvases=[...$('chart-preview-columns').querySelectorAll('canvas')];
  return canvases.find(c=>preferEnd?c.chartData.start<q&&c.chartData.end>=q:c.chartData.start<=q&&c.chartData.end>q)
    ||(q===chart?.end?canvases.at(-1):null);
}
function rememberPreviewSelection(q,point=null){
  const candidate=point?.canvas;
  const canvas=candidate?.chartData&&candidate.chartData.start<=q&&candidate.chartData.end>=q?
    candidate:previewPointCanvas(q);
  if(!canvas)return;
  const box=canvas.getBoundingClientRect(),viewport=previewScroller.getBoundingClientRect();
  const lane=point?Math.max(0,Math.min(1,(point.x-box.left)/box.width)):.5;
  previewSelectionPin={q,lane,preferEnd:q===canvas.chartData.end,
    x:box.left+box.width*lane-viewport.left,
    y:box.top+canvasY(canvas.chartData,q)*previewScale-viewport.top};
}
function selectedPreviewAnchor(){
  if(!previewSelectionPin)return null;
  const pin=previewSelectionPin,box=previewScroller.getBoundingClientRect();
  return {...pin,pinned:true,x:box.left+Math.max(0,Math.min(pin.x,previewScroller.clientWidth)),
    y:box.top+Math.max(0,Math.min(pin.y,previewScroller.clientHeight))};
}
function refreshPreviewSelectionPin(){
  if(!previewSelectionPin)return;
  const pin=previewSelectionPin,canvas=previewPointCanvas(pin.q,pin.preferEnd);
  if(!canvas)return;
  const box=canvas.getBoundingClientRect(),viewport=previewScroller.getBoundingClientRect();
  const x=box.left+box.width*pin.lane,y=box.top+canvasY(canvas.chartData,pin.q)*previewScale;
  if(x>=viewport.left&&x<=viewport.left+previewScroller.clientWidth&&
     y>=viewport.top&&y<=viewport.top+previewScroller.clientHeight){
    pin.x=x-viewport.left;
    pin.y=y-viewport.top;
  }
}
function previewColumnsByMeasures(columns,count){
  const measures=columns.flatMap(c=>c.measures),result=[];
  for(let i=0;i<measures.length;i+=count){
    const rows=measures.slice(i,i+count),lo=rows[0][1],last=rows.at(-1),hi=last[1]+last[2];
    const sources=columns.filter(c=>c.start<hi&&c.end>lo)
      .map(c=>({...c,measures:c.measures.filter(m=>m[1]>=lo&&m[1]<hi)}));
    // Reuse event clipping, but keep whole measures regardless of their height.
    result.push(...ChartViewport.regroup(sources,Infinity));
  }
  return result;
}
function layoutPreview(anchor=null){
  if(!chart||!previewData)return;
  const columns=$('chart-preview-columns'),scroller=$('chart-preview-scroll'),space=$('chart-preview-space');
  const rebuild=previewLayoutSource!==previewData||previewLayoutMeasureCount!==previewMeasuresPerColumn||!columns.children.length;
  if(rebuild){
    // Only the measure setting or new chart data changes the fixed scene.
    const data=previewColumnsByMeasures(previewData.columns,previewMeasuresPerColumn);
    const fragment=document.createDocumentFragment();
    for(const d of data){
      const section=el('div',undefined,'chart-preview-column');
      const first=d.measures[0][0],last=d.measures.at(-1)[0];
      section.append(el('div',first===last?`${first}마디`:`${first}–${last}마디`,'chart-column-label'));
      const canvas=el('canvas');canvas.setAttribute('aria-label',`${chart.song} ${first}–${last}마디 BT·FX·노브 전사. 두 지점 클릭으로 구간 선택, 드래그로 이동, 두 손가락으로 확대·축소`);
      canvas.setAttribute('role','img');canvas.chartData=d;
      canvas.style.width=`${96*defaultPreviewScale}px`;
      canvas.style.height=`${d.measures.reduce((h,m)=>h+m[2]*m[3],0)*defaultPreviewScale}px`;
      section.style.flexBasis=section.style.width=`${96*defaultPreviewScale}px`;
      section.append(canvas);fragment.append(section);
    }
    columns.replaceChildren(fragment);previewLayoutSource=previewData;previewLayoutMeasureCount=previewMeasuresPerColumn;
  }
  const factor=previewScale/defaultPreviewScale;
  const padX=scroller.clientWidth,padY=scroller.clientHeight;
  columns.style.left=`${padX}px`;columns.style.top=`${padY}px`;
  columns.style.transform=`scale(${factor})`;
  space.style.width=`${Math.ceil(columns.offsetWidth*factor+padX*2)}px`;
  space.style.height=`${Math.ceil(columns.offsetHeight*factor+padY*2)}px`;
  previewLayoutHeight=scroller.clientHeight;
  previewLayoutWidth=scroller.clientWidth;
  if(anchor){
    const canvas=previewPointCanvas(anchor.q,anchor.preferEnd);
    if(canvas){
      const box=canvas.getBoundingClientRect();
      scroller.scrollLeft+=box.left+box.width*anchor.lane-anchor.x;
      scroller.scrollTop+=box.top+canvasY(canvas.chartData,anchor.q)*previewScale-anchor.y;
    }
  }else if(rebuild){
    scroller.scrollLeft=Math.max(0,padX-18);
    scroller.scrollTop=Math.max(0,padY+columns.offsetHeight*factor-scroller.clientHeight+24);
  }
  $('preview-zoom-level').textContent=`${Math.round(previewScale/defaultPreviewScale*100)}%`;
  $('preview-zoom-out').disabled=previewScale<=minPreviewScale;
  $('preview-zoom-in').disabled=previewScale>=maxPreviewScale;
  renderVisiblePreview();
}
function zoomPreview(scale,anchor=null){
  // Explicit pinch/wheel anchors follow the user's fingers, even after selection.
  anchor=anchor||selectedPreviewAnchor()||centerPreviewAnchor();
  if(previewZoomFrame){cancelAnimationFrame(previewZoomFrame);previewZoomFrame=0;pendingPreviewZoom=null;}
  previewScale=Math.max(minPreviewScale,Math.min(maxPreviewScale,scale));
  layoutPreview(anchor);
}
function setPreviewExpanded(expanded){
  const dialog=$('editor-dialog');
  if(dialog.classList.contains('chart-expanded')===expanded)return;
  const anchor=chart&&previewData?centerPreviewAnchor():null;
  releaseEditorFrame();
  dialog.classList.toggle('chart-expanded',expanded);
  const button=$('preview-expand');
  button.textContent=expanded?'돌아가기':'크게 보기';
  button.setAttribute('aria-pressed',String(expanded));
  if(view==='chart'&&dialog.open){
    const box=previewScroller.getBoundingClientRect();
    if(anchor){anchor.x=box.left+box.width/2;anchor.y=box.top+box.height/2;}
    layoutPreview(anchor);
    if(!expanded)freezeEditorFrame();
  }
}
let dragSelection=null;
function pointerBeat(event, fallback) {
  const target=document.elementFromPoint(event.clientX,event.clientY);
  let canvas=target?.tagName==='CANVAS' && target.closest('#chart-preview-columns') ? target : fallback;
  if(fallback && target!==canvas){
    const canvases=[...$('chart-preview-columns').querySelectorAll('canvas')];
    canvas=canvases.reduce((best,c)=>{
      const distance=el=>{const r=el.getBoundingClientRect();return Math.max(r.left-event.clientX,0,event.clientX-r.right);};
      return !best||distance(c)<distance(best)?c:best;
    },null)||fallback;
  }
  if (!canvas?.chartData) return null;
  const d=canvas.chartData, box=canvas.getBoundingClientRect();
  let fromBottom=Math.max(0,Math.min(box.height,box.bottom-event.clientY))/box.height*d.measures.reduce((h,m)=>h+m[2]*m[3],0);
  let q=d.end;
  for (const m of d.measures) {const size=m[2]*m[3];if(fromBottom<=size){q=m[1]+fromBottom/m[3];break;}fromBottom-=size;}
  if($('selection-snap').value==='events') {
    const qs=[...chart.points.map(p=>p.q),...chart.measures.map(m=>m.quarter_beat_start),chart.end].filter(q=>q>=d.start&&q<=Math.min(d.end,chart.end));
    q=qs.reduce((a,b)=>Math.abs(b-q)<Math.abs(a-q)?b:a,qs[0]??q);
  } else {const step=Number($('selection-snap').value);q=Math.round(q/step)*step;}
  return Math.max(0,Math.min(chart.end,q));
}
function selectPreviewPoint(q,point=null){
  if(q===null)return;
  if(selectionAnchor===null){
    selectionAnchor=q;
    rememberPreviewSelection(q,point);
    status('첫 지점을 표시했습니다. 드래그로 이동한 뒤 두 번째 지점을 클릭하세요.');
  }else{
    const a=Math.min(selectionAnchor,q),b=Math.max(selectionAnchor,q);
    if(b===a){status('첫 지점과 다른 위치를 클릭해주세요.');return;}
    selection.start=beatPosition(a);selection.end=beatPosition(b);
    selectionAnchor=null;
    status('구간을 선택했습니다. 다시 클릭하면 새 구간의 첫 지점을 지정합니다.');
  }
  paintSelection();updateSubmit();
}
const previewScroller=$('chart-preview-scroll');
new ResizeObserver(()=>{
  if(!chart||!previewData||!$('editor-dialog').open)return;
  if(Math.abs(previewScroller.clientHeight-previewLayoutHeight)>1||Math.abs(previewScroller.clientWidth-previewLayoutWidth)>1){
    const anchor=selectedPreviewAnchor()||centerPreviewAnchor();
    if(previewLayoutFrame)cancelAnimationFrame(previewLayoutFrame);
    previewLayoutFrame=requestAnimationFrame(()=>{previewLayoutFrame=0;layoutPreview(anchor);});
  }else renderVisiblePreview();
}).observe(previewScroller);
previewScroller.addEventListener('scroll',()=>{
  if(!previewPaintFrame)previewPaintFrame=requestAnimationFrame(()=>{previewPaintFrame=0;renderVisiblePreview();});
});
const previewPointers=new Map();
let previewPinch=null,previewTouchConsumed=false,previewZoomFrame=0,pendingPreviewZoom=null;
const pinchGeometry=()=>{
  const [a,b]=[...previewPointers.values()];
  return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,distance:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y))};
};
function queuePreviewZoom(scale,anchor){
  pendingPreviewZoom={scale:Math.max(minPreviewScale,Math.min(maxPreviewScale,scale)),anchor};
  if(!previewZoomFrame)previewZoomFrame=requestAnimationFrame(()=>{
    previewZoomFrame=0;const next=pendingPreviewZoom;pendingPreviewZoom=null;zoomPreview(next.scale,next.anchor);
  });
}
previewScroller.addEventListener('wheel',event=>{
  if(!event.ctrlKey){if(previewSelectionPin)requestAnimationFrame(refreshPreviewSelectionPin);return;}
  if(chartLoading||!chart||!previewData)return;
  event.preventDefault();
  const unit=event.deltaMode===1?16:event.deltaMode===2?previewScroller.clientHeight:1;
  const delta=Math.max(-480,Math.min(480,event.deltaY*unit));
  const scale=pendingPreviewZoom?.scale??previewScale;
  queuePreviewZoom(scale*Math.exp(-delta*.002),previewAnchor(event.clientX,event.clientY));
},{passive:false});
previewScroller.addEventListener('pointerdown',event=>{
  if(event.button!==0 || chartLoading || !chart)return;
  const q=pointerBeat(event);
  const box=previewScroller.getBoundingClientRect();
  if(event.clientX>=box.left+previewScroller.clientWidth || event.clientY>=box.top+previewScroller.clientHeight)return;
  event.preventDefault(); const canvas=event.target;
  previewPointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
  previewScroller.setPointerCapture(event.pointerId);
  if(previewPointers.size>=2){
    const geometry=pinchGeometry();
    previewPinch={...geometry,scale:previewScale,anchor:previewAnchor(geometry.x,geometry.y)};
    previewTouchConsumed=true;dragSelection=null;
    previewScroller.classList.remove('navigating');
    return;
  }
  if(previewTouchConsumed)return;
  dragSelection={q,canvas,id:event.pointerId,old:[selection.start,selection.end],
    x:event.clientX,y:event.clientY,scrollLeft:previewScroller.scrollLeft,
    scrollTop:previewScroller.scrollTop,moved:false};
});
previewScroller.addEventListener('pointermove',event=>{
  if(!previewPointers.has(event.pointerId))return;
  previewPointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
  if(previewPinch&&previewPointers.size>=2){
    const geometry=pinchGeometry();event.preventDefault();
    queuePreviewZoom(previewPinch.scale*geometry.distance/previewPinch.distance,
      previewPinch.anchor?{...previewPinch.anchor,x:geometry.x,y:geometry.y}:null);
    return;
  }
  if(previewTouchConsumed)return;
  if(!dragSelection)return;
  if(event.pointerId!==dragSelection.id)return;
  const dx=event.clientX-dragSelection.x, dy=event.clientY-dragSelection.y;
  if(Math.hypot(dx,dy)>6)dragSelection.moved=true;
  if(dragSelection.moved){
    previewScroller.classList.add('navigating');
    previewScroller.scrollLeft=dragSelection.scrollLeft-dx;
    previewScroller.scrollTop=dragSelection.scrollTop-dy;
    renderVisiblePreview();
    return;
  }
});
function finishPreviewPointer(event,cancelled=false){
  previewPointers.delete(event.pointerId);
  if(previewTouchConsumed){
    if(previewPointers.size<2)previewPinch=null;
    if(!previewPointers.size)previewTouchConsumed=false;
    dragSelection=null;previewScroller.classList.remove('navigating');return;
  }
  if(!dragSelection||event.pointerId!==dragSelection.id)return;
  const gesture=dragSelection;
  previewScroller.classList.remove('navigating');
  dragSelection=null;
  if(gesture.moved)refreshPreviewSelectionPin();
  if(!cancelled&&!gesture.moved && Math.hypot(event.clientX-gesture.x,event.clientY-gesture.y)<=6)
    selectPreviewPoint(gesture.q,{x:gesture.x,y:gesture.y,canvas:gesture.canvas});
}
previewScroller.addEventListener('pointerup',event=>finishPreviewPointer(event));
previewScroller.addEventListener('pointercancel',event=>finishPreviewPointer(event,true));
previewScroller.addEventListener('lostpointercapture',event=>finishPreviewPointer(event,true));
$('preview-zoom-out').onclick=()=>zoomPreview(previewScale/1.2);
$('preview-zoom-in').onclick=()=>zoomPreview(previewScale*1.2);
$('preview-zoom-reset').onclick=()=>zoomPreview(defaultPreviewScale);
$('preview-expand').onclick=()=>setPreviewExpanded(!$('editor-dialog').classList.contains('chart-expanded'));
$('preview-measures-per-column').onchange=event=>{
  const count=Number(event.target.value);
  if(![2,4,8,12,16].includes(count)||count===previewMeasuresPerColumn)return;
  const anchor=selectedPreviewAnchor()||centerPreviewAnchor();
  previewMeasuresPerColumn=count;
  layoutPreview(anchor);
};
$('selection-clear').onclick=()=>{if(!chart||chartLoading)return;selectionAnchor=null;previewSelectionPin=null;paintSelection();updateSubmit();status('다음 클릭으로 새 구간의 첫 지점을 지정하세요.');};
$('view-selection').onclick=showSelectedRange;
function readQuery() {
  return {mode:'chart', chart_key:selected?.key, start:selection.start, end:selection.end,
    hold_mode:'strict', knob:$('knob').value, limit:resultsPerPage, unique_songs:true,
    mirror:$('mirror').checked, allow_same_song:$('same-song').checked,
    speed_min:$('speed-min').value, speed_max:$('speed-max').value};
}
function rangeText(p) { return `${p.measure}:${fmt(p.beat_offset,6)}`; }
function clearResults(){
  ++searchRequest;resultSet=null;
  $('results-pagination').hidden=true;$('results-status').textContent='';
}
function updateMore(){
  $('results-pagination').hidden=!resultSet?.pagination.has_more;
  $('results-more').disabled=busy;
  $('results-more').textContent=busy?'불러오는 중…':'더보기';
}
function showResults(data) {
  resultSet={data,pagination:data.pagination,seen:new Set()};
  $('results').hidden=false;
  const m=data.metrics;
  $('result-count').textContent=`${fmt(data.pagination.total,0)}개`;
  const chartQuery=data.query.chart_key!=='explicit';
  const scope=chartQuery?(data.options.allow_same_song?'같은 곡의 다른 구간 포함 · 선택 구간 제외':'다른 곡만 검색 · 같은 곡 전체 제외'):'전체 채보 검색';
  $('result-summary').textContent=`${data.query.song} · ${rangeText(data.query.start)} → ${rangeText(data.query.end)} | ${scope} | ${fmt(m.elapsed_seconds)}초 · ${fmt(m.phrases_compared,0)}개 구절 정밀 비교`;
  const fragment=document.createDocumentFragment();
  if(!data.results.length) {
    const empty=el('div',undefined,'empty-state');
    empty.append(el('div','∅','empty-glyph'),el('h3',chartQuery&&!data.options.allow_same_song?'다른 곡에서 일치하는 구절이 없습니다.':'일치하는 구절이 없습니다.'));
    if(chartQuery&&!data.options.allow_same_song){
      const retry=el('button','같은 곡의 다른 구절도 검색','secondary');retry.type='button';
      retry.onclick=()=>{$('same-song').checked=true;runSearch({...data.request,allow_same_song:true});};empty.append(retry);
    }
    fragment.append(empty);
  }
  $('result-list').replaceChildren(fragment);
  appendResults(data.results);
  updateMore();
  if($('editor-dialog').open)$('results').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});
}
function appendResults(results){
  const data=resultSet.data,fragment=document.createDocumentFragment();
  for(const r of results) {
    if(resultSet.seen.has(r.song_identity))continue;
    resultSet.seen.add(r.song_identity);
    const c=r.candidate,item=catalog.find(item=>item.key===c.chart_key)||{key:c.chart_key,title:c.song,difficulty:c.difficulty,level:null};
    const open=()=>Explorer.openRange({chart_key:c.chart_key,start:`${c.start.measure}:${c.start.beat_offset}`,end:`${c.end.measure}:${c.end.beat_offset}`,sha:c.source_chart_sha256});
    const card=chartCard({...item,title:c.song},open);
    card.classList.add('result-card');card.setAttribute('aria-label',`${c.song} ${difficultyLabel(c.difficulty)} ${rangeText(c.start)} → ${rangeText(c.end)}`);
    const result=el('div',undefined,'result-item'),footer=el('div',undefined,'result-footer'),s=r.speed;
    result.dataset.songId=r.song_identity;
    const speed=el('span','속도 비율 ');speed.append(el('strong',s.min_rate_ratio===null?'판정 불가':`${fmtRange(s.min_rate_ratio,s.max_rate_ratio)}×`));
    const compare=el('button','비교','secondary');compare.type='button';compare.onclick=()=>Explorer.compare(data,r);
    footer.append(speed,compare);result.append(card,footer);fragment.append(result);
  }
  $('result-list').append(fragment);
}
async function runSearch(body) {
  if(busy)return;
  clearResults();const request=searchRequest;
  body={...body,unique_songs:true,limit:resultsPerPage,offset:0};delete body.expected_generation;
  $('results').hidden=true;$('comparison').hidden=true;
  busy=true;updateSubmit();$('submit').textContent='검색 중…';status('전체 색인에서 같은 버튼 구조를 찾고 있습니다…');
  $('result-list').setAttribute('aria-busy','true');
  try {const data=await api('/api/search',body);if(request!==searchRequest)return;data.request={...body};showResults(data);status(`검색 완료 · ${fmt(data.pagination.total,0)}개 일치`);}
  catch(e) {if(request===searchRequest)status(e.message,true);}
  finally {busy=false;updateSubmit();updateMore();$('submit').replaceChildren(document.createTextNode('검색 '),el('span','↗'));$('result-list').setAttribute('aria-busy','false');}
}
async function loadMore(){
  if(busy||!resultSet?.pagination.has_more)return;
  const state=resultSet,request=searchRequest;
  const body={...state.data.request,offset:state.pagination.next_offset,expected_generation:state.data.metrics.generation};
  busy=true;updateSubmit();updateMore();$('results-status').textContent='';
  $('result-list').setAttribute('aria-busy','true');
  try{
    const data=await api('/api/search',body);
    if(request!==searchRequest||state!==resultSet)return;
    appendResults(data.results);state.pagination=data.pagination;
  }catch(e){if(request===searchRequest)$('results-status').textContent=e.message;}
  finally{busy=false;updateSubmit();updateMore();$('result-list').setAttribute('aria-busy','false');}
}
$('results-more').onclick=loadMore;
$('search-form').addEventListener('submit',event=>{event.preventDefault();runSearch(readQuery());});
$('song-filter').addEventListener('input',async()=>{catalogPage=0;if(await ensureCatalogComplete())renderCatalog();});
document.querySelectorAll('[data-level]').forEach(b=>b.onclick=()=>{
  const value=b.dataset.level;
  if(value==='all')selectedLevels.clear();
  else if(selectedLevels.has(value))selectedLevels.delete(value);else selectedLevels.add(value);
  if(!selectedLevels.size)selectedConstants.clear();
  catalogPage=0;refreshCatalogScope();
});
$('difficulty-filters').addEventListener('click',event=>{
  const button=event.target.closest('button[data-chart-type]');if(!button)return;
  chartType=button.dataset.chartType;catalogPage=0;refreshCatalogScope();
});
$('constant-options').addEventListener('click',async event=>{
  const button=event.target.closest('button[data-constant]');if(!button)return;
  if(button.dataset.constant==='all'){
    for(const value of selectedConstants)if(Math.floor(value)===Number(button.dataset.constantLevel))selectedConstants.delete(value);
  }else{
    const value=Number(button.dataset.constant);
    if(selectedConstants.has(value))selectedConstants.delete(value);else selectedConstants.add(value);
  }
  catalogPage=0;updateFilterButtons();if(await ensureCatalogComplete())renderCatalog();
});
$('song-sort').onchange=async()=>{catalogPage=0;if(await ensureCatalogComplete())renderCatalog();};
$('filter-reset').onclick=()=>{
  selectedLevels.clear();selectedConstants.clear();chartType='all';catalogPage=0;$('song-filter').value='';$('song-sort').value='recent';
  refreshCatalogScope();
};
$('catalog-back-ten').onclick=()=>goToCatalogPage(catalogPage-10);
$('catalog-prev').onclick=()=>goToCatalogPage(catalogPage-1);
$('catalog-next').onclick=()=>goToCatalogPage(catalogPage+1);
$('catalog-forward-ten').onclick=()=>goToCatalogPage(catalogPage+10);
$('catalog-pages').addEventListener('click',event=>{
  const button=event.target.closest('button[data-page]');
  if(button)goToCatalogPage(Number(button.dataset.page));
});
compactCatalogPager.addEventListener('change',()=>renderCatalogPager(catalogPageCount));
$('library-back').onclick=()=>returnToLibrary();
$('editor-dialog').addEventListener('cancel',event=>{
  event.preventDefault();
  if($('editor-dialog').classList.contains('chart-expanded'))setPreviewExpanded(false);
  else returnToLibrary();
});
$('editor-dialog').addEventListener('close',()=>{if(view==='chart')returnToLibrary();});
$('editor-dialog').addEventListener('click',event=>{
  if(event.target!==$('editor-dialog'))return;
  const rect=$('editor-dialog').getBoundingClientRect();
  if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)returnToLibrary();
});
document.querySelector('.brand').onclick=event=>{if(event.button===0&&!event.ctrlKey&&!event.metaKey){event.preventDefault();returnToLibrary();}};
window.addEventListener('popstate',applyRoute);

startCatalogLoading();
