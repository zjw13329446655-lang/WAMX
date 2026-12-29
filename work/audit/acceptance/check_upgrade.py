"""Windows B08. No release signing, remote promotion, or in-place tests outside Actions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import base64, hashlib, http.server, json, os, shutil, subprocess as sp, sys, threading, time
from pathlib import Path
import urllib.request
from urllib.parse import urlsplit

HEAD = '1ee4de087afff27b0103e8d40abfb3a14258eda7'
PIN = '5351c7c4da3850d4019a566143c6556a81a18b7630117f44fdd9595c09aca8a6'
CH = 'accept-' + HEAD[:12]
CURRENT, OLD = '0.9.14', '0.9.13'
ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT/'work/audit'))
import verify_windows_update as w
from qcmix import minisign, update

TEMP=Path(os.environ['RUNNER_TEMP']).resolve()
OUT=TEMP/'checks'/'upgrade'
ARCHIVE=TEMP/'packages'/'wamx-program-0.9.14.zip'
CLIENT=TEMP/'wamx-install-check'
events=[]

def mark(*args):
    print(*args, flush=True)
    events.append([time.time(), *args])
    (OUT/'steps.json').write_text(json.dumps(events,indent=2,ensure_ascii=False),encoding='utf8')

@contextmanager
def serve(raw, sig, path):
    feed='/releases/'+CH+'/manifest.json'
    files={feed:raw,feed+'.minisig':sig,'/'+path:ARCHIVE}
    accesses=[]
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            k=urlsplit(self.path).path
            if k not in files:
                self.send_error(404)
                return
            data=files[k]
            accesses.append((k,self.headers.get('User-Agent')))
            self.send_response(200)
            self.send_header('Content-Length', str(len(data) if isinstance(data,bytes) else data.stat().st_size))
            self.end_headers()
            if isinstance(data,bytes):
                self.wfile.write(data)
            else:
                with data.open('rb') as src:
                    shutil.copyfileobj(src,self.wfile)
    with http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler) as s:
        worker=threading.Thread(target=s.serve_forever,daemon=True)
        worker.start()
        try:
            yield f'http://127.0.0.1:{s.server_port}',accesses,feed
        finally:
            s.shutdown()
            worker.join()

@contextmanager
def sidecar(env,version):
    config=dict(env,QCMIX_PROJECT_ROOT=str(CLIENT),QCMIX_PORT=env['WAMX_PORT'],WAMX_SIDECAR='1')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def api(name,post=False):
        url='http://127.0.0.1:'+env['WAMX_PORT']+'/api/'+name
        with opener.open(url,data=b'' if post else None,timeout=30) as res:
            doc=json.load(res)
            assert res.status==200 and doc['ok'] is True
            return doc['data']
    proc=sp.Popen([CLIENT/'server/wamx-server.exe'],env=config,cwd=CLIENT)
    try:
        limit=time.monotonic()+75
        while time.monotonic()<limit and proc.poll() is None:
            try:
                if api('health')['ready']:break
            except OSError:pass
            time.sleep(.2)
        else: raise TimeoutError('No native service')
        details=api('version')
        assert details['version']==version and details['platform']==update.PLATFORM_WINDOWS
        assert details['build_commit']==(HEAD if version==CURRENT else w.release_cache.package(OLD).commit)
        assert Path(api('library/info')['root']).resolve()==CLIENT/'library'
        mark('installed service',proc.pid,details['build_commit'],details['channel'])
        yield proc,api
    finally:
        if proc.poll() is None:proc.terminate()
        proc.wait(timeout=30)
        w.check_port_closed(env)

def apply(server,raw_zip,env,accesses,feed):
    # Use the *actual installed* old verifier and actual downloader's PID. Simulate
    # the UI's confirmation only. Do not call the source ZIP extraction helper.
    session=CLIENT/f'.wamx-update-{server.pid}-{time.time_ns()}'
    session.mkdir()
    verifier=CLIENT/'server/wamx-server.exe'
    n=len(accesses)
    result=sp.run([verifier,'--prepare-windows-update',CURRENT,raw_zip,session],
        env=dict(env,QCMIX_PROJECT_ROOT=str(CLIENT),PYINSTALLER_RESET_ENVIRONMENT='1'),cwd=CLIENT,timeout=180)
    if result.returncode:
        print((session/'error.txt').read_text(encoding='utf8'))
    assert result.returncode==0 and [r[0] for r in accesses[n:]]==[feed,feed+'.minisig']
    w.check_program(session/'new',raw_zip,CURRENT,HEAD)
    mark('unmodified old verifier fetched both documents again, verified and staged',w.digest(verifier))
    helper=session/'wamx-updater.exe'
    shutil.copyfile(CLIENT/'WAMX.exe',helper)
    assert w.digest(helper)==w.digest(CLIENT/'WAMX.exe')
    mark('old native update helper',w.digest(helper))
    (CLIENT/'logs/shell-smoke.json').unlink(missing_ok=True)
    worker=sp.Popen([helper,'--finish-windows-update',str(server.pid),CURRENT,CLIENT],env=env,cwd=CLIENT)
    stop=threading.Event()
    try:
        deadline=time.monotonic()+20
        while not (session/'READY').exists():
            assert worker.poll() is None and time.monotonic()<deadline
            time.sleep(.1)
        assert server.poll() is None and json.loads((CLIENT/'server/BUILD-INFO.json').read_bytes())['version']==OLD
        with ThreadPoolExecutor(max_workers=1) as pool:
            ready=threading.Event()
            obs=pool.submit(w.observe_smoke,relaunched=CLIENT/'WAMX.exe',seconds=140,ready=ready,stop=stop)
            assert ready.wait(timeout=5)
            (session/'COMMIT').write_bytes(b'1')
            server.terminate()
            server.wait(timeout=20)
            assert worker.wait(timeout=130)==0
            observed=obs.result(timeout=140)
        w.check_port_closed(env)
        w.check_navigation(CLIENT,CURRENT,env,observed)
        log=CLIENT/'updates/update.log'
        assert ('已确认 v'+CURRENT) in log.read_text(encoding='utf8') and not (session/'backup').exists()
        shutil.copyfile(log,OUT/'native-update.log')
        mark('native swap, automatic restart, startup confirmation and IPC',sorted(observed),w.digest(log))
    finally:
        stop.set()
        if worker.poll() is None:
            worker.kill()
            worker.wait()

def main():
    w.isolated_runner(CLIENT)
    assert sp.check_output(['git','rev-parse','HEAD'],text=True).strip()==HEAD and w.VERSION==CURRENT
    assert not CLIENT.exists() and not os.getenv('WAMX_UPDATE_PUBKEY')
    OUT.mkdir(parents=True)
    raw=base64.b64decode(os.environ.pop('ACCEPT_BODY'),validate=True)
    sig=base64.b64decode(os.environ.pop('ACCEPT_SIG'),validate=True)
    assert hashlib.sha256(raw).hexdigest()==PIN
    proof=minisign.verify_payload(raw,sig.decode(),update.UPDATE_PUBLIC_KEY)
    assert proof['ok'] and proof['trusted_comment']==f'WAMX update manifest v{CURRENT} ({CH})'
    doc=json.loads(raw)
    assert doc['version']==CURRENT and doc['channel']==CH and doc['mandatory'] is False
    assert doc['build']['build_commit']==HEAD and len(doc['files'])==4
    item,=[x for x in doc['files'] if x['kind']=='program-v2']
    assert item['name']==ARCHIVE.name and w.digest(ARCHIVE)==item['sha256'] and ARCHIVE.stat().st_size==item['size']
    assert item['path']==f'releases/{CH}/{CURRENT}/{ARCHIVE.name}'
    mark('isolated signed acceptance feed only',HEAD,PIN,item)
    old=w.history(OLD)
    installer=w.history(OLD,'installer')
    original=w.release_cache.package(OLD)
    w.install(installer,CLIENT)
    w.check_payload(CLIENT,old,OLD,original.commit,nsis=True)
    env=w.smoke_env(CLIENT)
    env.update(HTTP_PROXY='http://127.0.0.1:1',HTTPS_PROXY='http://127.0.0.1:1',NO_PROXY='localhost,127.0.0.1')
    w.launch(CLIENT,CLIENT,OLD,env)
    before=w.seed_v8(CLIENT)
    with serve(raw,sig,item['path']) as (base,accesses,feed):
        del env['WAMX_UPDATE_DISABLE']
        env['WAMX_UPDATE_BASE_URL']=base
        with sidecar(dict(env,WAMX_UPDATE_URL=base+feed),OLD) as (_,api):
            reject=api('update/check?force=true')
            assert reject['status']=='error' and '通道' in reject['reason'] and not reject['can_self_update']
            mark('default stable client rejected isolated channel',reject['reason'])
        env['WAMX_UPDATE_CHANNEL']=CH
        with sidecar(env,OLD) as (proc,api):
            found=api('update/check?force=true')
            assert found['status']=='update_available' and not found['cached'] and found['latest']==CURRENT
            assert found['current']==OLD and found['notes']==doc['notes'] and found['mandatory'] is False
            assert found['program_name']==ARCHIVE.name and found['program_url']==base+'/'+item['path']
            assert found['can_self_update'] and found['program_sha256']==item['sha256']
            assert found['program_size']==item['size'] and found['download_url'].endswith('x64-setup.exe')
            mark('discovered optional update and selected program-v2',found)
            req=api('update/download',True)
            deadline=time.monotonic()+120
            while req['status'] not in ('error','ready','cancelled'):
                assert time.monotonic()<deadline
                time.sleep(.15)
                req=api('update/download/status')
            assert req['status']=='ready',req
            downloaded=Path(req['path']).resolve()
            assert downloaded==CLIENT/'updates'/ARCHIVE.name and w.digest(downloaded)==item['sha256']
            assert req['downloaded']==item['size'] and req['percent']==100
            assert [row for row in accesses if row[0]=='/'+item['path']]==[('/'+item['path'],'WAMX/0.9.13 (update-download)')]
            mark('actual HTTP download and SHA-256',req,w.digest(downloaded))
            apply(proc,downloaded,env,accesses,feed)
        w.check_payload(CLIENT,ARCHIVE,CURRENT,HEAD)
        w.check_v8(CLIENT,before)
        with sidecar(env,CURRENT) as (_,api):
            status=api('update/check?force=true')
            assert status['status']=='up_to_date' and status['latest']==CURRENT and not status['cached']
        mark('same version no repeat',accesses)
        env['WAMX_UPDATE_DISABLE']='1'
        w.launch(CLIENT,CLIENT,CURRENT,env)
        w.check_v8(CLIENT,before)
        mark('PASS B08',HEAD,'actual 0.9.13 service -> original prepare, COMMIT from test harness, original helper -> 0.9.14 WebView2, v8 retained and reopened')

if __name__=='__main__':main()
