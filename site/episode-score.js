'use strict';

// Keep a live assessment separate from a person's corrections to that assessment.
const liveScoreFields = ['task','outcome','reason','visibility','visibilityReason','use','useReason',
  'quality','qualityReason','score','label','liveAssessment'];
function liveScoreKey(data) {
  return 'robosift/live-scores/v1/' + JSON.stringify([data.repo,data.revision,data.id]);
}
function restoreLiveScores(data) {
  try {
    const saved=JSON.parse(localStorage.getItem(liveScoreKey(data)) || '{}');
    for (const episode of data.episodes) {
      const result=saved[episode.id];
      if (episode.label==='Unscored' && result?.liveAssessment && ['success','failure','unclear'].includes(result.outcome)) {
        for(const key of liveScoreFields) episode[key]=result[key];
      }
    }
  } catch { /* The workspace still works without browser storage. */ }
}
function saveLiveScore(data, episode, result) {
  Object.assign(episode,result);
  try {
    const key=liveScoreKey(data);
    const saved=JSON.parse(localStorage.getItem(key)||'{}');
    saved[episode.id]=result;
    localStorage.setItem(key,JSON.stringify(saved));
    return true;
  } catch { return false; }
}
function awaitVideoEvent(player, name, action) {
  return new Promise((resolve,reject)=>{
    const stop=()=>{clearTimeout(timer);player.removeEventListener(name,done);player.removeEventListener('error',fail);};
    const done=()=>{stop();resolve();};
    const fail=()=>{stop();reject(new Error('The camera video could not be read. Check access to the source recording and retry.'));};
    const timer=setTimeout(fail,20000);
    player.addEventListener(name,done);player.addEventListener('error',fail);
    try { action(); } catch (error) {stop();reject(error);}
  });
}
async function sampleCamera(source, start, duration) {
  const player=document.createElement('video');
  player.crossOrigin='anonymous';player.playsInline=true;player.muted=true;player.preload='auto';
  const sheet=document.createElement('canvas');
  sheet.width=1080;sheet.height=480;
  const ctx=sheet.getContext('2d');
  ctx.fillRect(0,0,sheet.width,sheet.height);
  try {
    const src=window.resolveBrowserVideo ? await window.resolveBrowserVideo(source) : source;
    await awaitVideoEvent(player,'loadeddata',()=>{player.src=src;player.load();});
    const length=Math.min(duration,player.duration-start);
    if(!Number.isFinite(length) || length<=0) throw new Error('This camera does not contain the episode time range.');
    const inset=Math.min(.08,length/4);
    const scale=Math.min(360/player.videoWidth,240/player.videoHeight);
    const width=Math.round(player.videoWidth*scale),height=Math.round(player.videoHeight*scale);
    for(const [i,f] of [0,.22,.45,.67,.85,1].entries()) {
      const t=start+inset+(length-2*inset)*f;
      await awaitVideoEvent(player,'seeked',()=>{player.currentTime=t;});
      ctx.drawImage(player,360*(i%3)+(360-width)/2,240*Math.floor(i/3)+(240-height)/2,width,height);
    }
    return sheet.toDataURL('image/jpeg',.8);
  } finally { player.removeAttribute('src');player.load(); }
}
async function judgeRecording(episode,task,status) {
  const sheets=[];
  for (const [i,view] of episode.views.slice(0,3).entries()) {
    status.textContent='Reading camera '+(i+1)+' of '+Math.min(3,episode.views.length)+'…';
    sheets.push(await sampleCamera(view,Number(episode.viewStarts?.[i]||0),episode.duration));
  }
  if(!sheets.length) throw new Error('This recording has no accessible camera video.');
  status.textContent='Scoring with the RoboSift project…';
  const response=await fetch('/api/episode-score',{
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({task,duration:episode.duration,sheets}),
    signal:AbortSignal.timeout(120000)
  });
  let result;
  try { result=await response.json(); }
  catch { throw new Error('Live scoring is unavailable on this host.'); }
  if (response.status === 401) $('score-signin').hidden=false;
  if (!response.ok) throw new Error(result.message || 'Live scoring is temporarily unavailable.');
  if(result.outcome==='unsupported') throw new Error('This task falls outside single-object placement. It remains unscored.');
  if(!['success','failure','unclear'].includes(result.outcome)) throw new Error('The model did not return a valid outcome.');
  for(const k of ['visibility','use','quality']) {
    if(!Number.isInteger(result[k]) || result[k]<0 || result[k]>100)throw new Error('The model returned an invalid metric.');
  }
  const assessment={task,liveAssessment:true,outcome:result.outcome};
  for(const k of ['reason','visibilityReason','useReason','qualityReason']) {
    if(typeof result[k]!=='string'||!result[k].trim())throw new Error('The model did not provide its evidence.');
    assessment[k]=result[k].slice(0,550);
  }
  for(const k of ['visibility','use','quality'])assessment[k]=result[k];
  if(Number.isInteger(episode.use) && episode.use>=0 && episode.use<=100 && episode.useReason) {
    assessment.use=episode.use;assessment.useReason=episode.useReason;
  }
  return Object.assign(assessment,labelScore(assessment));
}

