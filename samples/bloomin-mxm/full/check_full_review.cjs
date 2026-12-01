// Exercise generated rendering and controls without a browser or dependencies.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const fragment='C:/Users/Manig/.codex/visualizations/2026/10/23/01a1694a-00ec-7e13-abd0-9aa228e8f042/bloomin-full-chart-review.html';
const html=fs.readFileSync(fragment,'utf8');
const json=html.match(/<script type="application\/json" class="full-data">([\s\S]*?)<\/script>/)[1];
const code=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const data=JSON.parse(json);
class Element {
  constructor(tag='div'){this.tag=tag;this.children=[];this.attrs={};this.listeners={};this.value='';this.textContent='';this.width=584;}
  get options(){return this.children;}
  appendChild(n){this.children.push(n);return n;}
  replaceChildren(){this.children=[];}
  setAttribute(k,v){if(k!=='href')assert(!String(v).match(/undefined|NaN|Infinity/),`${k}: invalid attribute value`);this.attrs[k]=String(v);}
  addEventListener(k,fn){this.listeners[k]=fn;}
  getBoundingClientRect(){return{width:this.width};}
}
const selectors=['.full-data','.measure-select','.time-select','.reconstructed','.original','.previous','.next','.readout','.time-value','.window-values','.pattern-values','.review-issues','.coverage-label'];
const nodes=Object.fromEntries(selectors.map(s=>[s,new Element(s)]));nodes['.full-data'].textContent=json;
const root={querySelector:s=>{assert(nodes[s],s);return nodes[s];}};
vm.runInNewContext(code,{document:{getElementById:()=>root,createElementNS:(ns,t)=>new Element(t),createElement:t=>new Element(t)},window:{openai:{widgetState:null,setWidgetState:async()=>{}},addEventListener:()=>{}},ResizeObserver:class{observe(){}},console});
assert(nodes['.measure-select'].options.length===135);
let windows=0,timeSelections=0;
for(const width of [584,216]){
  nodes['.reconstructed'].width=width;
  for(let m=1;m<=135;m++){
    nodes['.measure-select'].value=String(m);nodes['.measure-select'].listeners.change();
    assert(nodes['.window-values'].textContent.startsWith(m+'–'));
    assert(nodes['.original'].children.some(n=>n.tag==='svg'));
    for(const index of [0,Math.floor(Number(nodes['.time-select'].max)/2),Number(nodes['.time-select'].max)]){
      nodes['.time-select'].value=String(index);nodes['.time-select'].listeners.input();
      assert(nodes['.time-value'].textContent.includes('마디'));
      assert(nodes['.readout'].textContent.length);timeSelections++;
    }
    windows++;
  }
}
nodes['.measure-select'].value='55';nodes['.measure-select'].listeners.change();assert(nodes['.pattern-values'].textContent.includes('BT·FX 복합'));
nodes['.next'].listeners.click();assert(nodes['.measure-select'].value==='57');
nodes['.previous'].listeners.click();assert(nodes['.measure-select'].value==='55');
console.log(JSON.stringify({widths:[584,216],measure_windows:windows,time_selections:timeSelections,navigation:'pass',classification_55:'pass',status:'pass'}));
