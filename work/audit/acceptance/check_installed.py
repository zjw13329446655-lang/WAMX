"""Supplemental hosted Windows verification, using the 0.9.14 installer received from run 52519824402.

Use python 3.11 -B check_installed.py --repo CHECKOUT --packages FOUR_FILE_DIR --out OUTPUT.
The optional --installed directory must be a verified test install under RUNNER_TEMP.
No product code, installed resources, release receipts, or user data are changed.
"""
import argparse
import array
from contextlib import closing, contextmanager
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import traceback
import uuid

HEAD = "1ee4de087afff27b0103e8d40abfb3a14258eda7"
VERSION = "0.9.14"
ORIGINAL_RUN = 52519824402
FILES = {
    "WAMX_0.9.14_x64-setup.exe": (1661891381,"6bf624481a38d95e069368efc7af3ac24b8d5f54ca0d6b79cdd2b18144e86385"),
    "wamx-program-0.9.14.zip": (168249341,"5404b040e3d4e004942cf27972de2facca7e6fc870109a3f31a98474140fbb0c"),
    "BUILD-INFO.json": (412,"f735d3912c75570f153ed8974bfaa5e118365cb37ade3cae27057820fbe46458"),
    "SHA256SUMS.txt": (267,"c6badad04420f4c8b4db381ccd6cc8ba70779bfe89d981ff7635f8bbf943fcba"),
}
LOGICAL = ("windows:B07","windows:persist","windows:test-license")

def require(ok, message):
    if not ok:
        raise AssertionError(message)

