'use strict';
// Only phrase navigation and exact-search comparison are active in this view.
const Explorer = (() => {
  let comparisonRequest=0, rangeRequest=0;
  const at=p=>`${p.measure}:${Number(p.beat_offset.toFixed(8))}`;
  async function openRange(r) {
    const request=++rangeRequest;
    const item=catalog.find(c=>c.key===r.chart_key);
    if(!item){status('현재 라이브러리에 이 채보가 없습니다.',true);return;}
    await openChart(item,{start:r.start,end:r.end});
    if(request!==rangeRequest || !chart || chart.key!==r.chart_key || selection.start!==r.start || selection.end!==r.end)return;
    if(chart && r.sha && chart.source_chart_sha256!==r.sha)status('저장 당시와 원본 SHA가 다릅니다. 범위를 다시 확인해주세요.',true);
    $('selected-title').focus({preventScroll:true});
    $('search-form').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});
  }
  function setJacket(target,key){
    const jacket=$(target),url=songMetadata.charts[key]?.jacket_url;
    const fallback=el('span','♪','jacket-fallback');fallback.setAttribute('aria-hidden','true');
    jacket.replaceChildren(fallback);
    if(!url)return;
    const image=el('img');image.src=url;image.alt='';image.width=64;image.height=64;
    image.decoding='async';image.referrerPolicy='no-referrer';image.onerror=()=>image.remove();
    jacket.append(image);
  }
  function comparisonCharts(target,data) {
    const fragment=document.createDocumentFragment();
    for(const d of data.columns) {
      const lo=Math.max(data.selection[0],d.start),hi=Math.min(data.selection[1],d.end);
      if(hi<=lo)continue;
      const section=el('div',undefined,'chart-preview-column'),canvas=el('canvas');
      canvas.setAttribute('role','img');canvas.setAttribute('aria-label',`${d.song} ${difficultyLabel(d.difficulty)} 선택 구간 채보`);
      // Crop the existing rendering so holds and knob geometry retain their
      // full-chart context, while only the selected interval is displayed.
      const source=el('canvas');paintChart(source,d,lo,hi);
      const scale=source.getContext('2d').getTransform().a;
      const top=Math.max(0,Math.floor(canvasY(d,hi)*scale));
      const bottom=Math.min(source.height,Math.ceil(canvasY(d,lo)*scale));
      canvas.width=source.width;canvas.height=Math.max(1,bottom-top);
      canvas.style.width=source.style.width;
      canvas.style.height=`${canvas.height/scale*(parseFloat(source.style.width)/96)}px`;
      canvas.getContext('2d').drawImage(source,0,top,source.width,canvas.height,0,0,canvas.width,canvas.height);
      canvas.dataset.start=String(lo);canvas.dataset.end=String(hi);
      source.width=source.height=1;
      section.append(canvas);fragment.append(section);
    }
    $(target).replaceChildren(fragment);$(target).scrollTop=$(target).scrollHeight;
  }
  async function compare(data,r) {
    const request=++comparisonRequest,c=r.candidate,q=data.query;
    $('comparison').hidden=false;$('comparison-status').textContent='비교 채보를 불러오는 중…';
    $('compare-query-heading').dataset.difficulty=q.difficulty;
    $('compare-candidate-heading').dataset.difficulty=c.difficulty;
    $('compare-query-title').textContent=q.song;
    $('compare-candidate-title').textContent=c.song;
    $('compare-query-title').title=q.song;
    $('compare-candidate-title').title=c.song;
    setDifficultyBadge($('compare-query-difficulty'),{difficulty:q.difficulty,level:catalog.find(item=>item.key===q.chart_key)?.level});
    setDifficultyBadge($('compare-candidate-difficulty'),{difficulty:c.difficulty,level:catalog.find(item=>item.key===c.chart_key)?.level});
    setJacket('compare-query-jacket',q.chart_key);
    setJacket('compare-candidate-jacket',c.chart_key);
    $('compare-query-chart').replaceChildren();$('compare-candidate-chart').replaceChildren();
    $('comparison').scrollIntoView({behavior:'smooth',block:'start'});
    try {
      const candidate=await api('/api/preview?'+new URLSearchParams({key:c.chart_key,start:at(c.start),end:at(c.end),sha:c.source_chart_sha256||''}));
      if(request!==comparisonRequest)return;
      comparisonCharts('compare-query-chart',data.query_preview);comparisonCharts('compare-candidate-chart',candidate);
      $('comparison-status').textContent='';
    }catch(e){if(request===comparisonRequest)$('comparison-status').textContent=`비교 표시 실패: ${e.message}`;}
  }
  $('comparison-close').onclick=()=>{comparisonRequest++;$('comparison').hidden=true;};
  return {compare,openRange};
})();
