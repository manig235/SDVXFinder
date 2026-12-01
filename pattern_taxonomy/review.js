const R = JSON.parse(document.getElementById('data').textContent);
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (n, d=2) => Number(n).toLocaleString('en-US', {maximumFractionDigits:d});
const pos = p => `${p.measure}:${fmt(p.beat_offset,4)}`;
const laneName = l => l.startsWith('BT-') ? l.slice(3) : l;
const labels = ['A','B','C','D','L','R'];
const shortLane = l => l.startsWith('BT-') ? l.slice(-1) : l === 'FX-L' ? 'L' : 'R';
let selected = 'overlap_trill';

function diagram(r, zoom=false) {
  const w=370, h=zoom?220:420, left=57, top=40, bottom=h-42, laneW=43;
  const a=r.start.quarter_beat, b=r.last_event.quarter_beat;
  const ctx=r.display_context;
  let lo=ctx.start.quarter_beat, hi=ctx.end.quarter_beat;
  if(zoom){ const pad=Math.max((b-a)*.35,.006); lo=Math.max(0,a-pad); hi=b+pad; }
  const span=Math.max(hi-lo,.0001), x=l=>left+labels.indexOf(l)*laneW+laneW/2;
  const y=q=>bottom-(q-lo)/span*(bottom-top);
  const out=[`<svg class="${zoom?'detail-diagram':'diagram'}" role="img" aria-label="${esc(r.song+' '+(zoom?'경계 확대':'롱노트와 입력 문맥'))}" viewBox="0 0 ${w} ${h}">`];
  labels.forEach(l=>out.push(`<line x1="${x(l)}" y1="${top-8}" x2="${x(l)}" y2="${bottom+8}" stroke="var(--line)"/><text x="${x(l)}" y="22" text-anchor="middle" fill="var(--muted)" font-size="12">${l==='L'?'FX-L':l==='R'?'FX-R':l}</text>`));
  const tickCount=zoom?3:5;
  for(let i=0;i<tickCount;i++){
    const q=lo+span*i/(tickCount-1);
    out.push(`<line x1="${left}" y1="${y(q)}" x2="${left+6*laneW}" y2="${y(q)}" stroke="var(--line)"/><text x="${left-6}" y="${y(q)+4}" text-anchor="end" fill="var(--muted)" font-size="12">${fmt(q-lo,4)}</text>`);
  }
  if(r.category==='boundary_offset'){
    const yy=y(b), hh=y(a)-y(b);
    out.push(`<rect class="boundary-band" x="${left}" y="${yy}" width="${6*laneW}" height="${Math.max(.6,hh)}" fill="var(--fx)" opacity=".13"/>`);
  }
  (r.holds||[]).forEach(o=>{
    const sa=Math.max(lo,o.start_q), sb=Math.min(hi,o.end_q), l=shortLane(o.lane);
    if(o.end_q<lo||o.start_q>hi)return;
    if(sa<sb)out.push(`<rect class="hold-body${o.is_boundary_target?' target-hold':''}" data-hold-id="${esc(o.id)}" x="${x(l)-10}" y="${y(sb)}" width="20" height="${y(sa)-y(sb)}" rx="2" fill="var(--hold)" opacity="${o.is_boundary_target?.72:.42}"/>`);
    if(o.start_q>=lo&&o.start_q<=hi)out.push(`<rect class="hold-start" x="${x(l)-15}" y="${y(o.start_q)-5}" width="30" height="10" fill="var(--hold)"><title>${esc(laneName(o.lane)+' 롱 시작 '+pos(o.start))}</title></rect>`);
    else out.push(`<path class="hold-continuation" d="M ${x(l)-6} ${bottom-7} L ${x(l)} ${bottom} L ${x(l)+6} ${bottom-7}" fill="none" stroke="var(--hold)" stroke-width="2"/>`);
    if(o.end_q>=lo&&o.end_q<=hi)out.push(`<rect class="hold-end" x="${x(l)-15}" y="${y(o.end_q)-2}" width="30" height="4" fill="var(--hold)"><title>${esc(laneName(o.lane)+' 롱 끝 '+pos(o.end))}</title></rect>`);
    else out.push(`<path class="hold-continuation" d="M ${x(l)-6} ${top+7} L ${x(l)} ${top} L ${x(l)+6} ${top+7}" fill="none" stroke="var(--hold)" stroke-width="2"/>`);
    if(sa<sb&&o.is_boundary_target&&!zoom&&y(sa)-y(sb)>48)out.push(`<text x="${x(l)+4}" y="${(y(sa)+y(sb))/2}" transform="rotate(-90 ${x(l)+4} ${(y(sa)+y(sb))/2})" text-anchor="middle" fill="var(--text)" font-size="12">${esc(l)} 롱노트</text>`);
  });
  (zoom?r.display_context.points:ctx.points).filter(p=>lo<=p.q&&p.q<=hi).forEach(p=>{
    p.chips.split('+').filter(Boolean).forEach(l=>out.push(`<rect class="chip" x="${x(l)-15}" y="${y(p.q)-3}" width="30" height="6" rx="1" fill="${l==='L'||l==='R'?'var(--fx)':'var(--bt)'}"><title>${esc(l+' 새 입력 / '+fmt(p.q,8)+' 박')}</title></rect>`));
  });
  if(r.category==='boundary_offset'){
    const e=r.evidence;
    [[e.boundary_quarter_beat,'①'],[e.other_quarter_beat,'②']].forEach(([q,label])=>{
      out.push(`<line x1="${left}" x2="${left+6*laneW}" y1="${y(q)}" y2="${y(q)}" stroke="var(--fx)" stroke-dasharray="3 4"/>`);
      if(zoom)out.push(`<text x="${left+6*laneW+7}" y="${y(q)+4}" fill="var(--fx)" font-size="13">${label}</text>`);
    });
  }
  out.push(`<text x="${left}" y="${h-12}" fill="var(--muted)" font-size="12">${zoom?'확대':'문맥'} 시작 후 4분음표 박 · 시간 ↑</text></svg>`);
  return out.join('');
}

