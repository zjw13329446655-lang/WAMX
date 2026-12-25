"""T04 旧后端创建真实 v7，升级中断后重开，分别用新旧后端验证成对快照。"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "268c298347dc310ef015dc5e1d28a0e59f110d0c"

PREAMBLE = """
from pathlib import Path
from contextlib import closing
import os, sys, sqlite3
from qcmix import db
from qcmix import library, media_paths, serve, api
assert Path(db.__file__).resolve().parent.parent == Path(os.environ["PYTHONPATH"])
assert db.DB_PATH.parent == Path(os.environ["QCMIX_LIBRARY_DIR"])
assert db.SCHEMA_VERSION == int(sys.argv[1])
"""
CHECK = """
with closing(db.connect()) as c:
    assert db.schema_version(c) == db.SCHEMA_VERSION
    assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    item = library.get_media(c, 1)
    assert item['name'] == '原名称' and item['rating'] == 5 and item['kind'] == 'clip'
    assert item['tags'][0]['name'] == '历史标签'
    cand = api._fw_detail(c,1)['slots'][0]['candidates']
    assert len(cand)==2 and all(i['available'] and i['trim_in']==1.2 and i['trim_out']==4.5 for i in cand)
    assert c.execute("SELECT name FROM tasks WHERE id=1").fetchone()[0] == '旧任务'
    assert c.execute("SELECT payload FROM result_edits WHERE result_id=1").fetchone()[0] == '{"v":"old"}'
    assert c.execute("SELECT count(*) FROM media").fetchone()[0] == 1
    tables = set(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'"))
    assert ('clips' in tables) == (db.SCHEMA_VERSION==8)
    if db.SCHEMA_VERSION==8:
        assert library.get_media(c,2)['duration']==3.33
        assert c.execute("SELECT count(*) FROM clips").fetchone()[0] == 1
print('PASS reopened', db.SCHEMA_VERSION, 'integrity, name, rating, tag, source proof, 2 old duplicate trims, history')
"""


def main():
    with tempfile.TemporaryDirectory(prefix="wamx-pair-") as temp:
        root = Path(temp).resolve()
        base = root/"old"
        # 固定提交只取 Python 和静态资源，不使用主仓、日常数据或旧可执行程序。
        for raw in subprocess.check_output(["git","ls-tree","-rz","--name-only",BASE,"backend","web"],
                                           cwd=ROOT).split(b"\0"):
            if not raw:
                continue
            rel = raw.decode()
            path = base/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(subprocess.check_output(["git","show",BASE+":"+rel],cwd=ROOT))
        sample = root/"来源.mp4"
        shutil.copyfile(ROOT/"samples/sA.mp4",sample)
        lib = root/"test-library"
        def run(version, content, library=lib, expected=0):
            env = dict(os.environ, PYTHONPATH=str((base if version==7 else ROOT)/"backend"),
                       QCMIX_DATA_ROOT=str(root/"data"), QCMIX_LIBRARY_DIR=str(library),
                       QCMIX_OUTPUT_DIR=str(root/"outputs"), WAMX_JY_SESSION="")
            p = subprocess.run([sys.executable,"-c",PREAMBLE+content,str(version)],env=env,cwd=root)
            assert p.returncode==expected, p.returncode
        run(7, """
serve.prepare_library()
with closing(db.connect()) as c:
    library.import_file(c,Path("来源.mp4"),kind="clip",name="原名称")
    c.executescript('''
        UPDATE media SET rating=5;
        INSERT INTO tags(name) VALUES('历史标签');
        INSERT INTO media_tags(media_id,tag_id) VALUES(1,1);
        INSERT INTO frameworks(name) VALUES('旧框架');
        INSERT INTO slots(framework_id,name,position) VALUES(1,'开场',0);
        INSERT INTO candidates(slot_id,media_id,letter,position,trim_in,trim_out)
          VALUES(1,1,'a',0,1.2,4.5),(1,1,'a',1,1.2,4.5);
        INSERT INTO tasks(name,config,status) VALUES('旧任务','[]','done');
        INSERT INTO results(task_id,name,index_num,abs_path) VALUES(1,'旧成片',1,'old-output.mp4');
        INSERT INTO result_edits(result_id,payload) VALUES(1,'{"v":"old"}');
    ''')
""" + CHECK)
        run(8, """
def stop(c):
    assert c.in_transaction and db.schema_version(c)==7
    assert c.execute("SELECT count(*) FROM clips").fetchone()[0] == 0
    os._exit(72)
media_paths.seed_legacy = stop
serve.prepare_library()
""",expected=72)
        run(7,CHECK)
        print("PASS forced process exit inside migration before version commit",flush=True)
        run(8, """
from qcmix import clips
backup=serve.prepare_library()
assert backup.is_file()
Path("before.txt").write_text(str(backup),encoding="utf-8")
with closing(db.connect()) as c:
    clips.save(c,dict(media_id=1,start=1.23,end=4.56,request_id="恢复"))
    with closing(sqlite3.connect('v8.db')) as after:
        c.backup(after)
""" + CHECK)
        for version, backup in ((7, Path((root/"before.txt").read_text(encoding="utf-8"))),(8,root/"v8.db")):
            restored = root/f"restored-{version}"
            restored.mkdir()
            shutil.copyfile(backup,restored/"library.db")
            run(version,"serve.prepare_library()\n"+CHECK,restored)
        run(8,"serve.prepare_library()\n"+CHECK)
        assert sample.read_bytes()==(ROOT/"samples/sA.mp4").read_bytes()
        print("PASS paired v7 and v8 backups in separate directories",BASE)


if __name__ == "__main__":
    main()
