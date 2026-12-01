// Pure display-layout and gesture-state checks; no browser automation.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const context=vm.createContext({document:{getElementById:()=>null}});
vm.runInContext(fs.readFileSync('tools/json-chart-renderer.js','utf8')+'\nthis.viewport=ChartViewport;',context);
const clean=x=>JSON.parse(JSON.stringify(x));
const source=[{song:'fixture',start:0,end:8,measures:[[1,0,4,48],[2,4,4,48]],tempo:[[0,205]],
  chips:[[0,0],[1,3.75],[2,4],[3,7.5]],holds:[[4,2,6]],slams:[[0,4,0,1]],paths:[[0,[[0,0],[4,.5],[8,1]]]]}];
const frozen=JSON.stringify(source),columns=clean(context.viewport.regroup(source,300));
assert(columns.every(c=>c.measures.reduce((h,m)=>h+m[2]*m[3],0)<=300));
assert.equal(columns[0].start,0);assert.equal(columns.at(-1).end,8);
assert.deepEqual(columns.flatMap(c=>c.chips),source.flatMap(c=>c.chips));
assert.deepEqual(columns.flatMap(c=>c.slams),source.flatMap(c=>c.slams));
assert.equal(columns.reduce((sum,c)=>sum+c.holds.reduce((s,h)=>s+h[2]-h[1],0),0),4);
assert.equal(JSON.stringify(source),frozen);
assert.deepEqual(clean(context.viewport.clipPath([[0,0],[4,1]],1,3)),[[1,.25],[3,.75]]);
assert(context.viewport.regroup(source,500).length<context.viewport.regroup(source,150).length);
const odd=[{...source[0],end:4.333333,measures:[[1,0,1.333333,300],[2,1.333333,3,24]]}];
const parts=clean(context.viewport.regroup(odd,180));
assert(Math.abs(parts.reduce((s,c)=>s+c.measures.reduce((h,m)=>h+m[2],0),0)-4.333333)<1e-8);
assert(parts.every(c=>c.measures.reduce((h,m)=>h+m[2]*m[3],0)<=180+1e-8));

const handlers={},frames=[],selected=[],zooms=[];
const scroller={clientWidth:390,clientHeight:500,scrollLeft:0,scrollTop:0,
  getBoundingClientRect:()=>({left:0,top:0}),setPointerCapture:()=>{},classList:{add:()=>{},remove:()=>{}},
  addEventListener:(name,fn)=>handlers[name]=fn};
const gesture=vm.createContext({Map,Math,previewScroller:scroller,chart:{},chartLoading:false,
  previewData:{},minPreviewScale:.0625,maxPreviewScale:2.5,
  previewSelectionPin:null,refreshPreviewSelectionPin:()=>{},
  previewScale:1.25,defaultPreviewScale:1.25,dragSelection:null,selection:{start:'1:0',end:'2:0'},
  pointerBeat:()=>2,previewAnchor:(x,y)=>({q:2,lane:.5,x,y}),
  selectPreviewPoint:q=>selected.push(q),renderVisiblePreview:()=>{},
  zoomPreview:(scale,anchor)=>zooms.push({scale,anchor}),
  requestAnimationFrame:fn=>{frames.push(fn);return frames.length;},$:()=>({})});
const app=fs.readFileSync('search_index/web_assets/app.js','utf8');
vm.runInContext(app.slice(app.indexOf('function previewColumnsByMeasures('),app.indexOf('function layoutPreview(')),context);
// Whole-bar grouping must survive different signatures/spacing and source seams.
let q=0;
const measureRows=Array.from({length:17},(_,i)=>{const beats=[3,4,5][i%3],row=[i+1,q,beats,[24,48,80][i%3]];q+=beats;return row;});
const complete={...source[0],end:q,measures:measureRows,tempo:[[0,205],[measureRows[7][1],180]],
  chips:[[0,0],[1,measureRows[4][1]],[2,measureRows[8][1]],[3,q-.25]],
  slams:[[0,measureRows[8][1],0,1]],holds:[[4,3,q-5]],paths:[[0,[[0,0],[q,1]]]]};
