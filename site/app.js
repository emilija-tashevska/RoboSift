'use strict';
const $ = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const cameraNames = ['Exterior 1', 'Exterior 2', 'Wrist'];
const fields = [['visibility','Visibility'],['use','Use of time'],['quality','Recording quality']];
let report, currentId=null, overrides={}, editingId=null;
let toastTimer, activeJob=false;
const stamp=t=>Math.floor(Math.max(0,t||0)/60)+':'+String(Math.floor(Math.max(0,t||0))%60).padStart(2,'0');
const epId=id=>String(id).padStart(3,'0');
const byId=id=>report.episodes.find(r=>r.id===id);
// A correction only counts on top of an assessment, as in the export.
const correction=id=>byId(id).outcome ? overrides[id] : undefined;
const read=id=>({...byId(id),...correction(id),corrected:!!correction(id),decision:reviewStatus.get(id) || 'none',collections:memberships.get(id) || []});
const storageKey=()=>`takecheck/v1/${report.repo}/${report.revision}/${report.version}`;
function notify(message,action){
  clearTimeout(toastTimer); $('toast').textContent=message; $('toast').hidden=false;
  if(action){const button=el('button',action.label);button.type='button';button.onclick=()=>{$('toast').hidden=true;action.run();};$('toast').append(button);}
  if(!action?.keep)toastTimer=setTimeout(()=>$('toast').hidden=true,action?8000:3500);
}
function loadReport(data){
  if (!data || !Array.isArray(data.episodes) || !data.episodes.length) throw new Error('The report has no episodes.');
  restoreLiveScores(data);
  // An Undo belongs to the dataset it was offered for.
  if($('toast').querySelector('button'))$('toast').hidden=true;
  report=data; overrides={};
  openReports.set(datasetKey(),data);
  try {
    let stored = localStorage.getItem(storageKey());
    if (!stored && data.repo === 'lerobot/droid_100' && data.version === '1.2') {
      const previous = localStorage.getItem('takecheck/v1/'+data.repo+'/'+data.revision+'/1.1');
      if (previous) { localStorage.setItem(storageKey(),previous); stored=previous; }
    }
    overrides=JSON.parse(stored||'{}') || {};
  }catch{}
  currentId=null;filters=EpisodeFilters.defaults();page=0;exploreScroll=0;browseIds=[];
  skippedReviews=new Set();decisionFor=null;picked.clear();readReviews();readCollections();
  $('dataset-title').textContent=report.repo==='lerobot/droid_100'?'DROID-100':report.repo.split('/').pop();
  $('repo').textContent=report.repo+' ↗';$('repo').href='https://huggingface.co/datasets/'+report.repo+'/tree/'+report.revision;
  if(report.repo.startsWith('local:')){
    $('dataset-title').textContent=report.browserImported ? report.repo.slice('local:'.length) : 'Uploaded dataset';
    $('repo').removeAttribute('href');$('repo').textContent='Dataset ZIP';
  }
  $('robot').textContent=report.robot;
  $('side-dataset').textContent=$('dataset-title').textContent;
  renderReport();
}
function all(){return report.episodes.map(r=>read(r.id));}
function renderReport(){
  useReviews(reviewLog); // A new score can put an episode in the queue.
  const episodes=all(), rated=episodes.filter(r=>r.score!==null).length;
  const review=episodes.filter(r=>r.label==='Review').length;
  const skipped=episodes.length-rated-review;
  $('coverage-num').textContent=episodes.length+' episodes';
  const bar=$('coverage-bar'),key=$('coverage-key');
  bar.replaceChildren();key.replaceChildren();
  const counts=[['Scored',rated,'#78a741'],['Review',review,'#dbb261'],['Unscored',skipped,'#c4cdbb']];
  counts.forEach(([name,n,color])=>{
    if(n){const seg=el('span');seg.style.flex=String(n);seg.style.background=color;bar.append(seg);}
    const label=el('span');const dot=el('i',undefined,'key-dot');dot.style.background=color;
    label.append(dot,document.createTextNode(n+' '+name.toLowerCase()));key.append(label);
  });
  $('pick-unscored').hidden=!episodes.some(ep=>canLaunchScore(ep,report));
  if(view==='explore')renderExplore();
  if(view==='review')renderReviewPage();
  if(view==='collections')renderCollectionsPage();
  refreshExport();
}
function pill(label,small=false){return el('span',label,'pill '+label.toLowerCase()+(small?' table-pill':''));}
function neighbors(){
  // Step through the results as they were on opening, so a correction does not lose the reviewer's place.
  let list=browseIds.map(byId);
  if(!list.some(r=>r.id===currentId))list=[...report.episodes].sort((a,b)=>a.id-b.id);
  return {list,idx:list.findIndex(r=>r.id===currentId),filtered:list.length<report.episodes.length};
}
// Only the bundled DROID-100 recordings come with readings. They were checked against this exact revision.
function readSensors(r){
  const demo=window.TAKECHECK_DEMO;
  if(report.repo!==demo.repo || report.revision!==demo.revision || location.protocol==='file:')return null;
  return fetch('sensors/ep-'+epId(r.id)+'.json').then(response=>{if(!response.ok)throw new Error('Unavailable.');return response.json();});
}
function showEpisode(id){
  const r=read(id); currentId=id;
  if (!r.views.length && report.repo === 'lerobot/droid_100') {
    const activeReport = report;
    window.enrichDroidEpisode(r).then(media => {
      if (report !== activeReport || currentId !== id || !media.views.length) return;
      Object.assign(byId(id), {views:media.views, viewStarts:media.viewStarts, duration:media.duration, motionTrace:r.motionTrace || media.motionTrace});
      showEpisode(id);
    }).catch(() => notify('The source recording could not be loaded.'));
  }
  $('episode-index').textContent='Episode '+epId(id);$('crumb-episode').textContent='Episode '+epId(id);
  $('task-title').textContent=r.task || 'Task instruction unavailable';
  $('source-view').hidden=report.repo.startsWith('local:');
  $('source-view').href='https://huggingface.co/spaces/lerobot/visualize_dataset?path=/'+report.repo+'/episode_'+id;
  const {list,idx,filtered}=neighbors();
  $('position').textContent=(idx+1)+' of '+list.length+(reviewing?' in review':filtered?' in these results':'');
  $('previous').disabled=idx<=0;$('next').disabled=!list.length||idx>=list.length-1;
  if (r.cameraNames) $('camera-count').textContent=r.views.length+(r.views.length===1?' camera':' cameras');
  else $('camera-count').textContent='3 cameras';
  Player.load({
    cameras:r.views.map((src,i)=>({src,name:r.cameraNames?.[i] || cameraNames[i] || 'Camera '+(i+1),
      start:Number(r.viewStarts?.[i]) || 0,poster:i===0 ? r.poster : ''})),
    duration:r.duration,rate:report.fps,trace:r.motionTrace,lead:r.lead,tail:r.tail,evidence:r.evidence,message:r.reason,sensors:readSensors(r)
  });
  renderAssessment();renderDecision();renderMembership();
}
function move(dir){const {list,idx}=neighbors();const r=list[idx+dir];if(r)openEpisode(r.id);}
$('previous').onclick=()=>move(-1);$('next').onclick=()=>move(1);
function renderAssessment(){
  const r=read(currentId);const auto=byId(currentId);
  $('assessment-source').textContent=correction(currentId)?'Corrected':auto.outcome?'Automatic':'Coverage';
  $('score').textContent=r.score??'—';$('out-of').hidden=r.score===null;
  $('verdict').replaceChildren(pill(r.label));$('criteria').replaceChildren();
  const metrics=[['outcome','Task completion',r.outcome==='success'?100:r.outcome==='failure'?0:null,
    r.outcome==='success'?'Success':r.outcome==='failure'?'Failed':r.outcome==='unclear'?'Unclear':'—',r.reason],...fields.map(([k,title])=>[k,title,r[k],r[k]===undefined?'—':String(r[k]),r[k==='quality'?'qualityReason':k==='use'?'useReason':'visibilityReason']])];
  for(const [k,name,percent,value,detail] of metrics){
    const box=el('details',undefined,'metric');const summary=el('summary');
    const label=el('div',undefined,'metric-label');label.append(el('b',name),el('span',value));
    const bar=el('div',undefined,'track'),fill=el('i');fill.style.width=(percent||0)+'%';bar.append(fill);summary.append(label,bar);box.append(summary);
    let explanation=detail||'This criterion was not assessed.';
    if(k==='visibility' && r.cameraVisibility && !correction(currentId))explanation+=' Visible samples per camera (of 6): '+r.cameraVisibility.join(' / ')+'.';
    if(correction(currentId))explanation='Reviewer-adjusted assessment. '+(r.note||'');
    box.append(el('p',explanation,'metric-explanation'));$('criteria').append(box);
  }
  $('evidence-reason').textContent=correction(currentId)?(r.note||('Reviewer selected '+r.outcome+'.')):r.reason;
  $('seek-evidence').hidden=!Number.isFinite(r.evidence)||!r.views.length;
  $('seek-evidence').textContent='▶ '+stamp(r.evidence);
  $('seek-evidence').onclick=()=>Player.jump(r.evidence);
  $('correct').hidden=!auto.outcome;
  $('launch-episode-score').hidden=!canLaunchScore(r,report);
  if(!correction(currentId) && r.liveAssessment) $('assessment-source').textContent='Live vision score';
  const vis=Array.isArray(r.cameraVisibility)?'Estimated visible samples (out of 6): '+cameraNames.map((name,i)=>name+' '+r.cameraVisibility[i]).join(', '):'';
  if(vis && !correction(currentId))$('criteria').children[1].title=vis+' · '+(r.visibilityReason||'');
}
function labelScore(r){
  if(r.outcome==='unclear')return {score:null,label:'Review'};
  let score=Math.round((r.outcome==='success'?50:0)+r.visibility*.25+r.use*.15+r.quality*.10);
  if(r.outcome==='failure')score=Math.min(score,49);
  return {score,label:score>=85?'Excellent':score>=50?'Good':'Bad'};
}
function storeEdits(){try{localStorage.setItem(storageKey(),JSON.stringify(overrides));return true;}catch{notify('Browser storage is unavailable. This edit is kept for this session.');return false;}}
function showEdit(){
  editingId=currentId;const r=read(editingId);$('edit-subtitle').textContent='Episode '+epId(r.id)+' · '+r.task;
  $('outcome-input').value=r.outcome;$('edit-note').value=r.note||'';
  const area=$('edit-metrics');area.replaceChildren();
  for(const [k,name] of fields){
    const label=el('label',name),input=el('input');input.id='ed-'+k;input.type='range';input.min=0;input.max=100;input.value=r[k];
    const output=el('output',r[k]);input.oninput=()=>output.textContent=input.value;label.append(input,output);area.append(label);
  }
  $('reset-review').disabled=!overrides[editingId];$('edit').showModal();
}
$('correct').onclick=showEdit;
$('edit-form').onsubmit=e=>{
  e.preventDefault();const r={outcome:$('outcome-input').value,note:$('edit-note').value.trim()};
  fields.forEach(([k])=>r[k]=Number($('ed-'+k).value));Object.assign(r,labelScore(r));overrides[editingId]=r;
  const saved=storeEdits();$('edit').close();renderAssessment();renderReport();if(saved)notify('Correction saved.');
};
$('reset-review').onclick=()=>{delete overrides[editingId];storeEdits();$('edit').close();renderAssessment();renderReport();notify('Automatic assessment restored.');};
$('compare-open').onclick=()=>{
  const r=window.TAKECHECK_DEMO.episodes.find(ep=>ep.id===60), c=window.TAKECHECK_CONTROL;
  if(!r||!c){notify('Comparison recordings are unavailable.');return;}
  const grid=$('compare-grid');grid.replaceChildren();
  for(const [title,source,src] of [['Original recording',r,r.views[1]],['Interrupted test clip',c,c.view]]){
    const article=el('article'),heading=el('h3',title),movie=el('video');movie.controls=true;movie.playsInline=true;movie.preload='metadata';movie.src=src;
    const scores=el('div',undefined,'compare-score');scores.append(el('b',(source.score??'—')+' / 100'),pill(source.label));
    article.append(heading,movie,scores,el('p',source.reason));grid.append(article);
  }
  $('compare').showModal();
};
$('compare').addEventListener('close',()=>$('compare-grid').querySelectorAll('video').forEach(v=>v.pause()));
[$('guide-open'),$('guide-footer')].forEach(b=>b.onclick=()=>$('guide').showModal());
document.querySelectorAll('dialog .x').forEach(b=>b.onclick=()=>b.closest('dialog').close());
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target===d && !(d.id==='import' && activeJob)){const b=d.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)d.close();}}));
// The second half of a double click can land on a control that has just moved under the pointer, or on the page
// behind a dialog that has just closed. Only accept it on the control that took the first click.
let clicked=null;
for(const type of ['mousedown','click'])document.addEventListener(type,e=>{
  if(!e.detail)return; // Keyboard, or a label passing its click on.
  const label=e.target.closest('label'),control=label?.control || e.target.closest('button,a,input,select,textarea,summary,tr,dialog');
  if(e.detail>1 && control!==clicked){e.preventDefault();e.stopImmediatePropagation();return;}
  if(type==='click')clicked=control;
},true);
bindEpisodeScoring();
bindExplore();
bindReviews();
bindCollections();
Player.bind();
loadReport(window.TAKECHECK_DEMO);
// A saved server report is opened by dataset-actions.js, which then restores the rest of the link.
if(!/(?:^#|&)report=[a-f0-9]{16}(?:&|$)/.test(location.hash))applyRoute();