function speedText(r){
  const v=r.sixteenth_equivalent_bpm;
  if(!v)return '새 입력 간격: 해당 구간만으로 계산 불가';
  const range=Math.abs(v.max-v.min)>.05?`${fmt(v.min,1)}–${fmt(v.max,1)}`:fmt(v.min,1);
  const original=(r.tempo_context||[]).map(t=>fmt(t.bpm,2)).filter((v,i,a)=>a.indexOf(v)===i).join(' / ');
  return `<b>BPM ${range}</b>의 16분 간격 환산<br><small>${esc(r.focus_speed_basis)} 기준 · 원래 BPM ${original}${r.rhythm_label?' · '+esc(r.rhythm_label):''}<br>전체 새 입력 간격 ${fmt(r.gap_ms_min)}–${fmt(r.gap_ms_max)} ms</small>`;
}

function fxText(r){
  const f=r.fx_integration;
  if(!f)return '';
  const units=f.repeat_units.length&&['staircase','overlap_staircase','hand_moving_trill'].includes(r.category)?`<div>${f.repeat_period_onsets||f.bt_repeat_period_onsets} ${esc(f.repeat_unit_basis||'BT타점')} 반복단위의 FX 입력: ${f.repeat_units.map(u=>u.fx_inputs+(u.right_clipped?'*':'')).join(' / ')} <small>(*범위 끝에서 잘림)</small></div>`:'';
  return `<div class="fx-detail"><b>${esc(f.classification)}</b> · BT ${f.bt_onset_count}타점 / FX ${f.input_count}입력 (${f.onset_count}타점)<br><small>BT와 동시 ${f.with_bt_onsets}타점 · 사이 FX ${f.between_bt_onsets}타점 · FX 롱 ${f.held_spans.length?'있음':'없음'}</small>${units}</div>`;
}

function boundaryText(r){
  const d=r.boundary_display,e=r.evidence;
  return `<div class="boundary-summary"><div>① <b>${esc(d.boundary_description)}</b> · ${pos(d.boundary)}</div><div>② <b>${esc(d.other_description)}</b> · ${pos(d.other)}</div><div class="timing">②가 ①보다 <b>${fmt(Math.abs(e.signed_offset_ms),3)} ms ${e.signed_offset_ms>=0?'뒤':'앞'}</b></div><small>주변 입력 간격 대비 ${fmt(e.relative_offset*100,1)}% · 원본 불확실성 ${e.separation_exceeds_reported_uncertainty?'범위를 넘는 관측 차이':'확인 필요'}</small></div>`;
}