const paged=[];
for(let i=0;i<17;i+=4){const rows=measureRows.slice(i,i+4),last=rows.at(-1);paged.push({...complete,measures:rows,start:rows[0][1],end:last[1]+last[2]});}
const pagedFrozen=JSON.stringify(paged);
for(const count of [2,4,8,12,16]){
  context.input=paged;context.count=count;
  vm.runInContext('this.grouped=previewColumnsByMeasures(input,count)',context);
  const grouped=clean(context.grouped);
  assert.equal(grouped.length,Math.ceil(17/count));
  assert(grouped.slice(0,-1).every(c=>c.measures.length===count));
  assert.deepEqual(grouped.flatMap(c=>c.measures.map(m=>m.slice(0,4))),measureRows);
  assert.deepEqual(grouped.flatMap(c=>c.chips),complete.chips);
  assert.deepEqual(grouped.flatMap(c=>c.slams),complete.slams);
  assert.equal(grouped.reduce((s,c)=>s+c.holds.reduce((n,h)=>n+h[2]-h[1],0),0),q-8);
  const paths=grouped.flatMap(c=>c.paths.map(p=>p[1]));
  assert(Math.abs(paths.reduce((s,p)=>s+p.at(-1)[0]-p[0][0],0)-q)<1e-8);
  assert(paths.every(p=>p.every(([beat,x])=>Math.abs(x-beat/q)<1e-8)));
  assert.equal(JSON.stringify(paged),pagedFrozen);
}
vm.runInContext(app.slice(app.indexOf('const previewPointers='),app.indexOf("$('selection-clear').onclick=")),gesture);
const event=(id,x,y)=>({button:0,pointerId:id,clientX:x,clientY:y,preventDefault:()=>{},target:{}});
handlers.pointerdown(event(1,100,200));handlers.pointerdown(event(2,200,200));
handlers.pointermove(event(2,300,200));frames.splice(0).forEach(fn=>fn());
assert.equal(zooms.length,1);assert.equal(zooms[0].scale,2.5);
handlers.pointerup(event(2,300,200));handlers.pointerup(event(1,100,200));assert.equal(selected.length,0);
handlers.pointerdown(event(3,150,200));handlers.pointerup(event(3,150,200));assert.deepEqual(selected,[2]);
handlers.pointerdown(event(4,150,200));handlers.pointercancel(event(4,150,200));assert.equal(selected.length,1);
handlers.pointerdown(event(5,150,200));handlers.pointermove(event(5,200,250));handlers.pointerup(event(5,200,250));
assert.equal(selected.length,1);assert.equal(scroller.scrollLeft,-50);
let prevented=0;
const wheel=(ctrl,delta,mode=0)=>({ctrlKey:ctrl,deltaY:delta,deltaMode:mode,clientX:180,clientY:240,preventDefault:()=>prevented++});
const beforeWheel=zooms.length;
handlers.wheel(wheel(false,120));frames.splice(0).forEach(fn=>fn());
assert.equal(prevented,0);assert.equal(zooms.length,beforeWheel);
handlers.wheel(wheel(true,120));handlers.wheel(wheel(true,120));
frames.splice(0).forEach(fn=>fn());
assert.equal(prevented,2);assert(zooms.at(-1).scale<1.25*Math.exp(-.24));
assert.equal(zooms.at(-1).anchor.x,180);
handlers.wheel(wheel(true,-120));frames.splice(0).forEach(fn=>fn());assert(zooms.at(-1).scale>1.25);
handlers.wheel(wheel(true,1000,1));frames.splice(0).forEach(fn=>fn());assert(zooms.at(-1).scale<1.25);
const clamp=vm.createContext({Math,previewScale:1.25,minPreviewScale:.0625,maxPreviewScale:2.5,
  previewZoomFrame:0,pendingPreviewZoom:null,centerPreviewAnchor:()=>null,selectedPreviewAnchor:()=>null,layoutPreview:()=>{}});
