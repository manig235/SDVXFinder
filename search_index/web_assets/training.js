'use strict';
const Training = (() => {
  const storageKey='sdvx-helper.training.v1', uid=()=>crypto.randomUUID();
  const button=(text,action,cls='text-link')=>{const b=el('button',text,cls);b.type='button';b.onclick=action;return b;};
  const positionText=p=>typeof p==='string'?p:`${p.measure}:${Number(p.beat_offset.toFixed(8))}`;
  const range=r=>({chart_key:r.chart_key||r.key,song:r.song,difficulty:r.difficulty||'',start:positionText(r.start),end:positionText(r.end),sha:r.sha||r.source_chart_sha256||null});
  const identity=r=>`${r.chart_key}|${r.start}|${r.end}|${r.sha||''}`;
  const label=r=>`${r.song} ${r.difficulty} · ${r.start} → ${r.end}`;
  const dateText=t=>new Date(t).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'});
  const current=()=>{
    if(mode!=='chart'||!chart||chartLoading)throw new Error('채보와 구절 범위를 먼저 선택해주세요.');
    const a=position($('start').value),b=position($('end').value);
    if(!(0<=a&&a<b&&b<=chart.end))throw new Error('시작·종료 범위를 확인해주세요.');
    return range({...chart,start:beatPosition(a),end:beatPosition(b)});
  };
  const initial={version:1,active:'default',profiles:[{id:'default',name:'기본 사용자',records:[]}]};
  let store=structuredClone(initial), storageFailed=false, editor=null, reference=null, editorClassification=null, request=0;
  let latestSimilar=null;
  const profile=()=>store.profiles.find(p=>p.id===store.active);
  const message=(text,error=false)=>{ $('training-status').textContent=text;$('training-status').classList.toggle('error',error); };
  function validateRange(r) {
    if(!r||typeof r.chart_key!=='string'||!r.chart_key||r.chart_key.length>200||typeof r.song!=='string'||r.song.length>300||
      !/^\d+:\d+(?:\.\d+)?$/.test(r.start)||!/^\d+:\d+(?:\.\d+)?$/.test(r.end)||
      (r.sha!==null&&r.sha!==undefined&&(typeof r.sha!=='string'||!/^[a-f0-9]{64}$/.test(r.sha))))throw new Error('올바르지 않은 구절 또는 원본 SHA입니다.');
    return range(r);
  }
  function validate(data) {
    if(data?.version!==1||!Array.isArray(data.profiles)||!data.profiles.length||data.profiles.length>30)throw new Error('지원하는 개인 기록 백업이 아닙니다.');
    const names=new Set();
    const profiles=data.profiles.map(p=>{
      if(typeof p.id!=='string'||p.id.length>100||names.has(p.id)||typeof p.name!=='string'||!p.name.trim()||p.name.length>40||!Array.isArray(p.records)||p.records.length>2000)throw new Error('프로필 형식을 확인해주세요.');
      names.add(p.id);const seen=new Set();
      const records=p.records.map(r=>{
        const ref=validateRange(r), key=identity(ref);
        if(seen.has(key)||!Array.isArray(r.feedback)||!Array.isArray(r.plays)||r.feedback.length>500||r.plays.length>500)throw new Error('중복 구절 또는 기록 개수를 확인해주세요.');
        seen.add(key);
        const log=(x,kinds)=>{
          if(!x||typeof x.id!=='string'||x.id.length>100||!kinds.includes(x.kind)||!Number.isFinite(Date.parse(x.at))||typeof x.author!=='string'||x.author.length>100)throw new Error('피드백·플레이 기록 형식이 올바르지 않습니다.');
          return {id:x.id,kind:x.kind,at:x.at,author:x.author,note:String(x.note||'').slice(0,1000)};
        };
        return {...ref,weakness:r.weakness===true,
          feedback:r.feedback.map(x=>({...log(x,['hard','useful','misclassified']),source:'explicit_local_user_feedback',
            proposed_primary:String(x.proposed_primary||'').slice(0,100),proposed_subtype:String(x.proposed_subtype||'').slice(0,100),
            classification_before:x.classification_before?{primary:String(x.classification_before.primary||'').slice(0,100),subtype:String(x.classification_before.subtype||'').slice(0,100),category:String(x.classification_before.category||'').slice(0,100)}:null,
            reference:x.reference?validateRange(x.reference):null})),
          plays:r.plays.map(x=>{
            const v=log(x,['fail','unstable','stable']);
            for(const [k,max] of [['score',10000000],['misses',100000]])if(x[k]!==null&&x[k]!==undefined&&(!Number.isInteger(x[k])||x[k]<0||x[k]>max))throw new Error('점수·실수 수를 확인해주세요.');
            return {...v,score:x.score??null,misses:x.misses??null};
          })};
      });return {id:p.id,name:p.name,records};
    });
    if(!names.has(data.active))throw new Error('활성 프로필이 없습니다.');
    return {version:1,active:data.active,profiles};
  }
  function persist(next) {
    if(!personalProfilesEnabled)return false;
    try {
      if(storageFailed)throw new Error('기존 개인 기록을 읽지 못해 덮어쓰기를 막았습니다. 저장소 설정을 확인해주세요.');
      const clean=validate(next);localStorage.setItem(storageKey,JSON.stringify(clean));store=clean;
      render();message('현재 프로필의 기록을 저장했습니다.');request++;$('recommend-list').replaceChildren();$('recommend-status').textContent='기록이 변경되었습니다. 추천 버튼을 누르면 현재 프로필의 최신 기록으로 다시 찾습니다.';return true;
    }catch(e){const error=`저장 실패: ${e.message}`;message(error,true);if($('feedback-dialog')?.open)$('feedback-message').textContent=error;return false;}
  }
  function mutate(ref,update) {
    const next=structuredClone(store),p=next.profiles.find(x=>x.id===next.active);
    let record=p.records.find(x=>identity(x)===identity(ref));
    if(!record){record={...range(ref),weakness:false,feedback:[],plays:[]};p.records.push(record);}
    update(record);return persist(next);
  }
  const latest=r=>r?.plays.map((x,i)=>({...x,sequence:i})).sort((a,b)=>Date.parse(b.at)-Date.parse(a.at)||b.sequence-a.sequence)[0];
  const disputed=r=>r?.feedback.some(f=>f.kind==='misclassified');
  const outcomes={fail:'처리 실패',unstable:'불안정',stable:'안정적으로 처리'};
  function render() {
    $('training-profile').replaceChildren(...store.profiles.map(p=>new Option(p.name,p.id)));$('training-profile').value=store.active;
    const p=profile(),frag=document.createDocumentFragment();
    $('training-count').textContent=`약점 ${p.records.filter(r=>r.weakness).length} · 피드백 ${p.records.reduce((n,r)=>n+r.feedback.length,0)} · 플레이 ${p.records.reduce((n,r)=>n+r.plays.length,0)}`;
    if(!p.records.length)frag.append(el('p','구절에서 ‘피드백·플레이 기록’을 눌러 약점과 플레이 결과를 남겨보세요.','helper'));
    for(const r of p.records) {
      const row=el('article',undefined,'training-row'),tags=el('div',undefined,'tags'),last=latest(r);
      row.append(el('strong',label(r)));
      if(r.weakness)tags.append(el('span','내 약점','tag changed'));
      if(disputed(r))tags.append(el('span','분류 이의 · 추천 제외','tag changed'));
      if(last)tags.append(el('span',`${outcomes[last.kind]} · ${dateText(last.at)}`,'tag'));
      row.append(tags,el('p',`피드백 ${r.feedback.length}건 · 플레이 ${r.plays.length}회`,'helper'));
      const actions=el('div',undefined,'result-actions');
      actions.append(button('피드백·기록 열기',()=>feedback(r)),button('비슷한 구조 찾기',()=>search(r)),button('구절 열기',()=>Explorer.openRange(r)));
      row.append(actions);frag.append(row);
    }
    $('training-records').replaceChildren(frag);
  }
  function feedback(value,source=null) {
    if(!personalProfilesEnabled)return;
    try{editor=validateRange(range(value));reference=source?validateRange(range(source)):null;}
    catch(e){message(e.message,true);return;}
    editorClassification=value.classification||(latestSimilar&&identity(range(latestSimilar.query))===identity(editor)?latestSimilar.selected_descriptor:null);
    $('feedback-title').textContent=label(editor);$('feedback-author').textContent=`작성자: ${profile().name} · 원본 SHA ${editor.sha?editor.sha.slice(0,12):'미기록'}`;
    $('feedback-classification').textContent=editorClassification?`현재 자동 분류: ${editorClassification.primary} / ${editorClassification.subtype}`:'이 범위의 자동 분류는 아직 확인하지 않았습니다. 패턴·구조 탐색에서 열면 기준 분류도 함께 기록합니다.';
    $('feedback-form').reset();$('play-form').reset();$('feedback-message').textContent='';
    const refs=[...profile().records,...Explorer.savedItems(),...(reference?[reference]:[])];
    const unique=new Map(refs.filter(r=>identity(range(r))!==identity(editor)).map(r=>[identity(range(r)),range(r)]));
    $('feedback-reference').replaceChildren(new Option('비교할 기준 구절 선택',''),...[...unique.values()].map(r=>new Option(label(r),JSON.stringify(r))));
    if(reference)$('feedback-reference').value=JSON.stringify(reference);
    $('feedback-kind').value=reference?'useful':'hard';
    $('play-at').value=new Date().toLocaleString('sv-SE',{timeZone:'Asia/Seoul'}).slice(0,16).replace(' ','T');
    renderHistory();$('feedback-dialog').showModal();
  }
  function renderHistory() {
    const r=profile().records.find(x=>identity(x)===identity(editor));$('record-weakness').checked=r?.weakness||false;
    const logs=[...(r?.feedback||[]).map(x=>({...x,type:'feedback'})),...(r?.plays||[]).map(x=>({...x,type:'plays'}))].sort((a,b)=>Date.parse(b.at)-Date.parse(a.at));
    const frag=document.createDocumentFragment();
    for(const x of logs) {
      const row=el('div',undefined,'history-row');
      const title=x.type==='plays'?`플레이: ${outcomes[x.kind]}`:({hard:'어렵다',useful:'비슷한 연습이 된다',misclassified:'분류가 다르다'})[x.kind];
      row.append(el('strong',title),el('small',`${dateText(x.at)} · ${x.author}`));
      if(x.reference)row.append(el('p',`연습 기준: ${label(x.reference)}`,'helper'));
      if(x.classification_before)row.append(el('p',`피드백 당시 자동 분류: ${x.classification_before.primary} / ${x.classification_before.subtype}`,'helper'));
      if(x.proposed_primary||x.proposed_subtype)row.append(el('p',`내 분류 제안: ${x.proposed_primary||'주분류 미지정'} / ${x.proposed_subtype||'세부 형태 미지정'} · 검토 대기`,'helper'));
      if(x.type==='plays')row.append(el('p',`곡 전체 점수 ${x.score??'미기록'} · 구간 실수 ${x.misses??'미기록'}`,'helper'));
      if(x.note)row.append(el('p',x.note,'helper'));
      row.append(button('이 기록 삭제',()=>{if(mutate(editor,r=>{const key=x.type==='plays'?'plays':'feedback';r[key]=r[key].filter(v=>v.id!==x.id);}))renderHistory();}));
      frag.append(row);
    }
    if(!logs.length)frag.append(el('p','아직 기록이 없습니다.','helper'));
    $('feedback-history').replaceChildren(frag);
  }
  async function search(value=null) {
    try {
      const ref=value?range(value):current(),opts=readSimilarOptions();
      $('similar-status').textContent='세부분류·리듬·유지 형태를 비교하는 중…';const token=++request;
      const data=await api('/api/similar',{...ref,...opts,category:value?.category||'',subtype:value?.subtype||''});
      if(token!==request)return;latestSimilar=data;
      const chosen=data.selected_descriptor;
      $('similar-descriptor').textContent=chosen?`${chosen.primary} / ${chosen.subtype} · ${chosen.rhythm_label||'불균등 리듬'} · ${chosen.focus_speed_basis} 기준`:'지원하는 세부분류 미검출';
      $('similar-status').textContent=data.message||`${fmt(data.total,0)}개 후보`;
      const variants=new Map(data.descriptors.map(d=>[`${d.category}|${d.subtype}`,d]));
      $('similar-kind').replaceChildren(new Option('자동 대표 분류',''),...[...variants.values()].map(d=>new Option(`${d.primary} / ${d.subtype}`,`${d.category}|${d.subtype}`)));
      renderCandidates(data,$('similar-list'));
      $('similar-panel').scrollIntoView({behavior:'smooth',block:'start'});
    }catch(e){$('similar-status').textContent=e.message;}
  }
  function readSimilarOptions() {
    return {rhythm:$('similar-rhythm').value,hold:$('similar-hold').value,
      speed_min:Number($('similar-min').value),speed_max:Number($('similar-max').value),target_rate:Number($('similar-target').value),
      allow_same_song:$('similar-same-song').checked,extra_knobs:$('similar-knobs').checked,limit:20};
  }
  function renderCandidates(data,target) {
    const frag=document.createDocumentFragment();
    if(!data.results.length)frag.append(el('p','검색 결과가 없습니다.','empty'));
    for(const r of data.results) {
      frag.append(Explorer.phraseCard(range(r.candidate),r.descriptor));
    }
    target.replaceChildren(frag);
  }
  async function recommend() {
    const p=structuredClone(profile()),token=++request,criteria=$('recommend-target').value;
    const sources=p.records.filter(r=>r.weakness&&!disputed(r));
    const priority=r=>({fail:0,unstable:1,stable:3})[latest(r)?.kind]??2;
    sources.sort((a,b)=>priority(a)-priority(b)||(Date.parse(latest(a)?.at||'1970-01-01')-Date.parse(latest(b)?.at||'1970-01-01')));
    $('recommend-list').replaceChildren();
    if(!sources.length){$('recommend-status').textContent='현재 프로필의 약점 구절을 먼저 남겨주세요. 분류에 이의를 남긴 구절은 추천에서 제외합니다.';return;}
    const candidates=[],failures=[];
    for(const source of sources.slice(0,5)) {
      const last=latest(source),target=criteria==='auto'?({fail:.7,unstable:.8,stable:1})[last?.kind]??.85:Number(criteria);
      const maxRate=criteria==='auto'?({fail:.9,unstable:.95})[last?.kind]??1.25:1.25;
      $('recommend-status').textContent=`${p.name} · ${label(source)} 기준 후보를 찾는 중… (${Math.min(5,sources.length)}개 약점까지)`;
      try {
        const data=await api('/api/similar',{...source,rhythm:'same',hold:'same',speed_min:.5,speed_max:maxRate,target_rate:target,limit:30});
        if(token!==request||profile().id!==p.id)return;
        for(const r of data.results) {
          const candidate=p.records.find(x=>identity(x)===identity(range(r.candidate))),lastCandidate=latest(candidate);
          if(disputed(candidate)||lastCandidate?.kind==='stable')continue;
          const useful=candidate?.feedback.some(f=>f.kind==='useful'&&f.reference&&identity(f.reference)===identity(source));
          const deviation=Math.max(Math.abs(r.input_rate_range.min-target),Math.abs(r.input_rate_range.max-target));
          candidates.push({...r,source_query:data.query,source_preview:data.query_preview,
            personal_reasons:[`내 약점: ${label(source)}`,last?`최근 ${outcomes[last.kind]}`:'플레이 기록 전',`목표 진행 속도 ${fmt(target*100,0)}%`,...(useful?['이 기준 구절의 연습에 도움 된다고 기록함']:[])],
            personal_rank:[useful?0:1,priority(source),deviation]});
        }
        if(data.message)failures.push(`${source.song}: ${data.message}`);
      }catch(e){failures.push(`${source.song}: ${e.message}`);}
    }
    if(token!==request)return;
    candidates.sort((a,b)=>a.personal_rank[0]-b.personal_rank[0]||a.personal_rank[1]-b.personal_rank[1]||a.personal_rank[2]-b.personal_rank[2]);
    const unique=new Map();for(const r of candidates){const k=identity(range(r.candidate));if(!unique.has(k))unique.set(k,r);}
    renderCandidates({results:[...unique.values()].slice(0,12)},$('recommend-list'));
    $('recommend-status').textContent=`${p.name} · 약점 ${Math.min(5,sources.length)}개에서 ${unique.size}개 후보. 실패→70%(최대 90%), 불안정→80%(최대 95%), 기록 전→85%, 안정→100%의 입력 속도를 목표로 하는 변경 가능한 탐색 설정입니다. 난도 가중치가 아닙니다.${failures.length?' 확인 필요: '+failures.join(' / '):''}`;
  }

  if(personalProfilesEnabled) {
  const panel=el('section',undefined,'panel training-panel');panel.id='training-panel';
  panel.innerHTML=`<div class="panel-top"><h2>내 피드백 · 플레이 기록 · 추천</h2><span id="training-count" class="muted"></span></div>
    <div class="training-controls"><label>사용자 프로필<select id="training-profile"></select></label><label>새 프로필 이름<input id="training-name" maxlength="40" placeholder="사용자 이름"></label><button id="training-add" type="button" class="secondary">프로필 추가</button><button id="training-export" type="button" class="text-link">개인 기록 백업 ↓</button><label class="text-link import-label">개인 기록 가져오기<input type="file" id="training-import" accept="application/json,.json" class="sr-only"></label></div>
    <p id="training-status" class="ui-status" role="status"></p><div id="training-records" class="training-records"></div>
    <div class="training-controls"><label>추천 목표 입력 속도<select id="recommend-target"><option value="auto">플레이 기록에 맞춤</option><option value="0.7">기준의 70%</option><option value="0.85">기준의 85%</option><option value="1">기준의 100%</option></select></label><button id="recommend-run" type="button" class="secondary">내 약점으로 다음 연습 추천</button></div><p id="recommend-status" class="ui-status" role="status"></p><div id="recommend-list" class="pattern-list"></div>`;
  document.querySelector('.workspace').before(panel);
  }
  const similarPanel=el('section',undefined,'panel training-panel');similarPanel.id='similar-panel';
  similarPanel.innerHTML=`<div class="panel-top"><h2>구조가 비슷한 연습 후보</h2></div>
    <p id="similar-descriptor" class="personal-reason"></p>
    <div class="training-controls"><label>리듬<select id="similar-rhythm"><option value="same">원래 박 간격 일치</option><option value="relative">상대 리듬 일치</option></select></label><label>유지 조건<select id="similar-hold"><option value="same">유지 형태 일치</option><option value="any">유지 형태 차이 허용</option></select></label><label>최소 입력 속도비<input id="similar-min" type="number" min="0.01" value="0.5" step="0.05"></label><label>최대 입력 속도비<input id="similar-max" type="number" min="0.01" value="1.25" step="0.05"></label><label>목표 입력 속도비<input id="similar-target" type="number" min="0.01" value="0.85" step="0.05"></label></div>
    <div class="checks"><label><input id="similar-same-song" type="checkbox"> 같은 곡의 다른 구절 포함</label><label><input id="similar-knobs" type="checkbox" checked> 추가 노브 후보 허용</label></div>
    <div class="training-controls"><button id="similar-current" type="button" class="secondary">선택 구간의 비슷한 구조 찾기</button><label>선택 범위의 다른 분류<select id="similar-kind"><option value="">자동 대표 분류</option></select></label><button id="similar-again" type="button" class="text-link">이 기준·조건으로 다시 탐색</button></div>
    <p id="similar-status" class="ui-status" role="status"></p><div id="similar-list" class="pattern-list"></div>`;
  $('results').before(similarPanel);
  const selectionActions=el('div',undefined,'result-actions selection-save');
  if(personalProfilesEnabled)selectionActions.append(button('피드백·플레이 기록',()=>{try{feedback(current());}catch(e){message(e.message,true);}}));
  selectionActions.append(button('비슷한 구조 찾기',()=>search()));$('chart-input').append(selectionActions);
  $('similar-current').onclick=()=>search();
  $('similar-again').onclick=()=>{
    if(!latestSimilar){search();return;}
    const [category='',subtype='']=$('similar-kind').value.split('|');search({...range(latestSimilar.query),category,subtype});
  };
  // Stop before creating personal-record dialogs or registering storage handlers.
  if(!personalProfilesEnabled)return {feedback,search};
  const dialog=el('dialog');dialog.id='feedback-dialog';
  dialog.innerHTML=`<div class="panel-top"><h2 id="feedback-title"></h2><button id="feedback-close" type="button" class="text-link">닫기</button></div><p id="feedback-author" class="helper"></p><p id="feedback-classification" class="helper"></p><p class="helper">개인 경험과 분류 제안으로 저장합니다. 공통 난도나 원본 분류를 자동 변경하지 않습니다.</p><label class="weakness-toggle"><input id="record-weakness" type="checkbox"> 내 약점 구절로 추천에 사용</label>
    <form id="feedback-form"><h3>구절별 피드백</h3><div class="training-controls"><label>피드백<select id="feedback-kind"><option value="hard">어렵다</option><option value="useful">비슷한 연습이 된다</option><option value="misclassified">분류가 다르다</option></select></label><label>도움이 된 연습의 기준 구절<select id="feedback-reference"></select></label></div><div class="training-controls"><label>내 주분류 제안 (분류 이의 시)<input id="feedback-primary" maxlength="100" placeholder="예: BT·FX 복합"></label><label>내 세부 형태 제안 (분류 이의 시)<input id="feedback-subtype" maxlength="100" placeholder="예: 상하트릴"></label></div><label>피드백 메모<textarea id="feedback-note" maxlength="1000" rows="2"></textarea></label><button type="submit" class="secondary">피드백 저장</button></form>
    <form id="play-form"><h3>플레이 결과</h3><div class="training-controls"><label>결과<select id="play-kind"><option value="fail">처리 실패</option><option value="unstable">불안정</option><option value="stable">안정적으로 처리</option></select></label><label>플레이 일시 (한국 시간)<input id="play-at" type="datetime-local" required></label><label>곡 전체 점수 (선택)<input id="play-score" type="number" min="0" max="10000000" step="1"></label><label>구간 실수 수 (선택)<input id="play-misses" type="number" min="0" max="100000" step="1"></label></div><label>플레이 메모<textarea id="play-note" maxlength="1000" rows="2"></textarea></label><button type="submit" class="secondary">플레이 기록 저장</button></form><p id="feedback-message" role="status" class="helper"></p><h3>누적 기록</h3><div id="feedback-history"></div>`;
  document.body.append(dialog);

  $('feedback-close').onclick=()=>dialog.close();
  $('record-weakness').onchange=()=>{if(!mutate(editor,r=>r.weakness=$('record-weakness').checked))renderHistory();};
  $('feedback-form').onsubmit=e=>{
    e.preventDefault();const kind=$('feedback-kind').value,ref=$('feedback-reference').value;
    if(kind==='useful'&&!ref){$('feedback-message').textContent='어느 구절의 연습에 도움이 되는지 기준 구절을 선택해주세요.';return;}
    if(kind==='misclassified'&&!$('feedback-primary').value.trim()&&!$('feedback-subtype').value.trim()){$('feedback-message').textContent='다르다고 생각하는 주분류 또는 세부 형태를 적어주세요.';return;}
    if(mutate(editor,r=>{r.feedback.push({id:uid(),kind,at:new Date().toISOString(),author:profile().name,source:'explicit_local_user_feedback',note:$('feedback-note').value,
      proposed_primary:kind==='misclassified'?$('feedback-primary').value.trim():'',proposed_subtype:kind==='misclassified'?$('feedback-subtype').value.trim():'',classification_before:editorClassification,reference:kind==='useful'?JSON.parse(ref):null});if(kind==='hard')r.weakness=true;})){
      $('feedback-message').textContent='피드백을 날짜·작성자·구절에 연결해 저장했습니다.';renderHistory();}
  };
  $('play-form').onsubmit=e=>{
    e.preventDefault();const kind=$('play-kind').value,at=new Date($('play-at').value+':00+09:00');
    if(!Number.isFinite(at.getTime())||at.getTime()>Date.now()+300000){$('feedback-message').textContent='플레이 일시를 확인해주세요.';return;}
    const score=$('play-score').value===''?null:Number($('play-score').value),misses=$('play-misses').value===''?null:Number($('play-misses').value);
    if(mutate(editor,r=>{r.plays.push({id:uid(),kind,at:at.toISOString(),author:profile().name,note:$('play-note').value,score,misses});
      if(latest(r).id===r.plays.at(-1).id)r.weakness=kind!=='stable';})){
      $('feedback-message').textContent='플레이 기록을 저장했습니다. 최신 결과에 따라 약점 상태와 다음 추천 목표를 조정합니다.';renderHistory();}
  };
  $('recommend-run').onclick=recommend;
  $('training-add').onclick=()=>{
    const name=$('training-name').value.trim();if(!name){message('새 프로필 이름을 입력해주세요.',true);return;}
    const next=structuredClone(store),id=uid();next.profiles.push({id,name,records:[]});next.active=id;
    if(persist(next)){$('training-name').value='';$('similar-list').replaceChildren();}
  };
  $('training-profile').onchange=()=>{const next=structuredClone(store);next.active=$('training-profile').value;if(persist(next)){$('similar-list').replaceChildren();dialog.close();}};
  $('training-export').onclick=()=>{
    const url=URL.createObjectURL(new Blob([JSON.stringify(store,null,2)],{type:'application/json'}));const a=el('a');a.href=url;a.download='sdvx-personal-training.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  $('training-import').onchange=async e=>{
    const file=e.target.files[0];if(!file)return;
    try {
      if(file.size>5*1024*1024)throw new Error('5MB 이내의 개인 기록 백업을 선택해주세요.');
      const incoming=validate(JSON.parse(await file.text())),next=structuredClone(store);
      for(const p of incoming.profiles) {
        const existing=next.profiles.find(x=>x.id===p.id);
        if(!existing){next.profiles.push(p);continue;}
        for(const r of p.records) {
          const old=existing.records.find(x=>identity(x)===identity(r));
          if(!old){existing.records.push(r);continue;}
          for(const key of ['feedback','plays']){const unique=new Map(old[key].map(x=>[x.id,x]));for(const x of r[key])if(!unique.has(x.id))unique.set(x.id,x);old[key]=[...unique.values()];}
          // Existing manual weakness settings are preserved on merge.
        }
      }
      if(persist(next))message('프로필별 기록을 중복 없이 합쳤습니다.');
    }catch(e){message(`가져오기 실패: ${e.message}`,true);}finally{e.target.value='';}
  };
  try{const raw=localStorage.getItem(storageKey);if(raw)store=validate(JSON.parse(raw));}catch(e){storageFailed=true;}
  window.addEventListener('storage',e=>{if(e.key!==storageKey)return;try{store=e.newValue?validate(JSON.parse(e.newValue)):structuredClone(initial);storageFailed=false;request++;dialog.close();render();$('recommend-list').replaceChildren();}catch(err){message(err.message,true);}});
  render();if(storageFailed)message('기존 개인 기록을 읽지 못했습니다. 덮어쓰기를 막았습니다.',true);
  return {feedback,search};
})();
