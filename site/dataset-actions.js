'use strict';
const canConnect = document.documentElement.dataset.hosting !== 'static'
  && ['http:', 'https:'].includes(location.protocol);
let service = null, exporting = false;
const canExportTraining = () => !!service?.ready && !report.browserImported;
const trigger = document.querySelector('.analyze-trigger');
async function request(url, options) {
  const res = await fetch(url, options);
  let body;
  try { body = await res.json(); }
  catch { throw new Error('The scoring service is unavailable. You can still open the sample report.'); }
  if (!res.ok) throw new Error(body.message || 'The request could not finish.');
  return body;
}
function post(url, data) {
  return request(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
}
async function follow(job, status, onUpdate) {
  for (;;) {
    const state = await request('/api/jobs/'+job);
    status.textContent=state.message;
    if (onUpdate) onUpdate(state);
    if (state.status === 'done') return state;
    if (state.status === 'error') throw new Error(state.message);
    await new Promise(resolve=>setTimeout(resolve,800));
  }
}
function showExport(choice = '') {
  if (!activeJob) { $('export-links').replaceChildren(); $('export-status').textContent=''; }
  if (!exporting) fillExportChoices(choice);
  $('training-export').showModal();
}
function exportLinks(state) {
  const area=$('export-links');
  area.replaceChildren();
  for (const [url,title] of [[state.download,'Download training ZIP ↓'],[state.url,'Open Hugging Face dataset ↗']]) {
    if (!url) continue;
    const link=el('a',title);link.href=url;
    if (url===state.url) { link.target='_blank';link.rel='noreferrer'; }
    area.append(link);
  }
}
async function runExport(destination, token) {
  const choice=$('export-choice').value;
  const status=$('export-status');exporting=true;renderExportSummary();$('export-links').replaceChildren();
  status.textContent='Preparing your training selection…';
  try {
    const liveScores = Object.fromEntries(report.episodes.filter(ep=>ep.liveAssessment).map(ep=>[ep.id,
      Object.fromEntries(['outcome','visibility','use','quality'].map(key=>[key,ep[key]]))]));
    const item = Collections.find(collectionList, choice);
    if (choice && !item) throw new Error('That collection was deleted. Choose another one.');
    // Notes stay in this browser. The export records decisions and reasons only.
    const corrections = Object.fromEntries(Object.entries(overrides).map(([id,{outcome,visibility,use,quality}])=>[id,{outcome,visibility,use,quality}]));
    const decisions = Object.fromEntries(Object.entries(reviewLog.decisions).map(([id,{status,reason}])=>[id,{status,reason}]));
    const {job}=await post('/api/export',{report:report.id,corrections,live_scores:liveScores,decisions,
      ...(item && {collection:{name:item.name,episodes:item.episodes}}),destination,token});
    await follow(job,status,exportLinks);
  } catch (error) { status.textContent=error.message; }
  finally { exporting=false;renderExportSummary();refreshExport(); }
}
const selectedSource = () => document.querySelector('input[name="source-kind"]:checked').value;
function setModes() {
  const kind=selectedSource();
  const sample=kind==='sample', zip=kind==='zip', hub=$('export-kind').value==='hub';
  const hasScorer = service?.ready && service.scoring_available !== false;
  const auto=hasScorer && !sample && $('auto-export').checked;

  $('link-fields').hidden=kind!=='hub';$('dataset-url').required=kind==='hub'; $('dataset-url').disabled=kind!=='hub';
  $('zip-fields').hidden=!zip;$('dataset-zip').required=zip;
  $('hub-fields').hidden=!hub;$('export-repo').required=hub;
  $('auto-export-line').hidden=sample || !hasScorer;$('auto-destination').hidden=!auto;$('auto-repo').required=auto;
  $('provider-notice').hidden=sample || !hasScorer;
  $('provider-notice').textContent=service?.scoring_provider==='openai'
    ? 'Live scoring sends task instructions and sampled camera frames to OpenAI. Usage counts toward the owner’s spending limit.'
    : 'The vision model scores these recordings on the computer running the app.';
}
function syncExportButton() {
  $('dataset-export').hidden = !canExportTraining();
}
async function connectService() {
  if (canConnect) {
    try { service=await request('/api/health'); } catch { service=null; }
  }
  syncExportButton();
  setModes();
}
const demo = window.TAKECHECK_DEMO;
const rated = demo.episodes.filter(e=>Number.isFinite(e.score)).length;
const review = demo.episodes.filter(e=>e.label==='Review').length;
$('sample-info').textContent=demo.episodes.length+' episodes · '+rated+' scored · '+review+' for review';
$('dataset-export').hidden=true;
for (const control of [...document.querySelectorAll('[name="source-kind"]'), $('export-kind'), $('auto-export')]) control.onchange=()=>{
  $('import-status').textContent='';
  setModes();
};
setModes();
connectService();

trigger.onclick=()=>{
  $('import-status').textContent='';
  $('import').showModal();
  document.querySelector('input[name="source-kind"]:checked').focus();
};
$('dataset-export').onclick=()=>showExport(filters.collection);
$('training-form').onsubmit=async e=>{
  e.preventDefault();
  if(activeJob){$('export-status').textContent='Wait for the current job to finish.';return;}
  const hub=$('export-kind').value==='hub', token=$('export-token').value.trim();
  $('export-token').value='';activeJob=true;
  try {await runExport(hub?$('export-repo').value.trim():'',hub?token:'');} finally {activeJob=false;}
};
function presentAnalysis(data, message) {
  loadReport(data);
  showExplore();
  writeRoute(false, null);
  syncExportButton();
  $('import').close();
  const title = $('dataset-title');
  title.focus({preventScroll:true});
  title.scrollIntoView({block:'start', behavior:'instant'});
  notify(message);
}
function setAnalysisBusy(busy) {
  $('dataset-picker').hidden = busy;
  $('analysis-screen').hidden = !busy;
  $('import').setAttribute('aria-labelledby',busy ? 'analysis-name' : 'analysis-heading');
  if (busy) $('analysis-screen').focus();
  if (!busy && $('import').open) $('import-submit').focus();
  $('analysis-options').disabled = busy;
  $('import-submit').disabled = busy;
  $('import-submit').setAttribute('aria-busy', String(busy));
}
$('import-form').onsubmit = async e => {
  e.preventDefault();
  const status = $('import-status');
  if (activeJob) {
    if (!$('import-submit').disabled) status.textContent = 'Wait for the current job to finish.';
    return;
  }
  const kind = selectedSource();
  const sourceName = kind === 'sample' ? 'DROID-100' : kind === 'zip' ? $('dataset-zip').files[0]?.name : $('dataset-url').value.trim().split('/').filter(Boolean).pop();
  $('analysis-name').textContent = 'Analyzing ' + sourceName;
  const progress = $('analysis-progress');
  progress.textContent = kind === 'sample' ? 'Reading the included episode assessments…' : 'Opening the dataset…';
  status.textContent = '';
  activeJob = true;
  setAnalysisBusy(true);
  try {
    if (kind === 'sample') {
      await new Promise(resolve => setTimeout(resolve, 1100));
      progress.textContent = 'Preparing camera views and scores for the workspace…';
      await new Promise(resolve => setTimeout(resolve, 1400));
      presentAnalysis(demo, 'DROID-100 is ready.');
      return;
    }
    if (!service?.ready || service.scoring_available === false) {
      const input = kind === 'zip' ? $('dataset-zip').files[0] : $('dataset-url').value.trim();
      const result = await importBrowserDataset(kind, input, message => { progress.textContent = message; });
      result.browserImported = true;
      presentAnalysis(result, 'Dataset ready. Select an unscored recording to score it.');
      $('dataset-zip').value = '';
      return;
    }

    const auto = $('auto-export').checked;
    const destination = $('auto-repo').value.trim();
    const token = auto ? $('auto-token').value.trim() : '';
    $('auto-token').value = '';
    let job;
    if (kind === 'zip') {
      const file = $('dataset-zip').files[0];
      if (!file || file.size > 2000000000) throw new Error('Choose a ZIP up to 2 GB.');
      progress.textContent = 'Uploading and checking your dataset ZIP…';
      job = await request('/api/upload', {method:'POST', headers:{'Content-Type':'application/zip'}, body:file});
    } else {
      progress.textContent = 'Opening the Hugging Face dataset…';
      job = await post('/api/analyze', {url:$('dataset-url').value.trim()});
    }
    const state = await follow(job.job, progress);
    const result = await request(state.report);
    presentAnalysis(result, state.cached ? 'Loaded the saved assessment.' : 'Analysis complete.');
    $('dataset-zip').value = '';
    if (auto) {
      $('export-kind').value = 'hub';
      setModes();
      $('export-repo').value = destination;
      showExport();
      await runExport(destination, token);
    }
  } catch (error) {
    status.textContent = error.message;
    if (!$('import').open) notify(error.message);
  } finally {
    activeJob = false;
    setAnalysisBusy(false);
  }
};
$('import').addEventListener('close',()=>{ $('auto-token').value=''; });
$('training-export').addEventListener('close',()=>{ $('export-token').value=''; });
$('import').addEventListener('cancel', event => { if (activeJob) event.preventDefault(); });
if(location.hash==='#import') trigger.click();
const savedReport=location.hash.match(/(?:^#|&)report=([a-f0-9]{16})(?:&|$)/);
if(savedReport) {
  const unavailable=()=>{notify('That report is unavailable. Showing DROID-100.');showExplore();writeRoute();};
  if(!canConnect) unavailable();
  else request('reports/'+savedReport[1]+'/report.json').then(data=>{loadReport(data);applyRoute();}).catch(unavailable);
}