vm.runInContext(app.slice(app.indexOf('function zoomPreview('),app.indexOf('let dragSelection=')),clamp);
vm.runInContext('zoomPreview(.01);this.result=previewScale',clamp);assert.equal(clamp.result,.0625);
vm.runInContext('zoomPreview(.125);this.result=previewScale',clamp);assert.equal(clamp.result,.125);
vm.runInContext('zoomPreview(8);this.result=previewScale',clamp);assert.equal(clamp.result,2.5);
let chosenAnchor=null;
clamp.selectedPreviewAnchor=()=>({q:3,x:120,y:200,pinned:true});
clamp.layoutPreview=a=>chosenAnchor=a;
vm.runInContext('zoomPreview(.75,{q:99,x:400,y:400})',clamp);
assert.equal(chosenAnchor.q,99);assert.equal(chosenAnchor.x,400);
vm.runInContext('zoomPreview(.75)',clamp);
assert.equal(chosenAnchor.q,3);assert.equal(chosenAnchor.x,120);

// Zoom changes one scene transform, preserving canvas identity and partitions.
let layouts=0,replacements=0;
const nodes={};
function node(tag){return {tag,style:{},children:[],setAttribute(){},append(...items){for(const item of items){item.parent=this;this.children.push(item);}}};}
const sceneScroller={clientWidth:390,clientHeight:500,scrollLeft:0,scrollTop:0};
const sceneColumns=node('columns');
Object.defineProperties(sceneColumns,{
  offsetWidth:{get:()=>sceneColumns.children.reduce((sum,n)=>sum+parseFloat(n.style.width),0)+Math.max(0,sceneColumns.children.length-1)*12},
  offsetHeight:{get:()=>Math.max(0,...sceneColumns.children.map(n=>parseFloat(n.children[1].style.height)+10))}
});
sceneColumns.replaceChildren=fragment=>{replacements++;sceneColumns.children=fragment.children;};
const scene=vm.createContext({Math,chart:{song:'fixture'},previewData:{columns:paged},previewLayoutSource:null,
  previewMeasuresPerColumn:8,previewLayoutMeasureCount:0,previewScale:1.25,defaultPreviewScale:1.25,minPreviewScale:.0625,maxPreviewScale:2.5,
  ChartViewport:{regroup:(...args)=>{layouts++;return context.viewport.regroup(...args);}},
  document:{createDocumentFragment:()=>node('fragment')},renderVisiblePreview(){},
  $:id=>id==='chart-preview-columns'?sceneColumns:id==='chart-preview-scroll'?sceneScroller:nodes[id]??=(node(id)),
  el:(tag,text)=>{
    const result=node(tag);
    if(tag==='canvas')result.getBoundingClientRect=()=>{
      const factor=scene.previewScale/1.25,width=parseFloat(result.style.width),height=parseFloat(result.style.height);
      return {left:parseFloat(sceneColumns.style.left)-sceneScroller.scrollLeft,
        top:parseFloat(sceneColumns.style.top)+(sceneColumns.offsetHeight-height)*factor-sceneScroller.scrollTop,
        width:width*factor,height:height*factor};
    };
    return result;
  },previewPointCanvas:()=>sceneColumns.children[0].children[1]});
vm.runInContext(app.slice(app.indexOf('function canvasY('),app.indexOf('function paintChart(')),scene);
vm.runInContext(app.slice(app.indexOf('function previewColumnsByMeasures('),app.indexOf('function layoutPreview(')),scene);
vm.runInContext(app.slice(app.indexOf('function layoutPreview('),app.indexOf('function zoomPreview(')),scene);
vm.runInContext('layoutPreview()',scene);
const initialCanvases=sceneColumns.children.map(n=>n.children[1]);
for(const scale of [.0625,.5,2.5,1.25]){
  scene.previewScale=scale;
  vm.runInContext('layoutPreview({q:2,lane:.5,x:120,y:200})',scene);
  assert.deepEqual(sceneColumns.children.map(n=>n.children[1]),initialCanvases);
  const box=initialCanvases[0].getBoundingClientRect();
  assert(Math.abs(box.left+box.width*.5-120)<1e-8);
  assert(Math.abs(box.top+scene.canvasY(initialCanvases[0].chartData,2)*scale-200)<1e-8);
}
assert.equal(layouts,3);assert.equal(replacements,1);
scene.previewMeasuresPerColumn=4;
vm.runInContext('layoutPreview({q:2,lane:.5,x:120,y:200})',scene);
assert.equal(sceneColumns.children.length,5);assert.equal(replacements,2);assert.equal(layouts,8);
assert.notEqual(sceneColumns.children[0].children[1],initialCanvases[0]);
const regroupedCanvas=sceneColumns.children[0].children[1],regroupedBox=regroupedCanvas.getBoundingClientRect();
assert(Math.abs(regroupedBox.left+regroupedBox.width*.5-120)<1e-8);
assert(Math.abs(regroupedBox.top+scene.canvasY(regroupedCanvas.chartData,2)*scene.previewScale-200)<1e-8);
assert.equal(JSON.stringify(paged),pagedFrozen);