function card(r){
  const boundary=r.category==='boundary_offset';
  const ratio=r.speed_ratio_range?`<div class="ratio">첫 예시 대비 진행 속도 ${fmt(r.speed_ratio_range[0]*100,1)}–${fmt(r.speed_ratio_range[1]*100,1)}% · 세부 분류 기준</div>`:'';
  const hand=r.hand_context?`<div class="hand-detail">기본 배치: <b>${esc(r.hand_context.mode)}</b>${r.hand_context.vertical_pair?' · 상하 방향':''}<br><small>실제 운지는 미확정${r.knob_context.length?' · 노브 병행 있음':''}</small></div>`:'';
  const holdList=(r.holds||[]).filter(o=>!boundary||o.is_boundary_target).map(o=>{
    const clipped=o.start_q>=r.display_context.end.quarter_beat?' · 시작점만 표시, 위로 계속':o.end_q<=r.display_context.start.quarter_beat?' · 끝점만 표시':'';
    return `<div class="long-note-entry${o.is_boundary_target?' target-entry':''}"><span class="long-swatch"></span><b>${esc(laneName(o.lane))} 롱노트</b> · 시작 ${pos(o.start)} → 끝 ${pos(o.end)}${clipped}</div>`;
  }).join('');
  const feedback=(r.user_feedback||[]).map(f=>`<div class="user-feedback"><b>사용자 피드백</b><br>${esc(f.message)}</div>`).join('');
  const role=r.example_role?`<div class="example-role">${esc(r.example_role)}</div>`:'';
  return `<article class="card" data-example-id="${r.id}"><div class="cardhead">${role}<div class="song">${esc(r.song)} <span class="muted">${esc(r.difficulty)}</span></div><div class="range">${pos(r.start)}–${pos(r.last_event)} · 출처 레벨 ${fmt(r.source_level,2)}</div><div><span class="pill primary">${esc(r.primary)}</span><span class="pill">${esc(r.subtype)}</span>${(r.related_structure_tags||[]).map(t=>'<span class="pill">'+esc(t)+'</span>').join('')}</div>${hand}<div class="speed">${boundary?boundaryText(r):speedText(r)}${ratio}</div>${boundary?'':fxText(r)}${feedback}</div>${boundary?'<div class="context-label">롱노트 몸통과 주변 입력 · '+pos(r.display_context.start)+'–'+pos(r.display_context.end)+'</div>':''}${diagram(r)}${boundary?'<div class="zoom-label">①·② 경계 확대 · 위 문맥과 세로축 범위가 다릅니다</div>'+diagram(r,true):''}<div class="long-note-list">${holdList}</div><div class="sequence">${esc(r.sequence||'롱노트 경계와 입력 시점 비교')}</div><div class="foot">노브 문맥: ${esc(r.knob_context.map(l=>l==='left'?'왼쪽':l==='right'?'오른쪽':l).join(', ')||'없음')}<br><a href="${esc(r.source_url)}" target="_blank" rel="noopener">SDVX INDEX 원본 ↗</a> · <a href="../${esc(r.chart_path)}">원본 전사 JSON</a><details><summary>시점·유지 상태 근거</summary><div class="events"><table><thead><tr><th>박</th><th>새 입력</th><th>롱 시작</th><th>롱 끝</th><th>유지 전 → 후</th></tr></thead><tbody>${r.points.map(p=>`<tr><td>${fmt(p.q,8)}</td><td>${esc(p.new||'·')}</td><td>${esc(p.starts||'·')}</td><td>${esc(p.ends||'·')}</td><td>${esc(p.held_before||'·')} → ${esc(p.held_after||'·')}</td></tr>`).join('')}</tbody></table></div><pre class="evidence">${esc(JSON.stringify(r.evidence,null,2))}</pre></details></div></article>`;
}

function drawCards(){
  const cat=R.categories.find(c=>c.id===selected), subtype=$('subtype').value, fx=$('fx-filter').value;
  const rows=cat.examples.filter(r=>(!subtype||r.subtype===subtype)&&(!fx||r.fx_integration.classification===fx));
  $('cards').innerHTML=rows.map(card).join('')||'<p>이 조건의 대표 예시는 아직 선정하지 않았습니다.</p>';
  $('shown').textContent=`대표 ${rows.length}개 표시 / 선정 ${cat.examples.length}개`;
}

function select(id){
  const cat=R.categories.find(c=>c.id===id);selected=id;
  $('title').textContent=cat.label;$('definition').textContent=cat.definition;
  $('stat').textContent=`${fmt(cat.charts,0)}채보 · ${fmt(cat.catalog_windows,0)}개 저장 구간${id==='boundary_offset'?' · 채보별 최대 4개 관측 표본':''}`;
  $('subtype').innerHTML='<option value="">세부분류 전체</option>'+[...new Set(cat.examples.map(r=>r.subtype))].map(s=>`<option value="${esc(s)}">${esc(s)}</option>`).join('');
  $('fx-filter').innerHTML='<option value="">FX 조건 전체</option>'+[...new Set(cat.examples.map(r=>r.fx_integration.classification))].map(s=>`<option value="${esc(s)}">${esc(s)}</option>`).join('');
  $('pattern-panel').setAttribute('aria-labelledby','tab-'+id);
  document.querySelectorAll('[data-cat]').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.cat===id)));
  drawCards();
}

$('meta').replaceChildren(...[`${fmt(R.charts_scanned,0)}채보 확인`,`${fmt(R.patterns_stored,0)}개 구간 태그`,`${R.created_at_kst.slice(0,10)} · v${R.taxonomy.version}`].map(text=>{const span=document.createElement('span');span.textContent=text;return span;}));
$('tabs').innerHTML=R.categories.map(c=>`<button type="button" id="tab-${c.id}" role="tab" aria-controls="pattern-panel" aria-selected="false" data-cat="${c.id}">${esc(c.label)}</button>`).join('');
$('tabs').addEventListener('click',e=>{const b=e.target.closest('[data-cat]');if(b)select(b.dataset.cat)});
$('subtype').addEventListener('change',drawCards);$('fx-filter').addEventListener('change',drawCards);
$('limitations').innerHTML=R.limitations.map(l=>`<li>${esc(l)}</li>`).join('');
select(R.categories.some(c=>c.id===location.hash.slice(1))?location.hash.slice(1):'overlap_trill');
