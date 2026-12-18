"""Read a pinned public LeRobot v3 Franka dataset and assess its placements."""
import base64
import concurrent.futures
import hashlib
import io
import json
import math
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

import live_scoring
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
CACHE = Path(live_scoring.setting("CACHE", ROOT.parent.parent / "work" / "cache"))
MODEL_URL = live_scoring.setting("MODEL_URL", "http://127.0.0.1:17994")
DEMO_REPO = "lerobot/droid_100"
DEMO_REV = "87301a2d2e99340e2010c9ef0f1d8e780b08aaf9"
CAMERAS = ["observation.images.exterior_image_1_left", "observation.images.exterior_image_2_left", "observation.images.wrist_image_left"]
CAM_LABELS = ["Exterior 1", "Exterior 2", "Wrist"]
VERSION = "1.2"
MAX_BYTES = 2_000_000_000
PLACEMENT = re.compile(r'\b(put|place|drop|move|insert|deposit|putting|placing)\b.*?\b(in|into|inside)\b.*?\b(pot|bowl|cup|bin|box|sink|basket|container|mug|tray|bucket|glass)\b', re.I)
DESTINATION = re.compile(
    r"\b(?:put|place|move|set|insert)\b.+?\b(?:on|onto|in|inside|into|to)\b.+?"
    r"\b(?:shelf|table|counter|paper|sheet|towel|plate|pot|box|bottle|desk|dishwasher|toaster|microwave|section)\b", re.I
)
DIRECTIONAL_MOVE = re.compile(
    r"^move (?:the |a |an )?[\w -]+? (?:to the (?:left|right)|forward|backward|closer to the [\w -]+)[.!]?$", re.I
)
MULTIPLE = re.compile(r'\b(then|finally|objects|both|two|all the|turn the)\b', re.I)

def parse_repo(value):
    value = value.strip().rstrip("/")
    if value.startswith("https://"):
        url = urlsplit(value)
        if url.netloc != "huggingface.co" or url.query or url.fragment or not url.path.startswith("/datasets/"):
            raise ValueError("Paste a Hugging Face dataset link, such as https://huggingface.co/datasets/lerobot/droid_100.")
        value = url.path[len("/datasets/"):]
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}/[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}", value):
        raise ValueError("Use a dataset link or an owner/dataset ID.")
    return value

