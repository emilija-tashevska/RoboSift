'use strict';
const localService = document.documentElement.dataset.hosting !== 'static'
  && location.protocol === 'http:' && ['localhost','127.0.0.1'].includes(location.hostname);
const trigger = document.querySelector('.analyze-trigger');
const selectedForTraining = () => all().filter(r => ['Good','Excellent'].includes(r.label)).length;
async function request(url, options) {
  const res = await fetch(url, options);
  let body;
  try { body = await res.json(); }
  catch { throw new Error('Open Start Takecheck to use the local analysis service.'); }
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
function showExport() {
  if (!activeJob) { $('export-links').replaceChildren(); $('export-status').textContent=''; }
  $('export-summary').textContent = selectedForTraining()+' Good and Excellent episodes will be included with their original actions, arm movements and camera recordings. Your saved corrections count toward the selection.';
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
  const status=$('export-status');$('start-export').disabled=true;$('export-links').replaceChildren();
  status.textContent='Preparing your training selection…';
  try {
    const {job}=await post('/api/export',{report:report.id,corrections:overrides,destination,token});
    await follow(job,status,exportLinks);
  } catch (error) { status.textContent=error.message; }
  finally { $('start-export').disabled=false; }
}
function setModes() {
  const zip=$('source-kind').value==='zip', hub=$('export-kind').value==='hub', auto=$('auto-export').checked;
  $('link-fields').hidden=zip;$('dataset-url').required=!zip;
  $('zip-fields').hidden=!zip;$('dataset-zip').required=zip;
  $('hub-fields').hidden=!hub;$('export-repo').required=hub;
  $('auto-destination').hidden=!auto;$('auto-repo').required=auto;
}
if (!localService) {
  trigger.textContent='Browse episodes ↓';trigger.onclick=()=>$('library').scrollIntoView();
  $('import').remove();$('training-export').remove();$('dataset-export').remove();
} else {
  for (const id of ['source-kind','export-kind','auto-export']) $(id).onchange=setModes;
  setModes();
  $('use-example').onclick=()=>{$('dataset-url').value='https://huggingface.co/datasets/lerobot/droid_100';};
  trigger.onclick=()=>$('import').showModal();
  $('dataset-export').onclick=showExport;
  $('training-form').onsubmit=async e=>{
    e.preventDefault();
    if(activeJob){$('export-status').textContent='Wait for the current job to finish.';return;}
    const hub=$('export-kind').value==='hub', token=$('export-token').value.trim();
    $('export-token').value='';activeJob=true;
    try {await runExport(hub?$('export-repo').value.trim():'',hub?token:'');} finally {activeJob=false;}
  };
  $('import-form').onsubmit=async e=>{
    e.preventDefault();
    if(activeJob){$('import-status').textContent='Wait for the current job to finish.';return;}
    activeJob=true;$('import-submit').disabled=true;
    const status=$('import-status'),zip=$('source-kind').value==='zip',auto=$('auto-export').checked;
    const destination=$('auto-repo').value.trim(),token=auto?$('auto-token').value.trim():'';
    $('auto-token').value='';
    try {
      status.textContent=zip?'Reading your dataset ZIP…':'Opening the source dataset…';
      const file=$('dataset-zip').files[0];
      if (zip && (!file || file.size>2000000000)) throw new Error('Choose a ZIP up to 2 GB.');
      const job=zip?await request('/api/upload',{method:'POST',headers:{'Content-Type':'application/zip'},body:file}):await post('/api/analyze',{url:$('dataset-url').value.trim()});
      const state=await follow(job.job,status);
      loadReport(await request(state.report));
      history.replaceState(null,'','#report='+report.id);$('import').close();
      $('dataset-zip').value='';notify(state.cached?'Loaded the saved assessment.':'Analysis complete.');
      if(auto){
        $('export-kind').value='hub';setModes();$('export-repo').value=destination;
        showExport();await runExport(destination,token);
      }
    }catch(error){status.textContent=error.message;}
    finally{activeJob=false;$('import-submit').disabled=false;}
  };
  $('import').addEventListener('close',()=>{ $('auto-token').value=''; });
  $('training-export').addEventListener('close',()=>{ $('export-token').value=''; });
  if(location.hash==='#import') trigger.click();
  const savedReport=location.hash.match(/^#report=([a-f0-9]{16})$/);
  if(savedReport) request('reports/'+savedReport[1]+'/report.json')
    .then(loadReport).catch(()=>notify('That local report is unavailable. Showing DROID-100.'));

}
