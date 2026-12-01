// Rendering input contains musical events only. No PNGs or source-pixel geometry.
function renderChart(canvas, d, scale=2, options={}) {
  const width=96, height=d.measures.reduce((h,m)=>h+m[2]*m[3],0);
  canvas.width=width*scale; canvas.height=Math.round(height*scale);
  const displayScale=options.displayScale??2;
  canvas.style.width=width*displayScale+'px'; canvas.style.height=height*displayScale+'px';
  const c=canvas.getContext('2d'); c.scale(scale,scale);
  const y=q=>{
    let yy=height;
    for(const m of d.measures){
      if(q<=m[1]+m[2]) return yy-(q-m[1])*m[3];
      yy-=m[2]*m[3];
    }
    const m=d.measures[d.measures.length-1];
    return -(q-d.end)*m[3];
  };
  const rect=(x,yy,w,h,color)=>{c.fillStyle=color;c.fillRect(x,yy,w,h)};
  rect(0,0,width,height,'#101216');rect(20,0,55,height,'#000');
  ['#18394a','#121a33','#0e1529','#0e1529','#0e1529','#121a33','#18394a'].forEach((v,i)=>rect(20+i,0,1,height,v));
  ['#4b1336','#330e23','#250a19','#250a19','#250a19','#330e23','#4b1336'].forEach((v,i)=>rect(68+i,0,1,height,v));
  for(const x of [27,37,47,57,67]) rect(x,0,1,height,'#222');
  c.font='6px monospace';c.textAlign='right';
  for(const m of d.measures){
    const origin=m[4]??m[1];
    for(let b=Math.ceil(m[1]-origin-1e-8);origin+b<m[1]+m[2]-1e-8;b++){
      const yy=y(origin+b);rect(20,yy,55,1,b===0?'#555':'#222');
    }
    if(m[1]===origin){c.fillStyle='#b2b2b2';c.fillText(String(m[0]),19,y(m[1]));}
  }
  c.textAlign='left';
  d.tempo.filter(t=>t[0]>=d.start&&t[0]<d.end).forEach(([q,bpm])=>{
    c.fillStyle='#e28fab';c.fillText(String(bpm),76,y(q));
  });
  const bx=l=>l<4?29+10*l:l===4?28:48;
  function hold(l,a,b){
    const x=bx(l),w=l<4?7:19,top=y(b),bottom=y(a);
    const g=c.createLinearGradient(x,0,x+w,0);
    if(l<4){g.addColorStop(0,'#6898b3');g.addColorStop(.2,'#f6f8f5');g.addColorStop(.5,'#afc8d4');g.addColorStop(.8,'#f6f8f5');g.addColorStop(1,'#6898b3')}
    else{g.addColorStop(0,'rgba(255,104,0,.6)');g.addColorStop(.5,'rgba(246,116,28,.6)');g.addColorStop(1,'rgba(215,88,0,.6)')}
    c.fillStyle=g;c.fillRect(x,top,w,bottom-top);
    if(l>=4){rect(x,top,1,bottom-top,'#ff6800');rect(x+w-1,top,1,bottom-top,'#ff8400')}
  }
  d.holds.forEach(o=>hold(...o));
  // A laser is a horizontal-width ribbon, not a round stroke: steep slopes
  // must not become wider than the original raster at the same chart row.
  const kx=p=>24.5+46*p;
  function ribbon(knob,points){
    if(points.length<2)return;
    c.beginPath();points.forEach((p,i)=>{const xx=kx(p[1])-4.5,yy=y(p[0]);i?c.lineTo(xx,yy):c.moveTo(xx,yy)});
    [...points].reverse().forEach(p=>c.lineTo(kx(p[1])+4.5,y(p[0])));c.closePath();
    c.fillStyle=knob?'rgba(255,70,193,.43)':'rgba(0,169,255,.43)';c.fill();
    for(const offset of [-4,4]){
      c.beginPath();points.forEach((p,i)=>{const xx=kx(p[1])+offset,yy=y(p[0]);i?c.lineTo(xx,yy):c.moveTo(xx,yy)});
      c.strokeStyle=knob?'rgba(255,95,208,.65)':'rgba(26,189,255,.65)';c.lineWidth=.65;c.stroke();
    }
  }
  for(const knob of [0,1]){
    d.paths.filter(o=>o[0]===knob).forEach(o=>ribbon(...o));
    d.slams.filter(o=>o[0]===knob).forEach(([k,q,a,b])=>{
      const left=kx(Math.min(a,b))-4.5,right=kx(Math.max(a,b))+4.5,yy=y(q);
      rect(left,yy-6,right-left,6,k?'rgba(255,70,193,.43)':'rgba(0,169,255,.43)');
      c.strokeStyle=k?'rgba(255,95,208,.65)':'rgba(26,189,255,.65)';c.lineWidth=.65;c.strokeRect(left+.35,yy-5.65,right-left-.7,5.3);
    });
  }
  // A horizontal bar alone hides which end is entered. Add a short incoming
  // tail and a bright vertical cap at from_position, after both laser layers
  // so an overlapping laser cannot cover the entry. This is a display marker;
  // the slam's time, horizontal geometry and direction remain unchanged.
  d.slams.forEach(([k,q,from,to])=>{
    if(!Number.isFinite(from)||!Number.isFinite(to)||from===to)return;
    const x=kx(from),yy=y(q);
    rect(x-4.5,yy,9,5,k?'rgba(255,70,193,.5)':'rgba(0,169,255,.5)');
    rect(x-1,yy-6,2,11,k?'#ffb0e5':'#80e8ff');
    if(options.slamArrows===true){
      // Small arrowhead inside the horizontal ribbon. Its direction comes
      // from the saved endpoints, independent of the left/right knob color.
      const dx=kx(to)-x,dir=Math.sign(dx),length=Math.min(3.4,Math.abs(dx)*.55);
      if(length>=.8){
        const mid=(x+kx(to))/2,cy=yy-3,halfHeight=Math.min(1.9,length*.65);
        c.beginPath();c.moveTo(mid+dir*length/2,cy);
        c.lineTo(mid-dir*length/2,cy-halfHeight);
        c.lineTo(mid-dir*length/2,cy+halfHeight);c.closePath();
        c.fillStyle=k?'#ffdaef':'#d8f9ff';c.fill();
      }
    }
  });
  // Layer order matches saved normal preview: FX chips below BT chips.
  [...d.chips].sort((a,b)=>b[0]-a[0]).forEach(([l,q])=>{
    const x=l<4?28+10*l:bx(l),yy=y(q),w=l<4?9:19;
    rect(x,yy-3,w,3,l<4?'#b9cbdb':'#ff8400');
    if(l<4)rect(x+1,yy-2,w-2,1,'#fff');
    else rect(x,yy-3,w,1,'#ff6800');
  });
  // Hold heads are part of the body sprite, not additional chip events.
  return {width,height,chips:d.chips.length,holds:d.holds.length,paths:d.paths.length,slams:d.slams.length};
}
// Reflow only the display columns. Musical timings and saved spacing stay intact.
const ChartViewport=(()=>{
  function clipPath(points,lo,hi){
    const result=[];
    const add=p=>{const last=result.at(-1);if(!last||last[0]!==p[0]||last[1]!==p[1])result.push(p.slice());};
    for(let i=0;i<points.length-1;i++){
      const a=points[i],b=points[i+1];
      if(b[0]<lo||a[0]>hi)continue;
      if(a[0]>=lo&&a[0]<=hi)add(a);
      if(b[0]>a[0]){
        for(const q of [lo,hi])if(a[0]<q&&q<b[0])add([q,a[1]+(b[1]-a[1])*(q-a[0])/(b[0]-a[0])]);
      }
      if(b[0]>=lo&&b[0]<=hi)add(b);
    }
    return result;
  }
  function regroup(columns,maxHeight){
    const measures=columns.flatMap(c=>c.measures),groups=[];
    let group=[],height=0;
    for(const m of measures){
      let q=m[1],remaining=m[2];
      while(remaining>1e-8){
        const capacity=Math.max(0,(maxHeight-height)/m[3]);
        let duration=remaining<=capacity+1e-8?remaining:Math.floor(capacity*4+1e-8)/4;
        if(duration<=1e-8){
          if(group.length){groups.push(group);group=[];height=0;continue;}
          duration=Math.min(remaining,maxHeight/m[3]);
        }
        group.push([m[0],q,duration,m[3],m[1]]);height+=duration*m[3];
        q+=duration;remaining-=duration;
        if(remaining>1e-8){groups.push(group);group=[];height=0;}
      }
    }
    if(group.length)groups.push(group);
    const unique=values=>[...new Map(values.map(v=>[JSON.stringify(v),v])).values()];
    return groups.map(rows=>{
      const lo=rows[0][1],last=rows.at(-1),hi=last[1]+last[2];
      const sources=columns.filter(c=>c.start<hi&&c.end>lo);
      const tempo=unique(sources.flatMap(c=>c.tempo)).sort((a,b)=>a[0]-b[0]);
      return {...columns[0],start:lo,end:hi,measures:rows,
        tempo:[...tempo.filter(t=>t[0]<=lo).slice(-1),...tempo.filter(t=>t[0]>lo&&t[0]<hi)],
        chips:unique(sources.flatMap(c=>c.chips)).filter(o=>o[1]>=lo&&o[1]<hi),
        slams:unique(sources.flatMap(c=>c.slams)).filter(o=>o[1]>=lo&&o[1]<hi),
        holds:unique(sources.flatMap(c=>c.holds)).filter(o=>o[1]<hi&&o[2]>lo)
          .map(([lane,a,b])=>[lane,Math.max(lo,a),Math.min(hi,b)]),
        paths:sources.flatMap(c=>c.paths.map(([knob,points])=>[knob,clipPath(points,Math.max(lo,c.start),Math.min(hi,c.end))]))
          .filter(o=>o[1].length>1&&o[1].at(-1)[0]>o[1][0][0])};
    });
  }
  return {regroup,clipPath};
})();
// The comparison page bootstraps here; other UIs can reuse renderChart alone.
if (document.getElementById('data')) {
const cases=JSON.parse(document.getElementById('data').textContent);
const rendered=cases.map((d,i)=>renderChart(document.getElementById('chart-'+i),d));
document.getElementById('status').textContent=cases.length+'개 구간 · 원본 이미지 요청 없이 Canvas 렌더링 완료';
document.getElementById('mode').onclick=()=>{
  const on=document.body.classList.toggle('overlay');
  document.querySelectorAll('.columns').forEach(el=>{
    el.style.position='relative';const right=el.children[1];
    right.style.position=on?'absolute':'';right.style.left=on?'calc(50% - 96px)':'';right.style.opacity=on?'.5':'';
    el.children[0].style.visibility='visible';
  });
  document.getElementById('mode').textContent=on?'나란히 비교':'겹쳐 비교';
};
function comparisonImage(){
  const margin=34,cellW=460,labelH=82,rowGap=50;
  const rowHeights=[0,1].map(row=>Math.max(...rendered.slice(row*3,row*3+3).map(r=>r.height*2))+labelH+48);
  const canvas=document.createElement('canvas');canvas.width=margin*2+cellW*3;canvas.height=150+rowHeights.reduce((a,b)=>a+b,0)+rowGap;
  const c=canvas.getContext('2d');c.fillStyle='#101216';c.fillRect(0,0,canvas.width,canvas.height);
  c.fillStyle='#edf3fa';c.font='bold 28px "Malgun Gothic",sans-serif';c.fillText('SDVX INDEX 원본 / JSON 재현 비교',margin,48);
  c.fillStyle='#aeb7c6';c.font='16px "Malgun Gothic",sans-serif';c.fillText('각 쌍의 왼쪽: 보관된 일반 레이어 · 오른쪽: 이벤트 JSON → Canvas (PNG 사용 없음)',margin,85);
  cases.forEach((d,i)=>{
    const col=i%3,row=Math.floor(i/3),xx=margin+col*cellW,yy=130+(row?rowHeights[0]+rowGap:0);
    c.fillStyle='#edf3fa';c.font='bold 17px "Malgun Gothic",sans-serif';c.fillText(d.song+' '+d.difficulty,xx,yy);
    c.fillStyle='#aeb7c6';c.font='14px "Malgun Gothic",sans-serif';c.fillText(d.measures[0][0]+'–'+d.measures.at(-1)[0]+'마디',xx,yy+25);
    c.fillText('원본',xx+78,yy+53);c.fillText('JSON 재현',xx+275,yy+53);
    c.imageSmoothingEnabled=false;c.drawImage(document.querySelector('#case-'+(i+1)+' img'),xx,yy+70,192,rendered[i].height*2);
    c.drawImage(document.getElementById('chart-'+i),xx+211,yy+70);
  });return canvas;
}
document.getElementById('export').onclick=()=>{
  let image=document.getElementById('export-preview');
  if(!image){image=document.createElement('img');image.id='export-preview';image.alt='원본과 JSON 재현 전체 비교 이미지';image.style.cssText='display:block;max-width:100%;margin:20px auto';document.querySelector('header').append(image)}
  image.src=comparisonImage().toDataURL('image/png');
  document.getElementById('export').textContent='비교 PNG 생성 완료';
};
}