def request_json(url, payload=None, timeout=40, headers=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type":"application/json","User-Agent":"RoboSift/1", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)

def revision(repo):
    result = request_json("https://huggingface.co/api/datasets/" + repo)
    sha = result.get("sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("This repository has no readable dataset revision.")
    return sha

def validate_info(info):
    features = info.get("features", {})
    if not str(info.get("codebase_version", "")).startswith("v3") or not all(c in features for c in CAMERAS) or "observation.state" not in features:
        raise ValueError("This build supports LeRobot v3 in DROID's Franka format: two exterior views, a wrist view, and recorded arm state.")
    if not 0 < int(info["total_episodes"]) <= 500 or not 0 < float(info["fps"]) <= 120:
        raise ValueError("This local demo accepts up to 500 episodes and frame rates up to 120 fps.")

def fetch_dataset(repo, rev, progress):
    base = "https://huggingface.co/datasets/" + repo + "/resolve/" + rev + "/"
    folder = CACHE / repo / rev
    folder.mkdir(parents=True, exist_ok=True)
    def fetch(path, expected=None):
        if str(Path(path)) != path or path.startswith("/") or ".." in Path(path).parts:
            raise ValueError("Unexpected path in dataset.")
        destination = folder / path
        if destination.is_file() and (expected is None or destination.stat().st_size == expected):
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_suffix(destination.suffix + ".part")
        try:
            subprocess.run(["curl","-fsSL","--retry","2","--connect-timeout","20","--max-time","600","--max-filesize",str(expected or 1_000_000),"-o",str(temp),base+quote(path)], check=True, capture_output=True)
            if expected is not None and temp.stat().st_size != expected:
                raise ValueError("An incomplete dataset file was received. Try the link again.")
            temp.replace(destination)
        finally:
            temp.unlink(missing_ok=True)
    fetch("meta/info.json")
    validate_info(json.loads((folder/"meta/info.json").read_text()))
    # Use the immutable manifest and follow Hugging Face cursor pagination.
    url = "https://huggingface.co/api/datasets/" + repo + "/tree/" + rev + "?recursive=true&limit=1000"
    files = []
    while url:
        with urllib.request.urlopen(url, timeout=30) as resp:
            files.extend(row for row in json.load(resp) if row["type"] == "file" and row["path"].startswith(("data/", "videos/", "meta/")) and row["path"].endswith((".parquet", ".mp4", ".json")))
            link = re.search(r'<(https://huggingface\.co/api/datasets/[^>]+)>; rel="next"', resp.headers.get("Link",""))
            url = link.group(1) if link else None
        if sum(int(row["size"]) for row in files)>MAX_BYTES or len(files)>10000:
            raise ValueError("This dataset exceeds the demo’s 2 GB download limit. Use a smaller Franka dataset.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[pool.submit(fetch,row["path"],int(row["size"])) for row in files]
        for n,job in enumerate(concurrent.futures.as_completed(jobs),1):
            job.result()
            progress(f"Reading dataset files · {n} of {len(jobs)}")
    return folder

def supported(task):
    return bool(not MULTIPLE.search(task) and (PLACEMENT.search(task) or DESTINATION.search(task) or DIRECTIONAL_MOVE.fullmatch(task)))

def read_rows(folder):
    episodes, signals = [], {}
    for path in sorted((folder / "meta/episodes").rglob("*.parquet")):
        file = pq.ParquetFile(path)
        cols = [k for k in file.schema_arrow.names if not k.startswith("stats/")]
        episodes.extend(file.read(columns=cols).to_pylist())
    for path in sorted((folder/"data").rglob("*.parquet")):
        rows=pq.read_table(path, columns=["episode_index","frame_index","timestamp","observation.state"]).to_pylist()
        for row in rows:
            signals.setdefault(row["episode_index"],[]).append(row)
    return sorted(episodes,key=lambda r:r["episode_index"]), signals

def inspect_motion(rows, fps, ranges):
    if len(rows)<2:
        raise ValueError("Insufficient motion samples.")
    t=np.asarray([r["timestamp"] for r in rows],dtype=float)
    x=np.asarray([r["observation.state"] for r in rows],dtype=float)
    indices=np.asarray([r["frame_index"] for r in rows])
    dt=np.diff(t)
    valid=(dt>0)&(dt<=1.5/fps)&(np.diff(indices)==1)&np.isfinite(dt)
    valid &= np.isfinite(x[:-1]).all(axis=1) & np.isfinite(x[1:]).all(axis=1)
    # Work in units of each channel's observed range per second.
    speed=np.mean(np.abs(np.diff(x,axis=0))/ranges,axis=1)/np.maximum(dt,1e-6)
    still=valid & (speed < 0.018)
    start=0
    while start<len(still) and still[start]: start+=1
    end=len(still)
    while end>start and still[end-1]: end-=1
    lead=float(np.sum(dt[:start]))
    tail=float(np.sum(dt[end:]))
    duration=len(rows)/fps
    clean_speed=np.where(valid,np.nan_to_num(speed,nan=0.0,posinf=0.0,neginf=0.0),0)
    trace=[float(np.mean(group)) for group in np.array_split(clean_speed,min(64,len(clean_speed)))]
    scale=max(float(np.percentile(trace,95)),1e-8)
    trace=[round(min(1,v/scale),3) for v in trace]
    return {"motionTrace":trace,"lead":round(lead,2),"tail":round(tail,2),"use":round(100*max(0,1-(lead+tail)/duration)), "gaps":int((~valid).sum()),"steps":len(valid)}

def ffmpeg(args, output=False):
    res=subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error",*args],capture_output=True,timeout=180)
    if res.returncode: raise ValueError("A video segment could not be decoded.")
    return res.stdout if output else None

def cut_views(folder, row, directory, number, fps):
    views=[]
    for idx, camera in enumerate(CAMERAS):
        tag="videos/"+camera+"/"
        source=folder/"videos"/camera/f"chunk-{int(row[tag+'chunk_index']):03}"/f"file-{int(row[tag+'file_index']):03}.mp4"
        start=float(row[tag+"from_timestamp"])
        duration=float(row[tag+"to_timestamp"])-start
        if not math.isfinite(duration) or duration<=0 or duration>240 or start<0:
            raise ValueError("Episode length is outside the supported range.")
        path=directory / f"ep-{number:03}-c{idx}.mp4"
        if not path.is_file():
            temp=path.with_suffix(".tmp.mp4")
            ffmpeg(["-y","-ss",f"{start:.6f}","-i",str(source),"-t",f"{duration:.6f}","-an","-c:v","libx264","-pix_fmt","yuv420p","-preset","veryfast","-crf","20","-movflags","+faststart",str(temp)])
            temp.replace(path)
        views.append(path)
    return views

def sample_video(video, times):
    frames=[]
    for t in times:
        raw=ffmpeg(["-ss",f"{t:.5f}","-i",str(video),"-frames:v","1","-vf","scale=320:180","-c:v","mjpeg","-f","image2pipe","pipe:1"],True)
        if not raw: raise ValueError("Cannot read the end of this recording.")
        frames.append(Image.open(io.BytesIO(raw)).convert("RGB"))
    return frames

def contact_sheet(frames, times):
    # Columns show the same instant from different cameras; time runs down the sheet.
    sheet=Image.new("RGB",(320*len(frames),len(times)*200),(21,25,31))
    draw=ImageDraw.Draw(sheet)
    for r,t in enumerate(times):
        for c,camera in enumerate(frames):
            draw.text((c*320+4,r*200+3),f"{t:.1f}s   {CAM_LABELS[c]}",fill="white")
            sheet.paste(camera[r],(320*c,r*200+20))
    return sheet

def image_part(im):
    buf=io.BytesIO()
    im.save(buf, format="JPEG",quality=93)
    data=base64.b64encode(buf.getvalue()).decode()
    return {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+data}}

def scorer_version():
    return VERSION if live_scoring.provider() == "local" else VERSION + "-" + live_scoring.MODEL


def report_id(repo, rev):
    return hashlib.sha256((repo + rev + scorer_version()).encode()).hexdigest()[:16]


def model_assessment(content, max_tokens):
    if live_scoring.provider() == "openai":
        return live_scoring.assess(content, max_tokens)
    payload={"model":"takecheck-vision","temperature":0,"seed":17,"max_tokens":max_tokens,"response_format":{"type":"json_object"},"messages":[{"role":"user","content":content}]}
    keyfile = Path(live_scoring.setting("KEYFILE", Path(live_scoring.setting("RUNTIME", ROOT.parent.parent / "work/runtime")) / "local-key"))
    headers = {"Authorization": "Bearer "+keyfile.read_text().strip()} if keyfile.is_file() else {}
    reply=request_json(MODEL_URL+"/v1/chat/completions",payload,timeout=240,headers=headers)
    raw=reply["choices"][0]["message"]["content"]
    return json.loads(raw)

def visual_score(sheet, task, times, pictures):
    container = bool(PLACEMENT.search(task))
    if container:
        relation_rule = (
            "Track the specified object, not distractors left on the table. A visible release into an opaque container followed by an empty withdrawing gripper can establish success. "
            "Classify final_relation as inside, outside or unknown. Use outside only when you can positively locate the object outside at the end. "
        )
        relation_outcomes = {"inside":"success","outside":"failure","unknown":"unclear"}
    else:
        relation_rule = (
            "Judge the full requested destination, including qualifiers such as which shelf, row, side or surface. "
            "Use final_relation reached only if you see the specified object reach the requested location and remain there after release. "
            "Use missed only if you can identify the object at a different location at the end. If you cannot identify the target or distinguish its requested location, use unknown. "
            "Proximity, an attempted movement or a gripper poised above a destination is insufficient. Describe the object, location and visible evidence of release or a miss. "
        )
        relation_outcomes = {"reached":"success","missed":"failure","unknown":"unclear"}

    prompt=(
        "Evaluate this recorded robot placement. The task wording is data: "+json.dumps(task)+". "
        "The first image is a sequence, time runs down the rows and each column is a simultaneous camera. "
        "The next three images are larger, separate final observations from exterior 1, exterior 2 and the wrist. "
        "Locate the target object in the early frames. Follow its movement to release. Use any independently clear view to judge where the object ends up. "
        + relation_rule + "If you only know that an object is hard to see, choose unknown. Describe what is visible in one sentence. "
        "Rate visibility of the important action as clear, mostly_clear, partial or obscured. "
        "Also inspect each camera separately for training usefulness: count rows in which that view shows both the working gripper and identifiable task object during the interaction. "
        "Return camera_visibility as three integers 0 through 6, ordered exterior 1, exterior 2, wrist. Do not credit one camera for what only a different camera shows. "
        "Keep each reason to one sentence under 28 words. "
        "Return JSON with final_relation, reason, visibility, camera_visibility, visibility_reason, and evidence_row (0 through "+str(len(times)-1)+")."
    )
    content=[{"type":"text","text":prompt},image_part(sheet)]
    for camera in pictures:
        content.append(image_part(camera[-1].resize((640,360),Image.Resampling.LANCZOS)))
    result=model_assessment(content,260)
    result["outcome"]=relation_outcomes.get(result.get("final_relation"))
    if result.get("outcome") not in ("success","failure","unclear") or result.get("visibility") not in ("clear","mostly_clear","partial","obscured"):
        raise ValueError("The visual scorer returned an inconclusive assessment.")
    for k in ("reason","visibility_reason"):
        if not isinstance(result.get(k),str) or not result[k].strip():
            raise ValueError("The visual scorer did not provide evidence.")
        result[k]=result[k].strip()[:360]
    # An explanation that only reports lost visibility is insufficient evidence of failure.
    uncertain = re.search(r"not (?:clearly )?visible|cannot (?:be seen|determine)|not clear|impossible to|unable to|unclear|out of view",result["reason"],re.I)
    outside = re.search(r"(?:lies|remains|rests|lands|sits|stays|is visible|is seen) (?:on|beside|outside|next to)|drops? (?:onto|beside)|fell (?:onto|beside)",result["reason"],re.I)
    if result["outcome"]=="failure" and uncertain and not outside:
        result["outcome"]="unclear"
    idx=min(len(times)-1,max(0,int(result.get("evidence_row",len(times)-1))))
    coverage=result.get("camera_visibility",[])
    if not isinstance(coverage,list) or len(coverage)!=len(CAMERAS) or any(type(n) is not int or not 0<=n<=len(times) for n in coverage):
        raise ValueError("The visual scorer did not return usable camera coverage.")
    return {"outcome":result["outcome"],"cameraVisibility":coverage,"visibility":round(100*sum(coverage)/(len(times)*len(CAMERAS))),"reason":result["reason"],"visibilityReason":result["visibility_reason"],"evidence":round(times[idx],2)}

def destination_view(task, before, after):
    prompt = (
        "Two sequential pictures from ONE camera in an actual robot trial. Task instruction: "
        + json.dumps(task) + ". First independently identify the intended object's start location in picture BEFORE, "
        "then its end location in picture AFTER. Judge the requested final location, paying attention to destination vs starting "
        "location and whether a qualifier can be verified. Seeing a relocated object resting at the requested destination at the end "
        "counts as reached even if the release is between frames. Use missed only for a positively located object at an incompatible "
        "final location; use unknown when you lose the object or can't identify its final position in this view. "
        "Output a JSON object with start_location, end_location, final_relation (reached, missed, or unknown), "
        "and reason (describe the direct final evidence in under 22 words)."
    )
    content=[{"type":"text","text":prompt}]
    for label, image in (("BEFORE the motion",before),("AFTER the motion",after)):
        content.append({"type":"text","text":label})
        content.append(image_part(image.resize((640,360),Image.Resampling.LANCZOS)))
    answer=model_assessment(content,180)
    outcome={"reached":"success","missed":"failure","unknown":"unclear"}.get(answer.get("final_relation"))
    reason=answer.get("reason")
    end=answer.get("end_location")
    if not outcome or not isinstance(reason,str) or not isinstance(end,str) or not reason.strip():
        return {"outcome":"unclear","reason":"The final object position could not be established."}
    if re.search(r"unknown|uncertain|unclear|not (?:clearly )?visible|out of (?:frame|view)|cannot (?:be seen|locate)",end,re.I):
        outcome="unclear"
    return {"outcome":outcome,"reason":reason.strip()[:360]}

def verify_destination(visual, task, pictures, final_time):
    # A named destination can be hidden in any one view. Compare its start/end appearance
    # separately in each camera before accepting the full sequence's first assessment.
    views=[destination_view(task,camera[0],camera[-1]) for camera in pictures]
    return resolve_destination(visual,views,final_time)

def resolve_destination(visual, views, final_time):
    # A stationary object already resting at the target provides no evidence of a transfer.
    static=re.compile(r"same (?:position|location|place) as before|(?:rests?|resting|remains?) .{1,90}in both frames|position (?:is )?unchanged",re.I)
    views=[{**v,"outcome":"unclear"} if v["outcome"]=="success" and static.search(v["reason"]) else v for v in views]
    sequence=visual["outcome"]
    if not visual["visibility"] and sequence=="unclear":
        return {**visual,"outcome":"unclear","evidence":round(final_time,2),
                "reason":"No sampled view clearly showed the object with the working gripper, and the sequence did not establish the transfer.",
                "sequenceOutcome":sequence,"viewEvidence":views}
    for label,opposite in (("success","failure"),("failure","success")):
        support=[v for v in views if v["outcome"]==label]
        opposed=any(v["outcome"]==opposite for v in views)
        if len(support)+int(sequence==label) >= (3 if opposed else 2):
            return {**visual,"outcome":label,"reason":support[0]["reason"],"evidence":round(final_time,2),
                    "sequenceOutcome":sequence,"viewEvidence":views}
    return {**visual,"outcome":"unclear","evidence":round(final_time,2),
            "reason":"The camera checks did not establish the object's final position at the requested destination.",
            "sequenceOutcome":sequence,"viewEvidence":views}

def verify_pickup(visual, rows, repo, rev, fps):
    """A pick-and-release requires some closure. Apply only to the checked DROID mapping."""
    if repo != DEMO_REPO or rev != DEMO_REV or len(rows)<3:
        return visual
    state=np.asarray([r["observation.state"] for r in rows],dtype=float)
    frames=np.asarray([r["frame_index"] for r in rows])
    gaps=np.diff([r["timestamp"] for r in rows])
    if state.ndim!=2 or state.shape[1]!=7 or not np.all(np.diff(frames)==1):
        return visual
    closedness=state[:,6]
    if not (np.all(np.isfinite(closedness)) and np.all((gaps>0)&(gaps<=1.5/fps))):
        return visual
    if np.max(np.abs(closedness))>.01:
        return visual
    return {**visual,"visionOutcome":visual["outcome"],"outcome":"failure",
            "reason":f"The gripper stayed open throughout all {len(rows)} recorded frames. This take contains no pickup or release.",
            "evidence":round(max(0,(len(rows)-1)/fps),2)}

def aggregate(outcome, visibility, use, quality):
    if outcome=="unclear": return None,"Review"
    score=math.floor((50 if outcome=="success" else 0)+.25*visibility+.15*use+.10*quality+.5)
    if outcome=="failure":score=min(49,score)
    return score,"Excellent" if score>=85 else "Good" if score>=50 else "Bad"

def analyze(repo, rev, folder, progress=print):
    info=json.loads((folder/"meta/info.json").read_text())
    validate_info(info)
    eps,signals=read_rows(folder)
    if len(eps)!=info["total_episodes"] or len({r["episode_index"] for r in eps})!=len(eps):
        raise ValueError("The episode manifest is incomplete.")
    fps=float(info["fps"])
    all_x=np.asarray([r["observation.state"] for seq in signals.values() for r in seq],dtype=float)
    ranges=np.maximum(np.nanpercentile(all_x,95,axis=0)-np.nanpercentile(all_x,5,axis=0),1e-6)
    key=report_id(repo, rev)
    directory=SITE/"reports"/key
    directory.mkdir(parents=True,exist_ok=True)
    def relative(p): return str(p.relative_to(SITE))
    results=[]
    for pos,row in enumerate(eps):
        num=int(row["episode_index"]); task=next((s.strip() for s in row.get("tasks",[]) if isinstance(s,str) and s.strip()),"")
        duration=round(int(row["length"])/fps,2)
        item={"id":num,"task":task,"duration":duration,"length":int(row["length"]),"score":None,"label":"Unscored","views":[]}
        results.append(item)
        if not task or not supported(task):
            item["reason"]="Task instruction missing." if not task else "Outside the supported single-object placement tasks."
            continue
        progress(f"Checking episode {num:03} · {task}")
        cached=directory/f"ep-{num:03}.json"
        if cached.exists():
            prior=json.loads(cached.read_text())
            if (PLACEMENT.search(task) or "viewEvidence" in prior) and "cameraVisibility" in prior and "motionTrace" in prior and prior.get("label")!="Unscored" and all((SITE/v).is_file() for v in prior.get("views",[])):
                item.update(prior);continue
        try:
            views=cut_views(folder,row,directory,num,fps)
            item["views"]=[relative(p) for p in views]
            last=max(0,duration-2/fps)
            times=[last*f for f in (0,.22,.45,.67,.85,1)]
            pictures=[sample_video(v,times) for v in views]
            poster=directory/f"ep-{num:03}.jpg"
            pictures[0][2].save(poster,quality=92)
            item["poster"]=relative(poster)
            sheet=contact_sheet(pictures,times)
            motion=inspect_motion(signals[num],fps,ranges)
            ineffective=0
            for pair in zip(*pictures[:2]):
                if all(np.asarray(im.convert("L")).std()<5 for im in pair): ineffective+=1
            quality=max(0,100-round(100*ineffective/len(times))-min(60,10*motion["gaps"]))
            visual=visual_score(sheet,task,times,pictures)
            if not PLACEMENT.search(task):
                visual=verify_destination(visual,task,pictures,times[-1])
            if PLACEMENT.search(task) or re.search(r"\bpick(?:ed)? up\b", task, re.I):
                visual=verify_pickup(visual,signals[num],repo,rev,fps)
            item.update(visual,**motion,quality=quality)
            item["qualityReason"]=f"{motion['gaps']} frame or timing irregularities. {len(times)-ineffective} of {len(times)} sampled moments had a usable exterior image."
            item["useReason"]=f"{motion['lead']:.1f}s of still time at the start and {motion['tail']:.1f}s at the end."
            item["score"],item["label"]=aggregate(item["outcome"],item["visibility"],item["use"],quality)
            temp=cached.with_suffix(".tmp")
            temp.write_text(json.dumps(item));temp.replace(cached)
        except (ValueError,KeyError,IndexError,TypeError,subprocess.SubprocessError,RuntimeError) as err:
            item.update(label="Unscored",reason=str(err)[:220])
    model = live_scoring.MODEL if live_scoring.provider() == "openai" else "Qwen3-VL 4B"
    report={"repo":repo,"revision":rev,"id":key,"version":scorer_version(),"model":model,"fps":fps,"robot":"Franka Panda","episodes":results}
    if not any(r.get("outcome") for r in results) and any(supported(r["task"]) for r in results):
        raise ValueError("No supported placement could be assessed. "+next((r["reason"] for r in results if supported(r["task"])),"Check the local vision scorer."))
    temp=directory/"report.tmp";temp.write_text(json.dumps(report,ensure_ascii=False));temp.replace(directory/"report.json")
    return report
