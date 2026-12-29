"""Build a portable, fully synthetic OTIOZ test fixture with the official WAMX 0.9.14 package.
Uses the clipboard-free local WAMX API. Never requests dispatch, imports into a third party, or writes release evidence.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
import check_installed as ci

require, sha = ci.require, ci.sha
TARGET = {"win32":"windows-amd64", "darwin":"macos-arm64"}
MAC_FILES = {
    "WAMX-0.9.14-arm64.dmg": (1608309527,"7d8f0259b48a4cc56db5a1a612a8bac9b63c5576b8b4568e88b0081abc1bfd0b"),
    "wamx-program-0.9.14-arm64.zip": (173895275,"d8a9b07b119f6d8cd57e31e59dbfe55791aad13f63b5ce96021458291e05ed6f"),
    "BUILD-INFO.json":(369,"fdce4d82c3bbbf29dd631a9659f4a68d2ea3959adff86f54c5bc4cea6ba47c76"),
    "SHA256SUMS.txt":(266,"2a03ebadfce5384225a1b99922f18d03c9372da29d5233dc09b3269e7be45196"),
}
HELPER = "68c95f5b67a08b408d3cf502f01853e3806d92352ce73556b501d75f5cd78535"
R = 1_000_000

def hash_bytes(b):
    return hashlib.sha256(b).hexdigest()

def run(*args):
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

@contextmanager
def application(args):
    folder=args.packages.resolve(strict=True)
    repo=args.repo.resolve(strict=True)
    expected="windows-amd64" if os.name=="nt" else "macos-arm64"
    if os.name == "nt":
        require(os.environ.get("RUNNER_OS")=="Windows" and os.environ.get("GITHUB_ACTIONS")=="true"
                and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted","needs hosted Windows runner")
        w=ci.source(repo)
        runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        setup,bundle=ci.packages(folder)
        with w.install_scratch(runner) as root:
            if args.installed:
                app=args.installed.resolve(strict=True)
                require(app!=runner and app.is_relative_to(runner) and not args.installed.is_symlink()
                        and app.is_dir(),"reused NSIS installation must be in RUNNER_TEMP")
            else:
                app=runner/"wamx-install-check"
                w.isolated_runner(app)
                require(not app.exists() and not app.is_symlink() and not (Path(os.environ["LOCALAPPDATA"])/"WAMX").exists(),
                        "fresh hosted installation required")
                w.install(setup,app)
            w.check_payload(app,bundle,ci.VERSION,ci.HEAD,nsis=True)
            yield app, root, setup.name, sha(setup)
            w.check_payload(app,bundle,ci.VERSION,ci.HEAD,nsis=True)
            if not args.installed:
                w.retry_locked(lambda:app.rename(root/"verified-install"))
        return
    require(sys.platform=="darwin" and args.installed is None,"Mac uses the original disk image")
    require(subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()==ci.HEAD,"wrong checkout")
    for name,(size,digest) in MAC_FILES.items():
        f=folder/name
        require(f.is_file() and not f.is_symlink() and f.stat().st_size==size and sha(f)==digest,"wrong Mac artifact "+name)
    dmg=folder/"WAMX-0.9.14-arm64.dmg"
    run("/usr/bin/hdiutil","verify",dmg)
    with tempfile.TemporaryDirectory(prefix="otioz-local-",dir=Path(__file__).resolve().parent) as scratch:
        root=Path(scratch).resolve()
        mount=root/"mount"
        mount.mkdir()
        run("/usr/bin/hdiutil","attach","-readonly","-nobrowse","-noautoopen","-mountpoint",mount,dmg)
        try:
            app=mount/"WAMX.app"
            run("/usr/bin/codesign","--verify","--deep","--strict",app)
            resources=app/"Contents/Resources"
            info=json.loads((folder/"BUILD-INFO.json").read_bytes())
            require(info["build_commit"]==ci.HEAD and info["build_platform"]==expected and info["dirty"] is False
                    and info["version"]==ci.VERSION,"wrong Mac build")
            for name in ("server/BUILD-INFO.json","server/_internal/BUILD-INFO.json"):
                require(json.loads((resources/name).read_bytes())==info,"installed build mismatch")
            yield resources,root,dmg.name,MAC_FILES[dmg.name][1]
        finally:
            run("/usr/bin/hdiutil","detach",mount)

def absolute_path_guard(value):
    if isinstance(value,dict):
        for k,v in value.items():
            absolute_path_guard(k)
            absolute_path_guard(v)
    elif isinstance(value,list):
        for v in value:
            absolute_path_guard(v)
    elif isinstance(value,str):
        require("\\" not in value and "://" not in value and
                ("/" not in value or re.fullmatch(r"media/[0-9a-f-]{36}\.mp4",value)),
                "path or URL in export metadata")

def check_public_bytes(data,work):
    for raw in (str(work), str(Path.home()), str(Path(__file__).resolve().parent),
                "/Users/", "/private/var/", "/home/", "\\Users\\", "file://", "WAMX_AGENT_TOKEN",
                "WAMX_JY_SESSION", "GITHUB_TOKEN"):
        if len(raw)<5:
            continue
        for encoding in ("utf-8","utf-16le"):
            require(raw.encode(encoding) not in data, "private marker found in export")

def span(value):
    require(value["OTIO_SCHEMA"]=="TimeRange.1","invalid time range")
    parts=[]
    for key in ("start_time","duration"):
        t=value[key]
        require(t["OTIO_SCHEMA"]=="RationalTime.1" and t["rate"]==R and type(t["value"]) is int, "time units")
        parts.append(t["value"])
    return tuple(parts)

def check_bundle(file, sources, segments, name, root):
    require(file.stat().st_size < 16*1024*1024, "unexpected bundle size")
    with zipfile.ZipFile(file) as archive:
        entries=archive.infolist()
        require(len(entries)==3 and not archive.comment and all(not e.comment and e.compress_type==zipfile.ZIP_STORED
                and not e.is_dir() and not e.extra and 0<e.file_size<8*1024*1024 for e in entries),"unexpected zip entry")
        require(archive.testzip() is None,"bad ZIP CRC")
        raw=archive.read("content.otio")
        timeline=json.loads(raw)
        absolute_path_guard(timeline)
        require(timeline["name"]==name and timeline["OTIO_SCHEMA"]=="Timeline.1" and
                timeline["tracks"]["OTIO_SCHEMA"]=="Stack.1","wrong timeline")
        metadata=timeline["metadata"]["jianying"]
        canvas=metadata["canvas"]
        require(metadata["version"]=="12.0.0" and canvas["ratio"]=="9:16" and
                canvas["width"]*16==canvas["height"]*9 and canvas["width"]>0,"wrong canvas")
        track,=timeline["tracks"]["children"]
        require(track["OTIO_SCHEMA"]=="Track.1" and track["kind"]=="Video" and
                len(track["children"])==len(segments)==len(sources)==2,"expected two clips on one video track")
        clips=[]
        cursor=0
        for clip,src,seg in zip(track["children"],sources,segments,strict=True):
            ref=clip["media_reference"]
            props=ref["metadata"]["jianying"]
            uid=props["material_id"]
            url=ref["target_url"]
            require(clip["OTIO_SCHEMA"]=="Clip.1" and ref["OTIO_SCHEMA"]=="ExternalReference.1" and
                    props["kind"]=="Video" and uuid.UUID(uid).version==4 and url==f"media/{uid}.mp4","media reference")
            raw_media=archive.read(url)
            require(hash_bytes(raw_media)==src["sha256"],"bundled media differs from selected source")
            start,length=span(clip["source_range"])
            require((start,length)==(0,2*R) and span(ref["available_range"])==(0,2*R),"source in/out mismatch")
            edit=clip["metadata"]["jianying"]
            require(edit["speed"]==1 and edit["volume"]==1 and not clip.get("effects"),"unexpected speed/audio")
            require(seg["media_id"]==src["media_id"] and seg["timeline_start"]==cursor/R and
                    seg["timeline_end"]==(cursor+length)/R,"clip differs from WAMX timeline")
            clips.append(dict(entry=url, bytes=len(raw_media),sha256=src["sha256"],crc32=format(archive.getinfo(url).CRC,"08x"),
                              reference=src["file"], test_hz=src["hz"],rgb=src["rgb"],speed=edit["speed"],
                              volume=edit["volume"],start=cursor/R,end=(cursor+length)/R,source_in=start/R,source_out=(start+length)/R))
            cursor+=length
        require(cursor==4*R and set(archive.namelist())=={"content.otio",*(x["entry"] for x in clips)}
                and len({c["sha256"] for c in clips})==2,"unexpected archive contents or timeline duration")
    check_public_bytes(file.read_bytes(),root)
    return dict(name=name, schema=timeline["OTIO_SCHEMA"], jianying_version=metadata["version"], canvas=canvas,
                tracks=1,clips=clips,duration_seconds=cursor/R,rate=R,content_sha256=hash_bytes(raw),crc_ok=True)

def queue(app, root, data, render, stem):
    tid=render["task_id"]
    # Reopen the same isolated library. This tests real persisted task metadata, not a reconstructed timeline.
    work=root/"queue"
    work.mkdir()
    with ci.packaged_service(app,data,work) as port:
        def api(*args):
            return ci.api(port,*args)
        require(api("version")["build_platform"]==TARGET[sys.platform],"wrong packaged platform")
        require(api(f"tasks/{tid}")["status"]=="done","task lost on restart")
        row,=api(f"tasks/{tid}/results")
        rid=row["id"]
        old=Path(row["abs_path"]).resolve(strict=True)
        require(old.is_relative_to(data/"output") and sha(old)==render["sha256"],"wrong finished movie")
        # Give the synthetic exercise a neutral, platform-specific label using the shipped rename API.
        rename=dict(ids=[rid],find=row["name"],replace=stem)
        require(api("results/rename-preview",rename)["new"]==stem,"unexpected exercise name")
        require(api("results/batch-rename",rename)==dict(renamed=1,skipped=0,total=1,errors=[]),"rename failed")
        row2,=api(f"tasks/{tid}/results")
        movie=Path(row2["abs_path"]).resolve(strict=True)
        require(row2["id"]==rid and movie.parent==old.parent and movie.stem==stem and sha(movie)==render["sha256"],
                "output changed after rename")
        prefix=f"tasks/{tid}/jianying/"
        pre=api(prefix+"preview",dict(ids=[rid]))
        item,=pre["items"]
        require(not pre["repeat"] and item["id"]==rid and item["state"]=="queued" and not item["error"]
                and 0 < pre["total_bytes"] <= pre["free_bytes"], "OTIOZ preview rejected")
        key=pre["token"]
        require(re.fullmatch("[a-f0-9]{32}",key),"queue identity")
        job=api(prefix+"start",dict(ids=[rid],token=key))
        require(job["job_id"]==key and job["task_id"]==tid,"queue start mismatch")
        end=time.monotonic()+90
        while True:
            job=api(f"jianying/{key}")
            item,=job["items"]
            require(job["job_id"]==key and job["task_id"]==tid and item["id"]==rid and not item["error"],
                    "queue pack failed")
            if item["state"]=="ready":
                break
            require(item["state"] in ("queued","packing") and time.monotonic()<end,"unexpected queue state")
            time.sleep(.2)
        bundle=Path(item["path"])
        expected=data/"jianying"/key/str(rid)/(stem+".otioz")
        require(not bundle.is_symlink() and bundle.resolve(strict=True)==expected and item["bytes"]==bundle.stat().st_size
                and item["name"]==stem and bundle.stat().st_size<=pre["total_bytes"],"invalid ready bundle")
        timeline=check_bundle(bundle,render["inputs"],render["segments"],stem,root)
        require(all(sha(data/"inputs"/m["file"])==m["sha256"] for m in render["inputs"]),"source changed")
        repeat=api(prefix+"preview",dict(ids=[rid]))
        require(repeat["repeat"] is True,"completed queue item was not recognized")
        original,=api(f"jianying/{key}")["items"]
        require(original["state"]=="ready" and original["bytes"]==item["bytes"],"dispatch must remain disabled")
        return bundle, movie, dict(task_id=tid,result_id=rid, state="ready",estimated_bytes=pre["total_bytes"],
                                 actual_bytes=item["bytes"],warnings=item["warnings"],unchanged_on_repeat_preview=True,
                                 dispatched=False, external_import_observed=False),timeline

def build(args):
    require(__debug__ and sys.platform in TARGET and sys.version_info>=(3,11), "unsupported platform or runtime")
    require(hash_bytes(Path(ci.__file__).read_bytes().replace(b"\r\n",b"\n"))==HELPER,"unexpected check_installed.py")
    out=args.out.resolve()
    require(not args.out.is_symlink() and (not out.exists() or out.is_dir() and not any(out.iterdir())),
            "empty output directory required")
    generated={}
    with application(args) as (app,root,installer,checksum):
        data=root/"fixture"
        out_scratch=root/"render"
        data.mkdir()
        out_scratch.mkdir()
        render=ci.render(app,data,out_scratch)
        stem=f"WAMX-0.9.14-{TARGET[sys.platform]}-OTIOZ"
        bundle,movie,job,timeline=queue(app,root,data,render,stem)
        for file in (bundle,movie):
            require(file.stat().st_size < 16*1024*1024,"unexpected fixture size")
            raw=file.read_bytes()
            check_public_bytes(raw,root)
            generated[file.name]=raw
        require(sha(movie)==render["sha256"] and sha(bundle)==hash_bytes(generated[bundle.name]),"copy check")
        av=render["decoded"]
        require(abs(float(av["probe"]["format"]["duration"])-timeline["duration_seconds"]) < .2,
                "movie and timeline duration disagree")
        summary=dict(candidate=ci.HEAD,version=ci.VERSION,platform=TARGET[sys.platform],package=installer,
                     package_sha256=checksum,service_sha256=sha(app/"server"/("wamx-server.exe" if os.name=="nt" else "wamx-server")),
                     code_sha256=sha(Path(__file__)),helper_lf_sha256=HELPER,
                     synthetic_only=True,queue=job,timeline=timeline,
                     movie=dict(file=movie.name,sha256=render["sha256"],probe=av["probe"],decoded_at_fps=av["frame_rate_sampled"],
                                sampled_frames=len(av["frames_rgb"]),first_green_seconds=av["first_green_sec"],
                                pcm_duration=av["pcm_duration"],sound=av["sound"]),
                     bundle=dict(file=bundle.name,sha256=sha(bundle)),purpose="Offline test fixture only")
        absolute_path_guard(summary)
        generated["summary.json"]=(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
        check_public_bytes(generated["summary.json"],root)
    generated["SHA256SUMS.txt"]="".join(f"{hash_bytes(b)}  {name}\n" for name,b in sorted(generated.items())).encode()
    out.mkdir(parents=True,exist_ok=True)
    for name,raw in generated.items():
        with (out/name).open("xb") as f:
            f.write(raw)
        require(sha(out/name)==hash_bytes(raw),"destination mismatch")
    print("WAMX OTIOZ ready",summary["bundle"],"dispatch=false external_import_observed=false",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",required=True,type=Path)
    parser.add_argument("--packages",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--installed",type=Path,help="Windows only, a temporary NSIS install for this hosted run")
    build(parser.parse_args())