let scoreTarget=null;
function canLaunchScore(ep,data) {
  return ep.label==='Unscored' && (ep.views.length || data.repo==='lerobot/droid_100')
    && !(ep.reason||'').startsWith('Outside the supported');
}
function openEpisodeScore() {
  if(activeJob){notify('Wait for the current analysis to finish.');return;}
  scoreTarget={data:report,episode:byId(currentId)};
  const ep=scoreTarget.episode;
  $('live-score-title').textContent='Score episode '+epId(ep.id);
  $('live-score-task').value=ep.task||'';
  $('live-score-task').readOnly=Boolean(ep.task && ep.task.trim());
  $('score-signin').hidden=true;
  $('live-score-status').textContent='';
  $('live-score').showModal();
}
function bindEpisodeScoring() {
  $('launch-episode-score').onclick=openEpisodeScore;
  $('pick-unscored').onclick=()=>{
    const candidates=all().filter(ep=>canLaunchScore(ep,report));
    const ep=candidates.find(ep=>ep.views.length && ep.task) || candidates.find(ep=>ep.task) || candidates[0];
    if(ep){openEpisode(ep.id);openEpisodeScore();}
  };
  $('live-score-form').onsubmit=async event=>{
    event.preventDefault();
    if(activeJob)return;
    const {data,episode}=scoreTarget;
    const task=$('live-score-task').value.trim();
    if(!task)return;
    const status=$('live-score-status');
    activeJob=true;
    $('live-score-submit').disabled=true;$('live-score-form').setAttribute('aria-busy','true');
    try {
      status.textContent='Opening the source recording…';
      if(!episode.views.length && data.repo==='lerobot/droid_100' && window.enrichDroidEpisode) {
        const enriched=await window.enrichDroidEpisode(episode);
        if(enriched?.views?.length)Object.assign(episode,enriched);
      }
      const result=await judgeRecording(episode,task,status);
      const persisted=saveLiveScore(data,episode,result);
      if(report===data){if(view==='episode'&&currentId===episode.id)showEpisode(episode.id);renderReport();}
      $('live-score').close();
      notify(persisted?'Episode assessment saved in this browser.':'Episode assessment ready for this session.');
    } catch(error) {
      status.textContent=error.name==='SecurityError'?'The video host restricted access to its frames. Import the dataset ZIP to score this recording.':error.message||'Scoring failed. Try again.';
      if(!$('live-score').open)notify(status.textContent);
    } finally {
      $('live-score-submit').disabled=false;$('live-score-form').removeAttribute('aria-busy');activeJob=false;
    }
  };
}