// An unselected column stays fully bright instead of receiving a dimming mask.
const overlays=[];
const paint=vm.createContext({Math,window:{devicePixelRatio:2},renderChart(){},
  document:{documentElement:{}},getComputedStyle:()=>({getPropertyValue:()=> '#fff'}),
  canvasY:()=>0});
vm.runInContext(app.slice(app.indexOf('function paintChart('),app.indexOf('function beatPosition(')),paint);
paint.canvas={getContext:()=>({fillRect:(...args)=>overlays.push(args)})};paint.data=source[0];
vm.runInContext('paintChart(canvas,data,20,24,1.25)',paint);
assert.equal(overlays.length,0);

let box={left:100,top:80,width:120,height:250};
const pinCanvas={chartData:{start:0,end:4,measures:[[1,0,4,50]]},getBoundingClientRect:()=>box};
const pinScroller={clientWidth:400,clientHeight:500,getBoundingClientRect:()=>({left:20,top:30})};
const pin=vm.createContext({Math,chart:{end:4},previewScale:1.25,previewSelectionPin:null,
  previewScroller:pinScroller,$:()=>({querySelectorAll:()=>[pinCanvas]})});
vm.runInContext(app.slice(app.indexOf('function canvasY('),app.indexOf('function paintChart(')),pin);
vm.runInContext(app.slice(app.indexOf('function previewPointCanvas('),app.indexOf('function layoutPreview(')),pin);
pin.point={canvas:pinCanvas,x:130};
vm.runInContext('rememberPreviewSelection(1,point);this.before=selectedPreviewAnchor()',pin);
assert.equal(pin.before.x,130);assert.equal(pin.before.y,267.5);
box={left:240,top:120,width:240,height:500};pin.previewScale=2.5;
vm.runInContext('this.after=selectedPreviewAnchor()',pin);
assert.equal(pin.after.x,pin.before.x);assert.equal(pin.after.y,pin.before.y);
vm.runInContext('refreshPreviewSelectionPin();this.panned=selectedPreviewAnchor()',pin);
assert.equal(pin.panned.x,300);assert.equal(pin.panned.y,495);
// A point near the lower edge must not jump up into the bottom padding on zoom.
vm.runInContext('previewSelectionPin.y=490;this.lowerEdge=selectedPreviewAnchor()',pin);
assert.equal(pin.lowerEdge.y,520);
// Focusing an existing range establishes a pin even if no first-point tap occurred.
const rangeFocus=[];
const focus=vm.createContext({chart:{},chartLoading:false,selectionAnchor:null,
  selection:{start:'16:0'},updateSubmit:()=>{},focusSelectedRange:()=>rangeFocus.push('focus'),
  position:()=>60,rememberPreviewSelection:q=>rangeFocus.push(q),paintSelection:()=>{}});
vm.runInContext(app.slice(app.indexOf('function showSelectedRange('),app.indexOf('function focusSelectedRange(')),focus);
vm.runInContext('showSelectedRange()',focus);assert.deepEqual(rangeFocus,['focus',60]);
console.log('Whole-measure columns, preserved event geometry, fixed scene zoom, grouping anchors and gestures passed.');
