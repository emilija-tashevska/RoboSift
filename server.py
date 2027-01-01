"""Local dataset importer and viewer. Start with the included Mac launcher."""
import argparse
import functools
import json
import os
import re
import secrets
import shutil
import zipfile
import subprocess
import threading
import time
import urllib.error
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import analyzer as core
import dataset_io
import live_scoring

jobs={}
lock=threading.Lock()
RUNTIME=Path(live_scoring.setting("RUNTIME",core.ROOT.parent.parent/"work/runtime"))

def model_ready():
    try: return core.request_json(core.MODEL_URL+"/health",timeout=2).get("status")=="ok"
    except (OSError,ValueError):return False

def scoring_health():
    try:
        provider = live_scoring.provider()
    except live_scoring.ScoringUnavailable as err:
        return {"scoring_provider":"unavailable", "scoring_available":False, "scoring_status":str(err)}
    try:
        if provider == "openai":
            live_scoring.check_ready()
            message = "Live scoring sends the task instructions and sampled camera frames to OpenAI."
        else:
            weights = RUNTIME / "Qwen3VL-4B-Instruct-Q4_K_M.gguf"
            projector = RUNTIME / "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"
            if not (weights.is_file() and projector.is_file() and any((RUNTIME/"llama").rglob("llama-server"))) and not model_ready():
                raise live_scoring.ScoringUnavailable("Install the local vision runtime to score new recordings.")
            message = "The local vision scorer processes the recordings on this computer."
        return {"scoring_provider":provider, "scoring_available":True, "scoring_status":message}
    except (live_scoring.ScoringUnavailable, OSError) as err:
        return {"scoring_provider":provider, "scoring_available":False, "scoring_status":str(err)}


