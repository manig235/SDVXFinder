
  (()=>{
    const root=document.getElementById('bloomin-ranges-review');
    const data=JSON.parse(root.querySelector('.review-data').textContent);
    const rangeSelect=root.querySelector('.range-select'),windowSelect=root.querySelector('.window-select'),timeSelect=root.querySelector('.time-select');
    const chart=root.querySelector('.chart'),source=root.querySelector('.source');
    const NS='http://www.w3.org/2000/svg';
    let rangeIndex=0,windowStart=data.ranges[0].start_measure,beat=0;
    const abs=p=>p.measure*4+p.beat_offset;
    const stamp=b=>`${Math.floor(b/4)}마디 ${Number((1+b%4).toFixed(3))}박`;
    const direction=d=>d==='right'?'→':d==='left'?'←':d;
    function el(svg,tag,attrs,text){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;svg.appendChild(n);return n;}
    function options(){
      const r=data.ranges[rangeIndex];windowSelect.replaceChildren();
      for(let m=r.start_measure;m<=r.end_measure;m+=2){const o=document.createElement('option');o.value=m;o.textContent=m===r.end_measure?`${m}마디`:`${m}–${Math.min(m+1,r.end_measure)}마디`;windowSelect.appendChild(o);}
      if(![...windowSelect.options].some(o=>Number(o.value)===windowStart))windowStart=r.start_measure;
      rangeSelect.value=String(rangeIndex);windowSelect.value=String(windowStart);
      timeSelect.max=String(Math.min(2,r.end_measure-windowStart+1)*4-.25);beat=Math.min(beat,Number(timeSelect.max));timeSelect.value=String(beat);
    }
    function draw(){
      const width=chart.getBoundingClientRect().width;if(width<1)return;
      const r=data.ranges[rangeIndex],a=windowStart*4,duration=Math.min(2,r.end_measure-windowStart+1)*4,z=a+duration,t=a+beat;
      const height=408,top=26,bottom=398,scale=(bottom-top)/duration;
      const y=b=>bottom-(b-a)*scale;
      const margin=width<240?29:45,axis=width<240?35:46;
      const usable=Math.max(48,width-axis-2*margin),laneLeft=axis+margin,laneRight=laneLeft+usable;
      const x=p=>laneLeft+p*usable;
      chart.setAttribute('viewBox',`0 0 ${width} ${height}`);chart.replaceChildren();source.replaceChildren();source.setAttribute('viewBox','0 0 126 408');
      el(chart,'title',{},`${windowStart}–${Math.ceil(z/4)-1}마디 데이터 복원`);
      const defs=el(chart,'defs',{}),clip=el(defs,'clipPath',{id:'bloomin-ranges-clip'});el(clip,'rect',{x:axis,y:top-3,width:width-axis,height:bottom-top+6});
      for(let i=0;i<=4;i++)el(chart,'line',{x1:x(i/4),x2:x(i/4),y1:top,y2:bottom,stroke:'var(--border)'});
      'ABCD'.split('').forEach((label,i)=>el(chart,'text',{x:x((i+.5)/4),y:16,'text-anchor':'middle'},label));
      for(let b=a;b<=z;b+=.25){if(b%1===0){el(chart,'line',{x1:axis,x2:width-2,y1:y(b),y2:y(b),stroke:'var(--border)','stroke-width':b%4===0?1.5:.6});if(b<z)el(chart,'text',{x:0,y:y(b)-4},`${Math.floor(b/4)}:${1+b%4}`);}}
      for(let i=0;i<duration/4;i++)el(source,'image',{href:data.images[String(windowStart+i)],x:0,y:y((windowStart+i+1)*4),width:126,height:scale*4,preserveAspectRatio:'none'});
      const group=el(chart,'g',{'clip-path':'url(#bloomin-ranges-clip)'});
      const center=l=>l==='FX-L'?.25:l==='FX-R'?.75:('ABCD'.indexOf(l.replace('BT-',''))+.5)/4;
      for(const h of r.holds){const b=abs(h.start),e=abs(h.end);if(e<a||b>z)continue;const fx=h.lane.startsWith('FX'),c=center(h.lane),w=usable*(fx?.48:.21);el(group,'rect',{x:x(c)-w/2,y:y(Math.min(z,e)),width:w,height:Math.max(2,(Math.min(z,e)-Math.max(a,b))*scale),fill:fx?'var(--viz-series-3)':'var(--foreground)',opacity:.32});}
      for(const p of r.knob_paths){if(!p.points.length)continue;let points=p.points; if(abs(points[points.length-1])<a||abs(points[0])>z)continue;el(group,'path',{d:points.map((p,i)=>`${i?'L':'M'}${x(p.position)} ${y(abs(p))}`).join(' '),stroke:p.knob==='left'?'var(--viz-series-1)':'var(--viz-series-2)','stroke-width':3.5,'stroke-dasharray':p.knob==='right'?'7 3':'none',fill:'none'});}
      for(const s of r.slams){const b=abs(s);if(b<a||b>=z)continue;const c=s.knob==='left'?'var(--viz-series-1)':'var(--viz-series-2)';el(group,'line',{x1:x(s.from_position),x2:x(s.to_position),y1:y(b),y2:y(b),stroke:c,'stroke-width':5});el(group,'text',{x:x(s.to_position),y:y(b)+13,'text-anchor':'middle'},direction(s.direction));}
      for(const c of r.chips){const b=abs(c);if(b<a||b>=z)continue;const fx=c.lane.startsWith('FX'),p=center(c.lane),w=usable*(fx?.48:.21);el(group,'rect',{x:x(p)-w/2,y:y(b)-2,width:w,height:3,fill:fx?'var(--viz-series-3)':'var(--foreground)'});}
      el(chart,'line',{x1:axis,x2:width-2,y1:y(t),y2:y(t),stroke:'var(--foreground)','stroke-width':1});el(source,'rect',{x:0,y:y(t)-3,width:126,height:6,fill:'none',stroke:'var(--foreground)'});
      const near=r.chips.filter(c=>Math.abs(abs(c)-t)<.02).map(c=>c.lane);
      const holds=r.holds.filter(h=>abs(h.start)<=t&&t<abs(h.end)).map(h=>`${h.lane} 롱`);
      const slams=r.slams.filter(s=>Math.abs(abs(s)-t)<.02).map(s=>`${s.knob==='left'?'L':'R'} 직각${direction(s.direction)}`);
      const moves=r.knob_paths.filter(p=>p.points.length>1&&abs(p.points[0])<=t&&t<abs(p.points[p.points.length-1])).map(p=>`${p.knob==='left'?'L':'R'} ${p.direction?direction(p.direction):'연결'}`);
      root.querySelector('.time-value').textContent=stamp(t);
      root.querySelector('.readout').textContent=[...near,...holds,...slams,...new Set(moves)].join(' · ')||'이 시점의 입력 없음';
      const relevant=(r.issues||[]).filter(i=>!i.measure||i.measure>=windowStart&&i.measure<z/4);
      root.querySelector('.issues').textContent=relevant.length?'확인할 부분 · '+relevant.map(i=>typeof i==='string'?i:(i.message||i.description||i.kind)).join(' / '):'';
    }
    function save(){window.openai?.setWidgetState?.({modelContent:{song:'Bl∞min\'',sample:'35–40 / 55–60 / 91–100 / 116–120',visible_measures:[windowStart,Math.min(windowStart+1,data.ranges[rangeIndex].end_measure)],selected_time:stamp(windowStart*4+beat)},privateContent:{rangeIndex,windowStart,beat}})?.catch(()=>{});}
    function restore(state){const p=state?.privateContent;if(p&&Number.isInteger(p.rangeIndex)&&p.rangeIndex>=0&&p.rangeIndex<data.ranges.length){rangeIndex=p.rangeIndex;windowStart=Number(p.windowStart)||data.ranges[rangeIndex].start_measure;beat=Number(p.beat)||0;}options();draw();}
    rangeSelect.addEventListener('change',()=>{rangeIndex=Number(rangeSelect.value);windowStart=data.ranges[rangeIndex].start_measure;beat=0;options();draw();save();});
    windowSelect.addEventListener('change',()=>{windowStart=Number(windowSelect.value);beat=0;options();draw();save();});
    timeSelect.addEventListener('input',()=>{beat=Number(timeSelect.value);draw();});timeSelect.addEventListener('change',save);
    window.addEventListener('openai:set_globals',e=>{if(e.detail?.globals?.widgetState)restore(e.detail.globals.widgetState);});new ResizeObserver(draw).observe(chart);restore(window.openai?.widgetState);
  })();
