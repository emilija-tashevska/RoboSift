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
const video=$('video');
let report, currentId, camera=0, page=0, filter='All', overrides={}, pendingSeek=null;
let toastTimer, activeJob=false;
const pageSize=8;
const stamp=t=>Math.floor(Math.max(0,t||0)/60)+':'+String(Math.floor(Math.max(0,t||0))%60).padStart(2,'0');
const epId=id=>String(id).padStart(3,'0');
const byId=id=>report.episodes.find(r=>r.id===id);
const read=id=>({...byId(id),...(overrides[id] || {})});
const storageKey=()=>`takecheck/v1/${report.repo}/${report.revision}/${report.version}`;
function notify(message){
  clearTimeout(toastTimer); $('toast').textContent=message; $('toast').hidden=false;
  toastTimer=setTimeout(()=>$('toast').hidden=true,3500);
}
function loadReport(data){
  if (!data || !Array.isArray(data.episodes) || !data.episodes.length) throw new Error('The report has no episodes.');
  report=data; overrides={};
  try{overrides=JSON.parse(localStorage.getItem(storageKey())||'{}') || {};}catch{}
  filter='All';page=0;$('search').value='';$('sort').value='best';
  const featured=[54,60,21,91].map(id=>report.episodes.find(r=>r.id===id && r.label==='Excellent' && r.views.length)).find(Boolean);
  currentId=(featured || report.episodes.find(r=>r.views.length) || report.episodes[0]).id;
  $('dataset-title').textContent=report.repo==='lerobot/droid_100'?'DROID-100':report.repo.split('/').pop();
  $('repo').textContent=report.repo+' ↗';$('repo').href='https://huggingface.co/datasets/'+report.repo+'/tree/'+report.revision;
  $('robot').textContent=report.robot;
  renderReport();showEpisode(currentId,false);
}
function all(){return report.episodes.map(r=>read(r.id));}
function renderReport(){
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
  $('episode-count').textContent=episodes.length;
  renderFilters();renderRows();
}
function renderFilters(){
  const target=$('filters');target.replaceChildren();
  const labels=['All','Excellent','Good','Bad','Review','Unscored'];
  const counts={};all().forEach(r=>counts[r.label]=(counts[r.label]||0)+1);
  labels.filter(v=>v==='All'||counts[v]||filter===v).forEach(v=>{
    const b=el('button',v);b.classList.toggle('selected',filter===v);
    b.setAttribute('aria-pressed',filter===v);
    b.onclick=()=>{filter=v;page=0;renderFilters();renderRows();};target.append(b);
  });
}
function ordered(){
  const q=$('search').value.toLowerCase().trim();
  const sort=$('sort').value;
  return all().filter(r=>(filter==='All'||r.label===filter) && (!q || (epId(r.id)+' '+r.task+' '+r.label+' '+r.reason).toLowerCase().includes(q)))
    .sort((a,b)=>{
      if(sort==='id')return a.id-b.id;
      const rank=r=>r.score!==null?0:r.label==='Review'?1:2;
      return rank(a)-rank(b) || (sort==='worst'?(a.score??0)-(b.score??0):(b.score??0)-(a.score??0)) || a.id-b.id;
    });
}
function pill(label,small=false){return el('span',label,'pill '+label.toLowerCase()+(small?' table-pill':''));}
function renderRows(){
  const list=ordered(),body=$('rows');body.replaceChildren();
  page=Math.min(page,Math.max(0,Math.ceil(list.length/pageSize)-1));
  const start=page*pageSize;
  for(const r of list.slice(start,start+pageSize)){
    const tr=el('tr');tr.setAttribute('aria-current',r.id===currentId);
    const idCell=el('td');const pick=el('button','#'+epId(r.id),'row-link');
    pick.setAttribute('aria-label','Open episode '+epId(r.id));pick.onclick=e=>{e.stopPropagation();showEpisode(r.id,true);};idCell.append(pick);
    tr.append(idCell,el('td',r.task || 'Task instruction unavailable'),el('td',stamp(r.duration)));
    const rating=el('td');rating.append(pill(r.label,true));tr.append(rating,el('td',r.score??'—'),el('td','↗'));
    tr.onclick=()=>showEpisode(r.id,true);body.append(tr);
  }
  if(!list.length){const row=el('tr'),cell=el('td','No episodes match these filters.','empty-row');cell.colSpan=6;row.append(cell);body.append(row);}
  $('range-label').textContent=list.length?`Showing ${start+1}–${Math.min(start+pageSize,list.length)} of ${list.length} episodes`:'0 episodes';
  $('page-prev').disabled=!page;$('page-next').disabled=start+pageSize>=list.length;
}
function neighbors(){
  const playable=report.episodes.filter(r=>r.views.length);
  const idx=playable.findIndex(r=>r.id===currentId);
  return {list:playable,idx};
}
function showEpisode(id,scroll){
  const r=read(id); currentId=id;camera=0;
  $('episode-index').textContent='Episode '+epId(id);
  $('task-title').textContent=r.task || 'Task instruction unavailable';
  $('source-view').href='https://huggingface.co/spaces/lerobot/visualize_dataset?path=/'+report.repo+'/episode_'+id;
  const {list,idx}=neighbors();
  $('previous').disabled=idx<=0;$('next').disabled=!list.length||idx>=list.length-1;
  const tabs=$('camera-tabs');tabs.replaceChildren();
  r.views.forEach((_,i)=>{const b=el('button',cameraNames[i]);b.onclick=()=>{if(i!==camera)switchView(i,video.currentTime,!video.paused);};tabs.append(b);});
  $('empty-reason').textContent=r.reason;
  switchView(0,0,false);renderAssessment();renderRows();
  if(scroll)$('inspector').scrollIntoView({behavior:'instant',block:'start'});
}
function switchView(index,time,playAfter){
  const r=read(currentId);camera=index;video.pause();
  const exists=!!r.views[index];
  $('video-empty').hidden=exists;$('big-play').hidden=!exists;video.hidden=!exists;
  $('camera-tag').hidden=!exists;$('camera-tag').textContent=cameraNames[index];
  $('play').disabled=!exists;$('expand').disabled=!exists;$('scrubber').disabled=!exists;
  Array.from($('camera-tabs').children).forEach((b,i)=>{b.classList.toggle('selected',i===index);b.setAttribute('aria-pressed',i===index);});
  $('scrubber').value=0;$('time').textContent=stamp(time)+' / '+stamp(r.duration);
  if(!exists){video.removeAttribute('src');video.removeAttribute('poster');video.load();return;}
  if(index===0 && r.poster)video.poster=r.poster;else video.removeAttribute('poster');
  pendingSeek={time,playAfter};
  video.src=r.views[index];video.load();
}
video.onloadedmetadata=()=>{
  if(pendingSeek){
    const {time,playAfter}=pendingSeek;pendingSeek=null;
    if(time>0)video.currentTime=Math.max(0,Math.min(time,video.duration-.03));
    if(playAfter)video.play().catch(()=>{});
  }
};
function toggle(){if(video.hidden)return;if(video.paused){video.play().catch(()=>notify('Playback could not start. Try a different camera.'));}else video.pause();}
$('big-play').onclick=toggle;$('play').onclick=toggle;video.onclick=toggle;
video.onplay=()=>{$('play').textContent='Ⅱ';$('play').setAttribute('aria-label','Pause recording');$('big-play').hidden=true;};
video.onpause=()=>{$('play').textContent='▶';$('play').setAttribute('aria-label','Play recording');$('big-play').hidden=video.hidden;};
video.onended=()=>{$('big-play').hidden=false;};
video.ontimeupdate=()=>{
  if(!Number.isFinite(video.duration))return;
  $('scrubber').value=Math.round(1000*video.currentTime/video.duration);
  drawMotion();
  $('time').textContent=stamp(video.currentTime)+' / '+stamp(video.duration);
};
video.onerror=()=>{
  if(!video.getAttribute('src'))return;
  $('video-empty').hidden=false;$('empty-reason').textContent='This camera recording could not be opened.';
  $('big-play').hidden=true;$('camera-tag').hidden=true;
};
$('scrubber').oninput=e=>{if(video.duration)video.currentTime=video.duration*e.target.value/1000;};
$('expand').onclick=()=>{const target=$('screen');if(document.fullscreenElement)document.exitFullscreen();else if(target.requestFullscreen)target.requestFullscreen().catch(()=>{});else if(video.webkitEnterFullscreen)video.webkitEnterFullscreen();};
function move(dir){const {list,idx}=neighbors();const r=list[idx+dir];if(r)showEpisode(r.id,false);}
$('previous').onclick=()=>move(-1);$('next').onclick=()=>move(1);
function renderAssessment(){
  const r=read(currentId);const auto=byId(currentId);
  $('assessment-source').textContent=overrides[currentId]?'Corrected':auto.outcome?'Automatic':'Coverage';
  $('score').textContent=r.score??'—';$('out-of').hidden=r.score===null;
  $('verdict').replaceChildren(pill(r.label));$('criteria').replaceChildren();
  const metrics=[['outcome','Task completion',r.outcome==='success'?100:r.outcome==='failure'?0:null,
    r.outcome==='success'?'Success':r.outcome==='failure'?'Failed':r.outcome==='unclear'?'Unclear':'—',r.reason],...fields.map(([k,title])=>[k,title,r[k],r[k]===undefined?'—':String(r[k]),r[k==='quality'?'qualityReason':k==='use'?'useReason':'visibilityReason']])];
  for(const [k,name,percent,value,detail] of metrics){
    const box=el('details',undefined,'metric');const summary=el('summary');
    const label=el('div',undefined,'metric-label');label.append(el('b',name),el('span',value));
    const bar=el('div',undefined,'track'),fill=el('i');fill.style.width=(percent||0)+'%';bar.append(fill);summary.append(label,bar);box.append(summary);
    let explanation=detail||'This criterion was not assessed.';
    if(k==='visibility' && r.cameraVisibility && !overrides[currentId])explanation+=' Visible samples per camera (of 6): '+r.cameraVisibility.join(' / ')+'.';
    if(overrides[currentId])explanation='Reviewer-adjusted assessment. '+(r.note||'');
    box.append(el('p',explanation,'metric-explanation'));$('criteria').append(box);
  }
  $('evidence-reason').textContent=overrides[currentId]?(r.note||('Reviewer selected '+r.outcome+'.')):r.reason;
  $('seek-evidence').hidden=!Number.isFinite(r.evidence)||!r.views.length;
  $('seek-evidence').textContent='▶ '+stamp(r.evidence);
  $('seek-evidence').onclick=()=>{video.currentTime=Math.min(r.evidence,video.duration-.03);video.pause();};
  $('correct').hidden=!auto.outcome;
  const vis=Array.isArray(r.cameraVisibility)?'Estimated visible samples (out of 6): '+cameraNames.map((name,i)=>name+' '+r.cameraVisibility[i]).join(', '):'';
  if(vis && !overrides[currentId])$('criteria').children[1].title=vis+' · '+(r.visibilityReason||'');
  $('motion-panel').hidden=!r.motionTrace?.length;
  requestAnimationFrame(drawMotion);
}
function drawMotion(){
  if(!report||currentId==null||$('motion-panel').hidden)return;
  const canvas=$('motion-chart'), trace=read(currentId).motionTrace;
  if(!trace?.length)return;
  const width=Math.max(1,Math.round(canvas.clientWidth)),height=38;
  const ratio=window.devicePixelRatio||1;
  if(canvas.width!==Math.round(width*ratio)||canvas.height!==Math.round(height*ratio)){canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);}
  const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);
  ctx.clearRect(0,0,width,height);
  const elapsed=video.duration?video.currentTime/video.duration:0;
  const stride=width/trace.length;
  trace.forEach((v,i)=>{const h=3+v*(height-6);ctx.fillStyle=i/trace.length<=elapsed?'#719943':'#bdcda9';ctx.fillRect(i*stride,height-h,Math.max(1,stride-2),h);});
  ctx.fillStyle='#365525';ctx.fillRect(Math.min(width-2,elapsed*width),0,2,height);
  canvas.setAttribute('aria-valuenow',String(Math.round(elapsed*100)));
}
$('motion-chart').onclick=e=>{if(video.duration)video.currentTime=Math.max(0,Math.min(1,e.offsetX/e.currentTarget.clientWidth))*video.duration;};
$('motion-chart').onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)&&video.duration){e.preventDefault();video.currentTime=Math.max(0,Math.min(video.duration,video.currentTime+(e.key==='ArrowLeft'?-1:1)));}};
window.addEventListener('resize',drawMotion);
function labelScore(r){
  if(r.outcome==='unclear')return {score:null,label:'Review'};
  let score=Math.round((r.outcome==='success'?50:0)+r.visibility*.25+r.use*.15+r.quality*.10);
  if(r.outcome==='failure')score=Math.min(score,49);
  return {score,label:score>=85?'Excellent':score>=50?'Good':'Bad'};
}
function storeEdits(){try{localStorage.setItem(storageKey(),JSON.stringify(overrides));return true;}catch{notify('Browser storage is unavailable. This edit is kept for this session.');return false;}}
function showEdit(){
  const r=read(currentId);$('edit-subtitle').textContent='Episode '+epId(r.id)+' · '+r.task;
  $('outcome-input').value=r.outcome;$('edit-note').value=r.note||'';
  const area=$('edit-metrics');area.replaceChildren();
  for(const [k,name] of fields){
    const label=el('label',name),input=el('input');input.id='ed-'+k;input.type='range';input.min=0;input.max=100;input.value=r[k];
    const output=el('output',r[k]);input.oninput=()=>output.textContent=input.value;label.append(input,output);area.append(label);
  }
  $('reset-review').disabled=!overrides[currentId];$('edit').showModal();
}
$('correct').onclick=showEdit;
$('edit-form').onsubmit=e=>{
  e.preventDefault();const r={outcome:$('outcome-input').value,note:$('edit-note').value.trim()};
  fields.forEach(([k])=>r[k]=Number($('ed-'+k).value));Object.assign(r,labelScore(r));overrides[currentId]=r;
  const saved=storeEdits();$('edit').close();renderAssessment();renderReport();if(saved)notify('Correction saved.');
};
$('reset-review').onclick=()=>{delete overrides[currentId];storeEdits();$('edit').close();renderAssessment();renderReport();notify('Automatic assessment restored.');};
$('search').oninput=()=>{page=0;renderRows();};$('sort').onchange=()=>{page=0;renderRows();};
$('page-prev').onclick=()=>{page--;renderRows();};$('page-next').onclick=()=>{page++;renderRows();};
$('export').onclick=()=>{
  const selected=all().filter(r=>r.label==='Excellent'||r.label==='Good').sort((a,b)=>b.score-a.score);
  const result={dataset:report.repo,revision:report.revision,selection:'Excellent and Good',episode_indices:selected.map(r=>r.id),episodes:selected.map(r=>({episode_index:r.id,task:r.task,score:r.score,rating:r.label,reviewer_corrected:!!overrides[r.id]}))};
  const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
  const link=el('a');link.href=url;link.download=report.repo.split('/').pop()+'-shortlist.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
  notify('Exported '+selected.length+' Good or Excellent episodes.');
};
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
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target===d){const b=d.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)d.close();}}));
document.querySelector('.brand').onclick=e=>{e.preventDefault();window.scrollTo({top:0});};
document.querySelectorAll('.analyze-trigger').forEach(b=>b.onclick=()=>{if(!activeJob)$('import-status').textContent='';$('import').showModal();});
$('use-example').onclick=()=>{$('dataset-url').value='https://huggingface.co/datasets/lerobot/droid_100';$('dataset-url').focus();};
async function api(url,options){
  const req=await fetch(url,options);
  let data;try{data=await req.json();}catch{throw new Error('The local analysis service is unavailable. Open Start Takecheck to analyze a new dataset.');}
  if(!req.ok)throw new Error(data.message||'The request could not be completed.');return data;
}
$('import-form').onsubmit=async e=>{
  e.preventDefault();if(activeJob)return;
  const url=$('dataset-url').value.trim(),status=$('import-status');
  if(!/^(https:\/\/huggingface\.co\/datasets\/)?[\w-][\w.-]*\/[\w-][\w.-]*\/?$/.test(url)){status.textContent='Enter a Hugging Face dataset link or owner/dataset ID.';return;}
  activeJob=true;$('import-submit').disabled=true;status.textContent='Reading the dataset…';
  try{
    if(location.protocol==='file:'){
      if(!['lerobot/droid_100','https://huggingface.co/datasets/lerobot/droid_100'].includes(url.replace(/\/$/,'')))throw new Error('Open Start Takecheck on this Mac to analyze a new dataset.');
      loadReport(window.TAKECHECK_DEMO);$('import').close();notify('Loaded the saved DROID-100 analysis.');return;
    }
    const job=await api('/api/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});
    for(;;){
      const update=await api('/api/jobs/'+job.job);status.textContent=update.message;
      if(update.status==='error')throw new Error(update.message);
      if(update.status==='done'){
        const nextReport=await api(update.report);loadReport(nextReport);$('import').close();
        notify(update.cached?'Loaded the saved analysis for this revision.':'Dataset analysis complete.');break;
      }
      await new Promise(done=>setTimeout(done,1100));
    }
  }catch(err){status.textContent=err.message||'Analysis could not be completed.';}
  finally{activeJob=false;$('import-submit').disabled=false;}
};
if(document.documentElement.dataset.hosting==='static'){
  const browse=document.querySelector('.analyze-trigger');
  browse.textContent='Browse episodes ↓';
  browse.onclick=()=>$('library').scrollIntoView({block:'start'});
  $('import').remove();
}
loadReport(window.TAKECHECK_DEMO);
