"""Local dataset importer and viewer. Start with the included Mac launcher."""
import argparse
import functools
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.error
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import analyzer as core

jobs={}
lock=threading.Lock()
RUNTIME=Path(os.environ.get("TAKECHECK_RUNTIME",core.ROOT.parent.parent/"work/runtime"))

def model_ready():
    try: return core.request_json(core.MODEL_URL+"/health",timeout=2).get("status")=="ok"
    except (OSError,ValueError):return False

def start_model():
    if model_ready():return None
    binaries=list((RUNTIME/"llama").rglob("llama-server"))
    model=RUNTIME/"Qwen3VL-4B-Instruct-Q4_K_M.gguf"
    projector=RUNTIME/"mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"
    if not binaries or not model.is_file() or not projector.is_file():
        raise ValueError("The local vision runtime is unavailable. The saved DROID report is ready to explore.")
    keyfile=Path(os.environ.get("TAKECHECK_KEYFILE",RUNTIME/"local-key"))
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

def analyze_job(key, repo):
    runner=None
    progress=lambda msg:publish(key,message=msg)
    try:
        try: rev=core.revision(repo)
        except (OSError, ValueError):
            if repo!=core.DEMO_REPO:raise ValueError("Could not read this public dataset. Check the link and connection.")
            rev=core.DEMO_REV
        ident=core.hashlib.sha256((repo+rev+core.VERSION).encode()).hexdigest()[:16]
        report_path=core.SITE/"reports"/ident/"report.json"
        cached=report_path.is_file()
        if not cached:
            progress("Inspecting the recording format…")
            folder=core.fetch_dataset(repo,rev,progress)
            progress("Loading the local vision scorer…")
            runner=start_model()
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

class Handler(SimpleHTTPRequestHandler):
    def json_reply(self,code,data):
        body=json.dumps(data).encode()
        self.send_response(code);self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)))
        self.end_headers();self.wfile.write(body)
    def local_host(self):
        host=self.headers.get("Host","")
        return host in (f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}")
    def do_GET(self):
        if not self.local_host():return self.send_error(403)
        path=urlsplit(self.path).path
        if path=="/api/health":return self.json_reply(200,{"ready":True})
        if path.startswith("/api/jobs/"):
            with lock: job=dict(jobs.get(path.rsplit("/",1)[-1],{}))
            return self.json_reply(200 if job else 404,job or {"message":"Unknown analysis."})
        super().do_GET()
    def do_POST(self):
        if not self.local_host():return self.send_error(403)
        origin=self.headers.get("Origin")
        if origin and origin!="http://"+self.headers["Host"]:return self.send_error(403)
        if self.path!="/api/analyze":return self.send_error(404)
        if self.headers.get_content_type()!="application/json":return self.json_reply(415,{"message":"A JSON dataset link is required."})
        try:
            size=int(self.headers.get("Content-Length",0))
            if not 0<size<=4096:raise ValueError("The dataset link is too long.")
            repo=core.parse_repo(json.loads(self.rfile.read(size))["url"])
        except (ValueError,TypeError,KeyError,AttributeError):
            return self.json_reply(400,{"message":"Paste a Hugging Face dataset URL in the form https://huggingface.co/datasets/owner/name."})
        with lock:
            active=next((k for k,v in jobs.items() if v["status"]=="running"),None)
            if active:
                if jobs[active]["repo"]==repo:return self.json_reply(202,{"job":active})
                return self.json_reply(409,{"message":"An analysis is running. Try again once it finishes."})
            if len(jobs)>64:jobs.pop(next(iter(jobs)))
            key=secrets.token_hex(10)
            jobs[key]={"status":"running","repo":repo,"message":"Resolving the dataset revision…"}
        threading.Thread(target=analyze_job,args=(key,repo),daemon=True).start()
        self.json_reply(202,{"job":key})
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
    print("Takecheck is ready at "+url,flush=True)
    if opt.open:threading.Timer(.3,lambda:webbrowser.open(url)).start()
    app.serve_forever()