def sha(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def save(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")

def launch_env(data):
    env = {k:v for k,v in os.environ.items() if not k.startswith(
        ("QCMIX_", "WAMX_", "GITHUB_", "ACTIONS_", "GH_", "PYTHON", "FONTCONFIG_", "WEBVIEW2_"))}
    env.update(WAMX_UPDATE_DISABLE="1", WAMX_SKIP_SINGLE_INSTANCE="1", WAMX_JY_SESSION="",
               QCMIX_LIBRARY_DIR=str(data/"library"), QCMIX_DATA_ROOT=str(data), WAMX_DATA_ROOT=str(data),
               QCMIX_OUTPUT_DIR=str(data/"output"), HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="127.0.0.1,localhost",
               WEBVIEW2_USER_DATA_FOLDER=str(data/"wv2"), WAMX_FRAMELESS="1")
    return env

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

def api(port, path, body=None, method=None):
    with closing(http.client.HTTPConnection("127.0.0.1",port,timeout=25)) as conn:
        conn.request(method or ("POST" if body is not None else "GET"), "/api/"+path,
                     json.dumps(body).encode() if body is not None else None, {"Content-Type":"application/json"})
        resp = conn.getresponse()
        content = resp.read()
        require(resp.status == 200, "HTTP error " + path + " " + str(resp.status) + " " + content.decode(errors="replace")[:350])
        obj = json.loads(content)
        require(obj["ok"] is True, "API failed " + path)
        return obj["data"]

def identity(port, data):
    info = api(port,"version")
    require(info["version"] == VERSION and info["build_commit"] == HEAD
            and info["build_id"] == VERSION+"+"+HEAD[:12], "unrelated server")
    require(Path(api(port,"library/info")["root"]).resolve() == (data/"library").resolve(), "wrong library")
    return info["build_id"]

@contextmanager
def packaged_service(installed, data, out):
    port = free_port()
    exe = installed/"server"/("wamx-server.exe" if os.name=="nt" else "wamx-server")
    env = dict(launch_env(data), WAMX_SIDECAR="1", QCMIX_PORT=str(port), QCMIX_PROJECT_ROOT=str(installed))
    with (out/"service.log").open("xb") as log, subprocess.Popen(
            [exe], cwd=installed, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT) as child:
        try:
            deadline = time.monotonic()+100
            while time.monotonic() < deadline:
                require(child.poll() is None, "installed service did not start")
                try:
                    if api(port,"health")["ready"]:
                        break
                except (OSError,http.client.HTTPException):
                    pass
                time.sleep(.2)
            else:
                raise TimeoutError("server ready")
            identity(port,data)
            yield port
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=10)
    with socket.socket() as s:
        s.settimeout(2)
        require(s.connect_ex(("127.0.0.1",port)) != 0,"installed service still listening after exit")

def decode(movie, ffmpeg, ffprobe):
    """Decode the whole output, compare every sampled frame and four independent PCM frequency windows."""
    stream_info = json.loads(subprocess.check_output(
        [ffprobe, "-v","error","-show_entries","stream=codec_type,width,height:format=duration","-of","json",movie],
        timeout=40))
    vid, = (s for s in stream_info["streams"] if s["codec_type"]=="video")
    require(sum(s["codec_type"]=="audio" for s in stream_info["streams"])==1 and
            vid["width"]*16==vid["height"]*9 and abs(float(stream_info["format"]["duration"])-4) < .2,
            "expected one 9:16 picture stream and one audio stream, four seconds")
    prefix = [ffmpeg,"-nostdin","-v","error","-xerror","-i",movie]
    raw = subprocess.check_output(prefix+["-map","0:v:0","-vf","fps=25,scale=1:1:flags=area,format=rgb24",
                                         "-f","rawvideo","-"],timeout=75)
    require(len(raw)%3 == 0 and 98<=len(raw)//3<=103, "incomplete decoded video")
    frames = [list(raw[i:i+3]) for i in range(0,len(raw),3)]
    classes = []
    for r,g,b in frames:
        require(max(r,g)>165 and abs(r-g)>120 and b<60, "unexpected picture content")
        classes.append("red" if r>g else "green")
    cut = classes.index("green")
    require(48<=cut<=52 and classes == ["red"]*cut+["green"]*(len(classes)-cut),
            "swapped source or cut position")
    pcm = array.array("h")
    pcm.frombytes(subprocess.check_output(prefix+["-map","0:a:0","-ac","1","-af","aresample=16000:async=1:first_pts=0,asetpts=N/SR/TB","-f","s16le","-"],timeout=75))
    require(3.8 < len(pcm)/16000 < 4.2, "incomplete decoded audio")
    probes = []
    for t, expected in ((.25,1200),(1.25,1200),(2.25,1600),(3.25,1600)):
        window = pcm[int(t*16000):int((t+.4)*16000)]
        def amplitude(hz):
            step = 2*math.pi*hz/16000
            cosine = sum(x*math.cos(step*i) for i,x in enumerate(window))
            sine = sum(x*math.sin(step*i) for i,x in enumerate(window))
            return round(math.hypot(cosine,sine)/len(window),3)
        expected_amp, other = amplitude(expected), amplitude(2800-expected)
        require(len(window)==6400 and expected_amp>100 and expected_amp>other*8,"sound position or signal missing")
        probes.append(dict(start=t,seconds=.4,expected_hz=expected,amplitude=expected_amp,other_amplitude=other))
    return dict(probe=stream_info, frame_rate_sampled=25, frames_rgb=frames, first_green_sec=cut/25,
                pcm_duration=len(pcm)/16000, sound=probes)

def render(installed, data, out):
    ff = installed/"tools"/"ffmpeg"/("win-amd64" if os.name=="nt" else "darwin-arm64")
    ffmpeg = ff/("ffmpeg.exe" if os.name=="nt" else "ffmpeg")
    ffprobe = ff/("ffprobe.exe" if os.name=="nt" else "ffprobe")
    inputs = data/"inputs"
    inputs.mkdir()
    sources=[]
    for filename,color,hz in [("red.mp4","0xff0000",1200),("green.mp4","0x00ff00",1600)]:
        path = inputs/filename
        subprocess.run([ffmpeg,"-nostdin","-v","error","-f","lavfi","-i",f"color={color}:s=360x640:r=25:d=2",
                        "-f","lavfi","-i",f"sine=frequency={hz}:duration=2:sample_rate=48000",
                        "-map","0:v","-map","1:a","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",path],
                       timeout=90,check=True)
        sources.append(dict(file=filename,rgb=color,hz=hz,sha256=sha(path)))
    with packaged_service(installed,data,out) as port:
        def call(*args): return api(port,*args)
        def poll(path,busy):
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                state=call(path)
                if not busy(state):
                    return state
                time.sleep(.25)
            raise TimeoutError(path)
        require(call("media")["total"] == 0,"expected an empty test library")
        call("scan",dict(dir=str(inputs),kind="clip"))
        scan=poll("scan/status",lambda s:s["running"])
        require(scan["added"] == 2 and not scan.get("errors"),"two isolated clips required")
        media=call("media")["items"]
        require(len(media)==2 and all(m["rating"]==0 and m["status"]=="ok" for m in media),"unexpected imported data")
        fw=call("frameworks",dict(name="Windows 色彩定位"))["id"]
        for source in sources:
            m, = (m for m in media if Path(m["abs_path"]).resolve() == (inputs/source["file"]).resolve())
            mid=m["id"]
            sid=call(f"frameworks/{fw}/slots",dict(name=source["file"]))["id"]
            call(f"slots/{sid}/candidates",dict(media_ids=[mid]))
            slot, = (s for s in call(f"frameworks/{fw}")["slots"] if s["id"]==sid)
            cand, = slot["candidates"]
            require(cand["media_id"]==mid,"candidate identity changed")
            call("candidates/"+str(cand["id"]),{"letter":"a"},"PATCH")
            source.update(media_id=mid,slot_id=sid,candidate_id=cand["id"],name=m["name"])
        item=dict(framework_id=fw,count=1,group_scope="a",ratios=["9:16"])
        body={"items":[item]}
        preview = call("tasks/preview",body)
        segments = preview["rows"][0]["preview"][0]["segments"]
        require([s["media_id"] for s in segments]==[s["media_id"] for s in sources],"preview order")
        item.update(preview["items"][0])
        require(item["plan_digest"],"preflight digest")
        tid=call("tasks",body)["id"]
        job=poll(f"tasks/{tid}",lambda s:s["status"] not in {"done","cancelled","interrupted","partial","error"})
        require(job["status"]=="done" and job["done"]==1,"packaged render "+str(job.get("log",""))[-240:])
        row, = call(f"tasks/{tid}/results")
        require([s["media_id"] for s in row["segments"]]==[s["media_id"] for s in sources],"actual segment order")
        movie=Path(row["abs_path"]).resolve(strict=True)
        require(movie.is_relative_to((data/"output").resolve()), "output escaped temporary data")
        checked=decode(movie,ffmpeg,ffprobe)
        copied=out/"B07.mp4"
        shutil.copyfile(movie,copied)
        require(sha(copied)==sha(movie) and all(sha(inputs/s["file"])==s["sha256"] for s in sources),"asset digest")
        return dict(inputs=sources,task_id=tid,plan_digest=item["plan_digest"],sha256=sha(copied),
                    segments=[{k:s[k] for k in ("media_id","timeline_start","timeline_end")} for s in row["segments"]],
                    decoded=checked, ffmpeg_sha256=sha(ffmpeg), ffprobe_sha256=sha(ffprobe))

def sql_check(data, sources, after):
    db = data/"library"/"library.db"
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory=sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok","SQLite integrity")
        rows = [dict(r) for r in db.execute("SELECT id,name,rating FROM media ORDER BY id")]
    require(rows==sorted([dict(id=s["media_id"],name=s["name"],rating=5 if after and i==0 else 0)
                          for i,s in enumerate(sources)],key=lambda m:m["id"]),"SQLite changed or not persisted")
    return rows

# Exercise the shipped UI on the test page only. The bridge is the existing local license fixture
# used in verify_license_ui.py. No IPC license override, global time change, or altered product files.
WEB = r"""
(() => {
  const {pass, target, report, nonce} = window.__wamxSupplement;
  const proof = {pass, nonce, origin: location.origin, events: [], patches: [],
                 activation: [], statusCalls: 0, metaCalls: 0};
  const one = (s) => document.querySelector(s);
  const text = (s) => one(s)?.textContent.trim() || "";
  const visible = (s) => !!one(s)?.getClientRects().length;
  const require = (ok, what) => { if(!ok) throw Error(what); };
  const wait = async (what, predicate, ms=20000) => {
    const end = Date.now()+ms;
    while(!predicate()) {
      if(Date.now()>end) throw Error("Timed out: "+what);
      await new Promise(r => setTimeout(r,50));
    }
  };
  const good = "ABCDE-FGHJK-MNPQR-STVWX";
  const bad = "AAAAA-AAAAA-AAAAA-AAAAA";
  window.__WAMX_LICENSE_FAKE__ = {
    meta() {
      proof.metaCalls++;
      return {device_name:"Windows test fixture", last_code:null, trial_days:1, checks_online:false};
    },
    status() {
      proof.statusCalls++;
      if(pass === 1) {
        proof.start = Math.floor(Date.now()/1000);
        proof.expires = proof.start+20;
        return {status:"trial", ends_at:proof.expires};
      }
      return {status:"unlicensed",reason:"trial_ended"};
    },
    activate(code) {
      const valid = code === good;
      proof.activation.push(valid ? "local_valid" : code===bad ? "local_invalid" : "unexpected");
      return valid ? {ok:true, seats:3, offline_until: Math.floor(Date.now()/1000)+3600}
                   : {ok:false, failure:"invalid_code"};
    },
  };
  const origFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const response = await origFetch(...args);
    if (args[1]?.method==="PATCH" && String(args[0]).startsWith("/api/media/")) {
      proof.patches.push([String(args[0]),JSON.parse(args[1].body).rating,response.status]);
    }
    return response;
  };
  const rows = () => Array.from(document.querySelectorAll(".media-collection .card")).map(el => {
    const star=el.querySelector(".lib-star");
    return {id:Number(el.dataset.id),name:el.querySelector(".name").textContent.trim(),
            rating:star?.getAttribute("aria-pressed")==="true" && star.textContent.trim()==="★" ? 5 :
                   star?.getAttribute("aria-pressed")==="false" && star.textContent.trim()==="☆" ? 0 : -1};
  }).sort((a,b)=>a.id-b.id);
  const stars = async () => {
    await wait("library",()=>document.querySelectorAll(".media-collection .card").length===2);
    const list = one('.lib-switch [aria-label="列表视图"]');
    require(list, "list control");
    if(list.getAttribute("aria-pressed")!=="true") list.click();
    await wait("star buttons",()=>document.querySelectorAll(".media-collection .lib-star").length===2);
    proof.before = rows();
    if(pass===1) {
      require(proof.before.every(r=>r.rating===0),"fresh ratings");
      const star = one('.media-collection [data-id="'+target+'"] .lib-star');
      require(star && star.getClientRects().length,"visible star");
      star.click();
      await wait("star UI + committed PATCH",()=>proof.patches.length===1 && rows().some(m=>m.id===target && m.rating===5));
    }
    proof.after = rows();
    require(proof.after.length===2 && proof.after.some(r=>r.id===target) &&
      proof.after.every(r=>r.rating===(r.id===target ? 5 : 0)),"target and control ratings");
    const media = (await (await origFetch("/api/media")).json()).data.items;
    proof.api = media.map(({id,name,rating})=>({id,name,rating})).sort((a,b)=>a.id-b.id);
    require(JSON.stringify(proof.after)===JSON.stringify(proof.api),"WebView2/API mismatch");
  };
  const enter = async () => {
    await wait("workbench",()=>visible(".app-shell") && !one(".license-gate"));
    if(visible(".onboard-start")) one(".onboard-start").click();
    await wait("onboarding dismissed",()=>!one(".onboard-start") && !one(".app-shell").inert);
  };
  const activate = async () => {
    await wait("startup expiry",()=>visible(".license-gate .license-card") &&
      text(".license-title")==="试用已结束" && text(".license-err").includes("试用期已结束"));
    require(!one(".app-shell") && one(".license-err").classList.contains("warn"),"expiry must block workbench");
    proof.events.push("expired_startup_gate");
    const input = one(".license-code"), button = one(".license-submit");
    const type = (s) => {
      input.value=s;
      input.dispatchEvent(new Event("input",{bubbles:true}));
    };
    require(button.disabled,"empty code allowed");
    type("invalid");
    await wait("incomplete disabled",()=>button.disabled && input.value.includes("-"));
    type(bad);
    await wait("invalid code submit",()=>!button.disabled);
    button.click();
    await wait("invalid code rejection",()=>text(".license-err").includes("激活码无效"));
    require(!one(".app-shell") && one(".license-gate"),"invalid code opened app");
    proof.events.push("invalid_rejected");
    type(good.toLowerCase());
    await wait("formatted test code",()=>input.value===good && !button.disabled);
    button.click();
    await wait("local activation success",()=>text(".license-done").includes("3 个席位"));
    await enter();
    require(text(".access-license")==="已激活" && !one(".trial-pill"),"activation did not transition");
    proof.events.push("activation_success");
  };
  window.addEventListener("load", async () => {
    try {
      require(typeof window.__TAURI__?.core?.invoke==="function","missing Tauri IPC");
      require(new URLSearchParams(location.search).get("shell")==="tauri","desktop shell only");
      require(window.WAMX_License.bridge().mode==="fake","wrong license bridge");
      proof.version = (await (await origFetch("/api/version")).json()).data.build_id;
      proof.library = (await (await origFetch("/api/library/info")).json()).data.root;
      await wait("splash",()=>!visible("#splash"),35000);
      if(pass===1) {
        await enter();
        await wait("trial pill",()=>one(".trial-pill.warn") && text(".trial-pill").includes("剩不到 1 小时"));
        require(!one(".license-gate") && Math.floor(Date.now()/1000)<proof.expires,"trial failed");
        proof.events.push("trial_entered");
        await stars();
        await wait("real timer expiry",()=>one(".trial-pill.ended") &&
          text(".trial-pill").includes("试用已结束"),75000);
        proof.expired = Math.floor(Date.now()/1000);
        require(proof.expired>=proof.expires && !one(".license-gate") && visible(".app-shell"),"runtime expiry disrupted app");
        one(".access-license").click();
        await wait("expired modal",()=>visible(".license-modal") && text(".license-title")==="试用已结束");
        one(".license-close").click();
        await wait("closed modal",()=>!one(".license-modal") && !one(".app-shell").inert);
        proof.events.push("trial_expired_no_interrupt");
      } else {
        await activate();
        await stars();
      }
      proof.ok = true;
    } catch(e) {
      proof.error=String(e).slice(0,250);
    }
    try {
      await origFetch(report,{method:"POST",body:JSON.stringify(proof)});
    } finally {
      await window.__TAURI__.core.invoke("quit_app");
    }
  }, {once:true});
})();
"""

def instrument(resources, cfg):
    static = resources/"web"/"static"
    with (static/"win-supplement.js").open("x", encoding="utf-8") as f:
        f.write("window.__wamxSupplement="+json.dumps(cfg)+";\n"+WEB)
    page = resources/"web"/"index.html"
    marker = b'<script src="/static/theme.js">'
    html=page.read_bytes()
    require(html.count(marker)==1,"test page fixture position")
    page.write_bytes(html.replace(marker,b'<script src="/static/win-supplement.js"></script>'+marker))

def check_web(proof, cfg, origin, data, sources):
    require(proof.get("ok") is True and "error" not in proof, "WebView2 " + proof.get("error","no completion"))
    require(proof["pass"]==cfg["pass"] and proof["origin"]==origin and proof["nonce"]==cfg["nonce"]
            and proof["version"]==VERSION+"+"+HEAD[:12] and Path(proof["library"]).resolve()==(data/"library").resolve(),
            "unrelated page receipt")
    require(proof["statusCalls"]==1 and proof["metaCalls"]==1,"expected one license check on each startup")
    if cfg["pass"]==1:
        require(proof["activation"]==[] and proof["events"]==["trial_entered","trial_expired_no_interrupt"]
                and proof["expires"]==proof["start"]+20 and proof["expired"]>=proof["expires"], "trial timing")
        require(proof["patches"]==[[f"/api/media/{cfg['target']}",5,200]],"expected exactly one successful UI rating PATCH")
        before=sorted([dict(id=s["media_id"],name=s["name"],rating=0) for s in sources],key=lambda x:x["id"])
        require(before==proof["before"],"wrong initial view")
    else:
        require(proof["events"]==["expired_startup_gate","invalid_rejected","activation_success"] and
                proof["activation"]==["local_invalid","local_valid"],"license transitions")
        require(not proof["patches"] and proof["before"]==proof["after"],"reopen must not rewrite ratings")
    rows=sql_check(data,sources,True)
    require(rows==proof["after"]==proof["api"],"SQLite/API/UI mismatch")
    return rows

def webview(w, installed, data, out, sources, stage, port):
    resources=data/f"fixture{stage}"
    resources.mkdir()
    for folder in ("server","tools","models"):
        shutil.copytree(installed/folder, resources/folder, copy_function=os.link)
    shutil.copytree(installed/"web", resources/"web")
    env=dict(launch_env(data),WAMX_RESOURCE_ROOT=str(resources),WAMX_PORT=str(port))
    origin=f"http://127.0.0.1:{port}"
    endpoint, receipts, callback=w.receipt_server(origin)
    cfg={"pass":stage,"report":callback,"nonce":uuid.uuid4().hex,"target":sources[0]["media_id"]}
    instrument(resources,cfg)
    require(all(sha(resources/"web/static"/f)==sha(installed/"web/static"/f)
                for f in ("app.js","library.js","license.js")), "altered product JS")
    with endpoint, subprocess.Popen([installed/"WAMX.exe"],cwd=installed,env=env) as child:
        try:
            deadline=time.monotonic()+210
            while not receipts:
                require(child.poll() is None and time.monotonic()<deadline, "missing WebView2 fixture output")
                endpoint.handle_request()
            proof,=receipts
            save(out/f"web-stage-{stage}.json",proof)
            require(child.wait(timeout=45)==0, "WebView2 did not close cleanly")
            w.check_port_closed(env)
            rows=check_web(proof,cfg,origin,data,sources)
            print("WebView2",stage,child.pid,proof["events"],rows,flush=True)
            return dict(pid=child.pid,port=port,exit_code=child.returncode,port_closed=True,sqlite=rows,
                        webview=proof,observer_sha256=sha(resources/"web/static/win-supplement.js"))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=12)
            time.sleep(5)

def packages(folder):
    require(folder.is_dir() and not folder.is_symlink(),"missing package directory")
    for name,(size,digest) in FILES.items():
        file=folder/name
        require(file.is_file() and not file.is_symlink() and file.stat().st_size==size and sha(file)==digest,
                "expected official artifact " + name)
    info=json.loads((folder/"BUILD-INFO.json").read_bytes())
    require(info["build_commit"]==HEAD and info["version"]==VERSION and info["build_platform"]=="windows-amd64"
            and info["dirty"] is False,"package mismatch")
    return folder/"WAMX_0.9.14_x64-setup.exe",folder/"wamx-program-0.9.14.zip"

def source(repo):
    actual=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
    require(actual==HEAD, "must use original product checkout " + HEAD)
    tracked=["work/audit/verify_windows_update.py","tools/release_cache.py","backend/qcmix"]
    subprocess.run(["git","-C",str(repo),"diff","--exit-code","--quiet",HEAD,"--",*tracked],check=True)
    script=repo/tracked[0]
    require(hashlib.sha256(script.read_bytes().replace(b"\r\n",b"\n")).hexdigest()==
            "d77af890c4ca68948430a9b3fc6eb4e85a7252b6363a60222e901a1263cd13bb","wrong installation helper")
    sys.path.insert(0,str(script.parent))
    import verify_windows_update as w
    require(w.ROOT==repo and w.VERSION==VERSION and Path(w.__file__).resolve()==script, "unexpected audit helper")
    return w

def perform(args,out,record):
    w=source(args.repo.resolve(strict=True))
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    setup,bundle=packages(args.packages.resolve(strict=True))
    record["verified_packages"]={k:dict(size=v[0],sha256=v[1]) for k,v in FILES.items()}
    with w.install_scratch(runner) as temporary:
        if args.installed:
            installed=args.installed.resolve(strict=True)
            require(installed!=runner and installed.is_relative_to(runner) and installed.is_dir()
                    and not args.installed.is_symlink(),"reused install must be under RUNNER_TEMP")
            record["mode"]="rechecked temporary NSIS install"
        else:
            installed=runner/"wamx-install-check"
            w.isolated_runner(installed)
            require(not installed.exists() and not installed.is_symlink()
                    and not (Path(os.environ["LOCALAPPDATA"])/"WAMX").exists(),"clean installation directory required")
            w.install(setup,installed)
            record["mode"]="clean NSIS install"
        w.check_payload(installed,bundle,VERSION,HEAD,nsis=True)
        files=["WAMX.exe","server/wamx-server.exe","web/index.html","web/static/app.js",
               "web/static/license.js","web/static/library.js","tools/ffmpeg/win-amd64/ffmpeg.exe",
               "tools/ffmpeg/win-amd64/ffprobe.exe"]
        record["installed"]={f:sha(installed/f) for f in files}
        data=temporary/"isolated"
        data.mkdir()
        record["render"]=render(installed,data,out)
        save(out/"render.json",record["render"])
        print("Verified installed output", record["render"]["sha256"],record["render"]["decoded"]["first_green_sec"],
              record["render"]["decoded"]["sound"], flush=True)
        sources=record["render"]["inputs"]
        record["initial_sqlite"]=sql_check(data,sources,False)
        record["stages"]=[]
        port=free_port()
        for n in (1,2):
            record["stages"].append(webview(w,installed,data,out,sources,n,port))
        first,second=record["stages"]
        require(first["sqlite"]==second["sqlite"] and first["webview"]["after"]==second["webview"]["before"],
                "visible records differ after restart")
        require(all(sha(data/"inputs"/s["file"])==s["sha256"] for s in sources), "source files changed")
        w.check_payload(installed,bundle,VERSION,HEAD,nsis=True)
        require(record["installed"]=={f:sha(installed/f) for f in files},"installed program changed")
        if not args.installed:
            w.retry_locked(lambda:installed.rename(temporary/"checked-nsis"))
    record["cleaned"]=True

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--packages",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--installed",type=Path)
    args=parser.parse_args()
    require(__debug__ and sys.platform=="win32" and sys.version_info>=(3,11) and os.getenv("GITHUB_ACTIONS")=="true"
            and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and os.getenv("RUNNER_OS")=="Windows",
            "dedicated hosted Windows runner with Python >=3.11 required")
    out=args.out.resolve()
    out.mkdir(exist_ok=True,parents=True)
    require(not args.out.is_symlink() and not any(out.iterdir()),"new evidence directory required")
    started=time.monotonic()
    record=dict(candidate=HEAD,version=VERSION,source_run=ORIGINAL_RUN,artifact_id=18147125871,
                build_id="0750efb6b5d5035827628f06fc006d4bdb14991f180ea6cebe46cf4baa223a22",
                workflow_run=os.environ["GITHUB_RUN_ID"],attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
                workflow_sha=os.environ["GITHUB_SHA"], job=os.environ["GITHUB_JOB"],
                script_sha256=sha(Path(__file__)), tests=list(LOGICAL), result="incomplete",
                license_scope="Local test bridge in a temporary web copy, shipped UI, Tauri and WebView2. No activation service.",
                started_unix=time.time())
    try:
        perform(args,out,record)
        record["result"]="passed"
    except Exception as error:
        record["result"]="failed"
        record["error"]=str(error)[:500]
        traceback.print_exc()
    finally:
        record["elapsed_seconds"]=round(time.monotonic()-started,3)
        save(out/"summary.json",record)
    if record["result"]!="passed":
        return 1
    print("PASS",*LOGICAL,"summary.json",sha(out/"summary.json"),flush=True)
    return 0

if __name__=="__main__":
    sys.exit(main())
