// Check every selection and important held-state example without a browser.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const path='C:/Users/Manig/.codex/visualizations/2026/10/23/01a1694a-00ec-7e13-abd0-9aa228e8f042/compound-trill-review.html';
const html=fs.readFileSync(path,'utf8');
assert(/^<div id="compound-trill-review">\r?\n/.test(html));
assert(!html.includes('__COMPOUND_DATA__'));
const raw=html.match(/<script type="application\/json" class="comparison-data">([\s\S]*?)<\/script>/)[1];
const code=html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
const data=JSON.parse(raw);
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.listeners={};this.value='';this.textContent='';this.width=568;}
 appendChild(e){this.children.push(e);return e;}
 replaceChildren(){this.children=[];}
 setAttribute(k,v){if(k!=='src')assert(!/undefined|NaN|Infinity/.test(String(v)),k);this.attrs[k]=String(v);}
 addEventListener(k,fn){this.listeners[k]=fn;}
 getBoundingClientRect(){return{width:this.width};}
}
const selectors=['.comparison-data','.case-select','.measure-select','.state-select','.lane-plot','.plot-holder','.pattern-label','.tempo-label','.source-link','.time-label','.state-readout','.source-picture'];
const nodes=Object.fromEntries(selectors.map(s=>[s,new Element(s)]));nodes['.comparison-data'].textContent=raw;
const root={querySelector:s=>{assert(nodes[s],s);return nodes[s];}};
let globals,latest;
vm.runInNewContext(code,{document:{getElementById:()=>root,createElement:t=>new Element(t),createElementNS:(ns,t)=>new Element(t)},window:{openai:{widgetState:null,setWidgetState:async s=>{latest=s;}},addEventListener:(name,fn)=>{globals=fn;}},ResizeObserver:class{observe(){}},console});
let views=0,states=0;
for(const width of [568,320]){
 nodes['.plot-holder'].width=width;
 for(let c=0;c<data.cases.length;c++){
  nodes['.case-select'].value=String(c);nodes['.case-select'].listeners.change();
  assert(nodes['.measure-select'].children.length===data.cases[c].measures.length);
  for(let m=0;m<data.cases[c].measures.length;m++){
   nodes['.measure-select'].value=String(m);nodes['.measure-select'].listeners.change();
   assert(nodes['.source-picture'].attrs.src.startsWith('data:image/png;base64,'));
   const record=data.cases[c].measures[m];
   for(const s of [0,Math.floor((record.states.length-1)/2),record.states.length-1]){
    nodes['.state-select'].value=String(s);nodes['.state-select'].listeners.input();
    assert(nodes['.time-label'].textContent.startsWith(record.measure+'마디'));
    assert(nodes['.state-readout'].textContent.includes('새 입력'));
    assert(nodes['.lane-plot'].attrs.viewBox===`0 0 ${width} 264`);
    assert(latest.modelContent.measure===record.measure);
    states++;
   }
   views++;
  }
 }
}
const select=(c,m,t)=>{nodes['.case-select'].value=String(c);nodes['.case-select'].listeners.change();nodes['.measure-select'].value=String(m);nodes['.measure-select'].listeners.change();const i=data.cases[c].measures[m].states.findIndex(s=>Math.abs(s.beat_offset-t)<1e-5);assert(i>=0);nodes['.state-select'].value=String(i);nodes['.state-select'].listeners.input();};
select(0,0,1.5);assert(nodes['.state-readout'].textContent.includes('유지 B·C'));assert(nodes['.state-readout'].textContent.includes('끝난 롱 A·D'));
select(5,0,0);assert(nodes['.state-readout'].textContent.includes('유지 A·FX-L·FX-R'));
select(7,0,1);assert(nodes['.state-readout'].textContent.includes('새 입력 C·FX-R'));
globals({detail:{globals:{widgetState:{privateContent:{caseIndex:6,measureIndex:0,stateIndex:1}}}}});
assert(nodes['.time-label'].textContent.startsWith('33마디'));
assert(data.cases[6].measures[0].chips.filter(c=>c.lane==='BT-C').length===11);
console.log(JSON.stringify({cases:data.cases.length,measure_views:views,state_selections:states,widths:[568,320],held_state_examples:'pass',restore_state:'pass',status:'pass'}));
