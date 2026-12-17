// The build embeds the rubric and public asset index before this module.
const json = (body, status = 200) => Response.json(body, {status, headers:{'Cache-Control':'no-store'}});
async function score(request, env) {
  const origin = new URL(request.url).origin;
  if(request.headers.get('Origin') !== origin) return json({message:'Open the scoring workspace to continue.'},403);
  if (!request.headers.get('oai-authenticated-user-id'))
    return json({message:'Sign in to RoboSift to score a recording.'},401);
  if (!env.OPENAI_API_KEY) return json({message:'Live scoring is waiting for the RoboSift project connection.'},503);
  const maxBytes=2_000_000;
  if (!request.headers.get('content-type')?.startsWith('application/json') || Number(request.headers.get('content-length')) > maxBytes)
    return json({message:'Invalid score request.'},400);
  let data;
  try {
    const reader=request.body.getReader(), parts=[];
    let n=0;
    for (;;) {
      const {done,value}=await reader.read();
      if(done) break;
      n+=value.length;
      if(n>maxBytes) { await reader.cancel(); return json({message:'The camera samples are too large.'},413); }
      parts.push(value);
    }
    data=JSON.parse(await new Blob(parts).text());
  } catch { return json({message:'Invalid score request.'},400); }
  const {task,sheets,duration}=data || {};
  if (typeof task!=='string' || !task.trim() || task.length>400 || !Number.isFinite(duration) || duration<=0 ||
      !Array.isArray(sheets) || sheets.length!==3 || !sheets.every(s=>typeof s==='string' && /^data:image\/jpeg;base64,\/9j\/[A-Za-z0-9+/]+=*$/.test(s)))
    return json({message:'Supply a placement and three sampled camera views.'},400);
  try {
    const result=await fetch('https://api.openai.com/v1/chat/completions',{
      method:'POST',redirect:'error',headers:{Authorization:'Bearer '+env.OPENAI_API_KEY,'Content-Type':'application/json'},
      body:JSON.stringify({model:'gpt-4o-mini-2024-07-18',store:false,temperature:0,max_completion_tokens:450,
        response_format:{type:'json_object'},messages:[{role:'system',content:RUBRIC},
        {role:'user',content:[{type:'text',text:JSON.stringify({task,durationSeconds:duration})},
          ...sheets.map(url=>({type:'image_url',image_url:{url,detail:'high'}}))]}]})
    });
    if (!result.ok) return json({message:'The project scoring service returned HTTP '+result.status+'. Check project billing and model access.'},502);
    const choice=(await result.json()).choices?.[0];
    if(choice?.finish_reason!=='stop') throw Error();
    return json(JSON.parse(choice.message.content));
  } catch {return json({message:'The scoring service could not complete this assessment.'},502);}
}
export default {async fetch(request,env) {
  const path=new URL(request.url).pathname;
  if (path==='/api/episode-score' && request.method==='POST') return score(request,env);
  if (!['GET','HEAD'].includes(request.method)) return new Response(null,{status:405});
  const asset=ASSETS[path==='/' ? '/index.html' : path];
  if (!Array.isArray(asset)) return new Response(null,{status:404});
  const [type,bytes]=asset;
  if (bytes===null) {
    // Serve only published demo clips from the pinned public RoboSift revision.
    const headers={};
    if(request.headers.has('Range')) headers.Range=request.headers.get('Range');
    const upstream=await fetch(MEDIA_BASE+path,{headers,method:request.method});
    const out=new Headers({'Content-Type':'video/mp4','Accept-Ranges':'bytes'});
    for(const name of ['content-length','content-range','etag']) if(upstream.headers.has(name)) out.set(name,upstream.headers.get(name));
    return new Response(upstream.body,{status:upstream.status,headers:out});
  }
  return new Response(request.method==='HEAD'?null:Uint8Array.from(atob(bytes),c=>c.charCodeAt(0)),{headers:{'Content-Type':type}});
}};
