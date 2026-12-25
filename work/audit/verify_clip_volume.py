"""T21。测量隔离服务的 HTTP 保存、真实出片并行、万条分页和进程峰值。"""
import json
import math
import os
import platform
import shutil
import sqlite3
import statistics
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import verify_p0_task_status as server


def stats(label, times):
    data = sorted(times)
    print(f"{label} n={len(data)} median={statistics.median(data):.3f}ms "
          f"p95={data[math.ceil(len(data)*.95)-1]:.3f}ms max={max(data):.3f}ms")


def measure(call, iterations):
    times = []
    for i in range(iterations):
        begin = time.perf_counter()
        call(i)
        times.append(1000*(time.perf_counter()-begin))
    return times


def check(root, lib, port, pid):
    print(platform.platform(), platform.machine(), platform.python_version())
    if platform.system() == "Darwin":
        print(subprocess.check_output(["sysctl","-n","machdep.cpu.brand_string","hw.memsize"],text=True))
    def api(path, data=None):
        code, result = server.req(port, "GET" if data is None else "POST", "/api/"+path, data)
        assert code == 200, (code,result)
        return result["data"]
    def size():
        return sum(p.stat().st_size for p in lib.rglob("*") if p.is_file())

    samples = []
    stop = threading.Event()
    def monitor():
        # 仅采集隔离服务及其直接子进程的 RSS，分别记录。
        while not stop.wait(.12):
            rows = subprocess.check_output(["ps","-axo","pid=,ppid=,rss="],text=True).splitlines()
            procs = [list(map(int,r.split())) for r in rows]
            parent = [r for r in procs if r[0] == pid]
            children = [r[2] for r in procs if r[1] == pid]
            if parent:
                samples.append((round(time.monotonic()-t0,3),parent[0][2],len(children),sum(children)))
    t0=time.monotonic()
    sampler = threading.Thread(target=monitor,daemon=True)
    if os.name == "posix":
        sampler.start()
    try:
        folder = root/"输入"
        folder.mkdir()
        shutil.copyfile(server.ROOT/"samples/sample_source.mp4",folder/"样片.mp4")
        api("scan", {"dir":str(folder)})
        while api("scan/status")["running"]:
            time.sleep(.03)
        m=api("media")["items"][0]
        print("source", {k:m[k] for k in ("width","height","fps","duration","has_audio")})
        source=m["id"]
        fid=api("frameworks", {"name":"并行出片"})["id"]
        sid=api(f"frameworks/{fid}/slots", {"name":"开场"})["id"]
        x=api("clips", dict(media_id=source, start=1.23,end=4.56,slot_id=sid,letter="a"))
        assert x["media"]["duration"] == 3.33
        def save(i):
            r=api("clips", dict(media_id=source,start=i/100,end=(i+80)/100, request_id=f"测量-{i}"))
            assert not r["reused"]
        save(650)
        def db_size():
            with sqlite3.connect(lib/"library.db") as c:
                pages = c.execute("PRAGMA page_count").fetchone()[0]
                block = c.execute("PRAGMA page_size").fetchone()[0]
                c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            c.close()
            return pages * block
        start_db = db_size()
        before = size()
        count_at_start=len(samples)
        stats("HTTP 20", measure(save,20))
        stats("HTTP 100", measure(lambda i: save(i+20),100))
        transient = size()-before
        print("120 saves bytes before checkpoint",transient,"DB page growth",db_size()-start_db,
              "directory delta after checkpoint",size()-before,"mp4",len(list(lib.rglob("*.mp4"))))
        assert len(list(lib.rglob("*.mp4")))==0
        assert not any(r[2] for r in samples[count_at_start:])
        def render(concurrent, offset=200):
            start=time.monotonic()
            tid=server.create_task(port,fid,"并行",4,["9:16"])
            if concurrent:
                server.wait_task(port,tid,ready=lambda t:t["status"]=="running")
                stats("HTTP 100 + render", measure(lambda i:save(i+offset),100))
            t=server.wait_task(port,tid)
            assert t["status"]=="done", t
            elapsed=time.monotonic()-start
            outputs=server.get_results(port,tid)
            assert len(outputs)==4
            for out in outputs:
                segment=out["segments"][0]
                assert segment["media_id"]==x["media_id"] and segment["timeline_start"]==0
                assert Path(out["abs_path"]).is_file()
            print("4 rendered concurrent",concurrent,round(elapsed,3),"s")
            return elapsed
        render(False)
        render(True)
        # 同一条真实原片，填充 10,000 个互不重合的区间键。不伪造物理路径。
        with sqlite3.connect(lib/"library.db") as conn:
            start_db = db_size()
            start=conn.execute("SELECT seq FROM sqlite_sequence WHERE name='media'").fetchone()[0]
            before = size()
            conn.executemany("INSERT INTO clips(id,source_id,start_us,end_us,name) VALUES(?,?,?,?,?)",
                              ((start+i+1,source,10000*(i//100),10000*(1000+i%100),f"样片 · {i:05}")
                               for i in range(10000)))
            conn.execute("UPDATE sqlite_sequence SET seq=seq+10000 WHERE name='media'")
            conn.commit()
            print("10,000 new bytes before checkpoint",size()-before,"DB page growth",db_size()-start_db,
                  "directory delta after checkpoint",size()-before)
        conn.close()
        for offset in (0,9960):
            def page(_):
                items=api(f"media?origin=manual&slot_id={sid}&added=fresh&offset={offset}&limit=60")
                assert len(items["items"])==60 and items["total"]==10221
            page(0)
            stats("HTTP page "+str(offset),measure(page,8))
        stats("HTTP 100 after 10k",measure(lambda i: save(i+320),100))
        def slot_save(i):
            r=api("clips",dict(media_id=source,start=i/100,end=(i+120)/100,slot_id=sid))
            assert r["action"]=="appended"
        stats("HTTP 100 into slot after 10k",measure(slot_save,100))
        from qcmix import db, clips
        with patch.multiple(db, LIBRARY_ROOT=lib, DB_PATH=lib/"library.db"):
            with db.connect() as conn:
                def direct(i):
                    r=clips.save(conn,dict(media_id=source,start=i/100,end=(i+125)/100,request_id=f"直测-{i}"))
                    assert not r["reused"]
                stats("save incl transaction after 10k", measure(direct,100))
            conn.close()
        if os.getenv("WAMX_CLIP_RENDER_PAIRS") == "1":
            pairs = []
            for rep in range(5):
                # 相同裁点的四条成片。不启用额外包装，每轮添加互不重复的 100 段。
                offset = 800 + rep * 100
                if rep % 2:
                    busy, solo = render(True,offset), render(False)
                else:
                    solo, busy = render(False), render(True,offset)
                pairs.append((solo, busy))
            print("render 5 pairs after 10k median solo / +100 HTTP saves",
                  [round(statistics.median(t),3) for t in zip(*pairs)], "seconds")
        time.sleep(1.5)
    finally:
        stop.set()
        if sampler.is_alive():
            sampler.join()
    if samples:
        print("server RSS KiB [first,peak,last]",samples[0][1],max(r[1] for r in samples),samples[-1][1],
              "child count peak/end",max(r[2] for r in samples),samples[-1][2],
              "child RSS peak KiB",max(r[3] for r in samples))
        if "EVIDENCE" in os.environ:
            (Path(os.environ["EVIDENCE"])/"rss.json").write_text(json.dumps(
                {"fields":["time_s","server_KiB","children","children_sum_KiB"],"rows":samples},indent=2))
        assert samples[-1][2]==0
    print("PASS T21")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-volume-") as tmp:
        root=server.CACHE=Path(tmp).resolve()
        lib=root/"library"
        port=server.free_port()
        proc=server.start_server(lib,port)
        try:
            check(root,lib,port,proc.pid)
        finally:
            proc.terminate()
            proc.wait(10)