def start_model():
    if model_ready():return None
    binaries=list((RUNTIME/"llama").rglob("llama-server"))
    model=RUNTIME/"Qwen3VL-4B-Instruct-Q4_K_M.gguf"
    projector=RUNTIME/"mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"
    if not binaries or not model.is_file() or not projector.is_file():
        raise ValueError("The local vision runtime is unavailable. The saved DROID report is ready to explore.")
    keyfile=Path(live_scoring.setting("KEYFILE",RUNTIME/"local-key"))
    if not keyfile.exists():
        with os.fdopen(os.open(keyfile,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w") as f:
            f.write(secrets.token_hex(24)+"\n")
    runner=subprocess.Popen([str(binaries[0]),"-m",str(model),"--mmproj",str(projector),"--host","127.0.0.1","--port","17994","--api-key-file",str(keyfile),"--no-webui","-c","8192","-np","1","-a","takecheck-vision"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            if model_ready():return runner
            if runner.poll() is not None:break
            time.sleep(.5)
        raise ValueError("The local vision model could not start.")
    except BaseException:
        runner.terminate();runner.wait();raise

def publish(key, **state):
    with lock: jobs[key].update(state)

def analyze_job(key, repo, upload=None):
    runner=None
    progress=lambda msg:publish(key,message=msg)
    try:
        if upload:
            rev, folder = upload
        else:
            try: rev=core.revision(repo)
            except (OSError, ValueError):
                if repo!=core.DEMO_REPO:raise ValueError("Could not read this public dataset. Check the link and connection.")
                rev=core.DEMO_REV
        ident=core.report_id(repo, rev)
        report_path=core.SITE/"reports"/ident/"report.json"
        cached=report_path.is_file()
        if not cached:
            if live_scoring.provider() == "openai":
                live_scoring.check_ready()
            progress("Inspecting the recording format…")
            if not upload:
                folder=core.fetch_dataset(repo,rev,progress)
            if live_scoring.provider() == "local":
                progress("Loading the local vision scorer…")
                runner=start_model()
            else:
                progress("Preparing frames for OpenAI scoring…")
            core.analyze(repo,rev,folder,progress)
        publish(key,status="done",message="Saved analysis loaded." if cached else "Analysis complete.",cached=cached,report=f"reports/{ident}/report.json")
    except urllib.error.HTTPError as e:
        publish(key,status="error",message=f"The data source or local scorer returned HTTP {e.code}. Check that the dataset is public and uses the supported format.")
    except Exception as e:
        publish(key,status="error",message=str(e)[:260] or "The import could not be completed.")
    finally:
        if runner:
            runner.terminate()
            try:runner.wait(timeout=15)
            except subprocess.TimeoutExpired:runner.kill()

def export_job(key, report, selection, destination, token):
    try:
        folder = dataset_io.build_subset(report, selection, lambda msg: publish(key, message=msg))
        download = "/api/exports/" + folder.name + ".zip"
        publish(key, download=download)
        hub_url = None
        if destination:
            publish(key, message="Uploading the selected recordings to a new private Hugging Face dataset…")
            hub_url = dataset_io.publish_subset(folder, destination, token)
        publish(key, status="done", message=f"{len(selection['rows'])} episodes exported.", url=hub_url)
    except Exception as err:
        message = str(err) if isinstance(err, ValueError) else "The export could not finish. Check the dataset, disk space and connection."
        publish(key, status="error", message=message[:300])


class Handler(SimpleHTTPRequestHandler):
    def json_reply(self,code,data):
        body=json.dumps(data).encode()
        self.send_response(code);self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)))
        self.end_headers();self.wfile.write(body)
    def local_host(self):
        host=self.headers.get("Host","")
        return host in (f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}")
    def local_origin(self):
        return "http://" + self.headers["Host"]
    def do_GET(self):
        if not self.local_host():return self.send_error(403)
        path=urlsplit(self.path).path
        if path=="/api/health":return self.json_reply(200,{"ready":True, **scoring_health()})
        match = re.fullmatch(r"/api/exports/([a-f0-9]{64})\.zip", path)
        if match:
            folder = core.CACHE / "exports" / match[1]
            file = folder / "robosift-training.zip"
            if not file.is_file():
                file = folder / "takecheck-training.zip"
            if not file.is_file():
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(file.stat().st_size))
            self.send_header("Content-Disposition", 'attachment; filename="robosift-training.zip"')
            self.end_headers()
            with file.open("rb") as stream:
                shutil.copyfileobj(stream, self.wfile)
            return
        if path.startswith("/api/jobs/"):
            with lock: job=dict(jobs.get(path.rsplit("/",1)[-1],{}))
            return self.json_reply(200 if job else 404,job or {"message":"Unknown analysis."})
        if not self.send_video_range(): super().do_GET()
    def send_video_range(self):
        # Browsers can only seek in a recording when the server returns the part they ask for.
        wanted = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", self.headers.get("Range", "").strip())
        file = Path(self.translate_path(self.path))
        if not wanted or not any(wanted.groups()) or file.suffix != ".mp4" or not file.is_file():
            return False
        size = file.stat().st_size
        first, last = wanted.groups()
        if first:
            start, end = int(first), min(int(last), size - 1) if last else size - 1
        else:
            start, end = max(0, size - int(last)), size - 1
        if first and last and int(last) < int(first):
            return False
        if start >= size:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        self.send_response(206)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        left = end - start + 1
        with file.open("rb") as stream:
            stream.seek(start)
            try:
                while left:
                    chunk = stream.read(min(left, 65536))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True  # The browser moved to another part of the recording.
        return True
    def do_POST(self):
        if not self.local_host():return self.send_error(403)
        origin=self.headers.get("Origin")
        if origin and origin!=self.local_origin():return self.send_error(403)
        if self.path not in ("/api/upload", "/api/analyze", "/api/export", "/api/episode-score"):
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            kind = self.headers.get_content_type()
            if self.path == "/api/episode-score":
                if origin != self.local_origin() or kind != "application/json" or not 0 < size <= 2_000_000:
                    return self.json_reply(400, {"message": "Invalid scoring request."})
                data = json.loads(self.rfile.read(size))
                task, sheets = data["task"], data["sheets"]
                if (not isinstance(task, str) or not task.strip() or len(task) > 400
                        or not isinstance(sheets, list) or len(sheets) != 3
                        or not all(isinstance(s, str) and re.fullmatch(r"data:image/jpeg;base64,/9j/[A-Za-z0-9+/]+=*", s) for s in sheets)):
                    raise ValueError("Provide the placement and three camera samples.")
                rubric = json.loads((Path(__file__).parent / "hosting/rubric.json").read_text())
                content = [{"type": "text", "text": rubric}, {"type": "text", "text": json.dumps({"task": task})}]
                content.extend({"type": "image_url", "image_url": {"url": sheet, "detail": "high"}} for sheet in sheets)
                try:
                    result = live_scoring.assess(content, live_scoring.MAX_OUTPUT_TOKENS)
                except live_scoring.ScoringUnavailable as exc:
                    return self.json_reply(503, {"message": str(exc)})
                return self.json_reply(200, result)
            if self.path == "/api/upload":
                if kind != "application/zip" or not 0 < size <= core.MAX_BYTES:
                    raise ValueError("Select a LeRobot dataset ZIP of up to 2 GB.")
                repo = "upload"
            else:
                if kind != "application/json" or not 0 < size <= 200000:
                    raise ValueError("Expected a valid dataset request.")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Invalid request.")
                if self.path == "/api/analyze":
                    repo = core.parse_repo(data["url"])
                else:
                    report, selection = dataset_io.export_selection(data)
                    destination = data.get("destination", "")
                    if destination:
                        destination = core.parse_repo(destination)
                        if destination == report["repo"]:
                            raise ValueError("Choose a new dataset name to preserve the original.")
                    token = data.get("token", "")
                    if not isinstance(token, str) or len(token) > 512:
                        raise ValueError("Invalid access token.")
                    repo = "export"
            with lock:
                for existing, job in jobs.items():
                    if job["status"] == "running":
                        if self.path == "/api/analyze" and job["repo"] == repo:
                            return self.json_reply(202, {"job": existing})
                        return self.json_reply(409, {"message": "A job is already running. Try again once it finishes."})
                if len(jobs) >= 64:
                    jobs.pop(next(iter(jobs)))
                key = secrets.token_hex(10)
                jobs[key] = {"status":"running", "repo":repo, "message":"Preparing the dataset…"}
            if self.path == "/api/upload":
                try:
                    upload = dataset_io.read_upload(self.rfile, size)
                except Exception:
                    publish(key, status="error", message="Could not read the uploaded dataset.")
                    raise
                target, args = analyze_job, (key, "local:" + upload[0][:12], upload)
            elif self.path == "/api/analyze":
                target, args = analyze_job, (key, repo)
            else:
                target, args = export_job, (key, report, selection, destination, token)
            threading.Thread(target=target, args=args, daemon=True).start()
            return self.json_reply(202, {"job":key})
        except (ValueError, TypeError, AttributeError, KeyError, OSError, RuntimeError, zipfile.BadZipFile) as err:
            message = str(err) if isinstance(err, ValueError) else "Check the file contains a supported LeRobot dataset."
            return self.json_reply(400, {"message": message[:240]})
    def list_directory(self,path):return self.send_error(404)

if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--port",type=int,default=8765);args.add_argument("--open",action="store_true")
    opt=args.parse_args()
    url=f"http://127.0.0.1:{opt.port}/"
    try:
        app=ThreadingHTTPServer(("127.0.0.1",opt.port),functools.partial(Handler,directory=str(core.SITE)))
    except OSError:
        if opt.open:
            try:
                if core.request_json(url+"api/health").get("ready"):webbrowser.open(url);raise SystemExit()
            except (ValueError,OSError):pass
        raise
    print("RoboSift is ready at "+url,flush=True)
    if opt.open:threading.Timer(.3,lambda:webbrowser.open(url)).start()
    app.serve_forever()
