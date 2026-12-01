// Check selected-only display with uneven measure spacing and column boundaries.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const code=fs.readFileSync('search_index/web_assets/explorer.js','utf8');
const drawCalls=[],paintCalls=[],targets={};
let density=2;
function element(tag){
  const node={tag,style:{},dataset:{},children:[],setAttribute(){},
    append(...children){this.children.push(...children)},replaceChildren(...children){this.children=children}};
  if(tag==='canvas')node.getContext=()=>({getTransform:()=>({a:density}),
    drawImage:(...args)=>drawCalls.push(args.slice(1))});
  return node;
}
const context=vm.createContext({Math,Number,parseFloat,String,document:{createDocumentFragment:()=>element('fragment')},
  el:element,$:id=>targets[id]??=(element('target')),
  canvasY:(d,q)=>{
    let remaining=d.measures.reduce((sum,m)=>sum+m[2]*m[3],0);
    for(const m of d.measures){if(q<=m[1]+m[2])return remaining-(q-m[1])*m[3];remaining-=m[2]*m[3]}
    return 0;
  },
  paintChart:(canvas,d,start,end)=>{
    paintCalls.push({start,end,data:d});canvas.width=96*density;
    canvas.height=Math.round(d.measures.reduce((sum,m)=>sum+m[2]*m[3],0)*density);
    canvas.style.width='192px';
  }});
vm.runInContext(code.slice(code.indexOf('  function comparisonCharts('),code.indexOf('  async function compare(')),context);
const columns=[
  {song:'fixture',difficulty:'MXM',start:0,end:4,measures:[[1,0,4,48]],holds:[[4,1,5]],paths:[[0,[[0,0],[6,1]]]]},
  {song:'fixture',difficulty:'MXM',start:4,end:8,measures:[[2,4,4,96]],holds:[[4,1,5]],paths:[[0,[[0,0],[6,1]]]]},
  {song:'fixture',difficulty:'MXM',start:8,end:12,measures:[[3,8,4,48]],holds:[],paths:[]}
];
const before=JSON.stringify(columns);
context.comparisonCharts('multi',{selection:[2,6],columns});
const canvases=targets.multi.children[0].children.map(section=>section.children[0]);
assert.equal(canvases.length,2); // The unselected third column is absent.
assert.deepEqual(canvases.map(c=>[c.dataset.start,c.dataset.end]),[['2','4'],['4','6']]);
assert.deepEqual(canvases.map(c=>c.height),[192,384]);
assert.deepEqual(canvases.map(c=>c.style.height),['192px','384px']);
assert.deepEqual(drawCalls,[[0,0,192,192,0,0,192,192],[0,384,192,384,0,0,192,384]]);
assert.equal(JSON.stringify(columns),before); // Holds and knobs keep full source context.
assert.equal(paintCalls[0].data,columns[0]);
// A one-beat selection crossing an uneven-spacing measure boundary, at DPR 1.5.
density=3;drawCalls.length=0;
context.comparisonCharts('uneven',{selection:[3.5,4.5],columns:[{
  ...columns[0],end:8,measures:[[1,0,4,48],[2,4,4,96]]}]});
const single=targets.uneven.children[0].children[0].children[0];
assert.equal(single.height,216); // (0.5*48 + 0.5*96) * 3 device pixels.
assert.equal(single.style.height,'144px');
assert.deepEqual(drawCalls[0],[0,1008,288,216,0,0,288,216]);
context.comparisonCharts('short',{selection:[.25,.5],columns:[columns[0]]});
assert.equal(targets.short.children[0].children[0].children[0].style.height,'24px');
console.log('Selected-only crop, column boundaries, uneven spacing, DPR and source preservation passed.');
