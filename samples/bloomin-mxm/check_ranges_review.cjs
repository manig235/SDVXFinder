// Run the fragment's rendering and interaction logic without a browser.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const path='C:/Users/Manig/.codex/visualizations/2026/10/23/01a1694a-00ec-7e13-abd0-9aa228e8f042/bloomin-ranges-review.html';
const html=fs.readFileSync(path,'utf8');
const json=html.match(/<script type="application\/json" class="review-data">([\s\S]*?)<\/script>/)[1];
const code=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const data=JSON.parse(json);
class Element {
  constructor(tag='div'){this.tag=tag;this.children=[];this.attrs={};this.listeners={};this.value='';this.textContent='';this.width=584;}
  get options(){return this.children;}
  appendChild(n){this.children.push(n);return n;}
  replaceChildren(){this.children=[];}
  setAttribute(k,v){assert(!String(v).match(/undefined|NaN|Infinity/),`${k}=${v}`);this.attrs[k]=String(v);}
  addEventListener(k,fn){this.listeners[k]=fn;}
  getBoundingClientRect(){return {width:this.width};}
}
const selectors=['.review-data','.range-select','.window-select','.time-select','.chart','.source','.time-value','.readout','.issues'];
const nodes=Object.fromEntries(selectors.map(s=>[s,new Element(s)]));nodes['.review-data'].textContent=json;
const root={querySelector:s=>{assert(nodes[s],s);return nodes[s];}};
const window={openai:{widgetState:null,setWidgetState:async()=>{}},addEventListener:()=>{}};
vm.runInNewContext(code,{document:{getElementById:id=>root,createElementNS:(ns,t)=>new Element(t),createElement:t=>new Element(t)},window,ResizeObserver:class{observe(){}},console});
let windows=0,times=0;
for(const width of [584,216]){
  nodes['.chart'].width=width;
  for(let r=0;r<data.ranges.length;r++){
    nodes['.range-select'].value=String(r);nodes['.range-select'].listeners.change();
    for(const option of [...nodes['.window-select'].options]){
      nodes['.window-select'].value=String(option.value);nodes['.window-select'].listeners.change();
      const images=nodes['.source'].children.filter(n=>n.tag==='image');assert(images.length>=1&&images.length<=2);
      for(const index of [0,Math.floor(Number(nodes['.time-select'].max)/2),Number(nodes['.time-select'].max)]){
        nodes['.time-select'].value=String(index);nodes['.time-select'].listeners.input();
        assert(nodes['.time-value'].textContent.includes('마디'));assert(nodes['.readout'].textContent.length);times++;
      }
      windows++;
    }
  }
}
assert(Object.keys(data.images).length===27);
console.log(JSON.stringify({widths:[584,216],window_renders:windows,time_selections:times,source_measures:27,status:'pass'}));
