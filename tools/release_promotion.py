"""Guard the remote critical section. Storage is injected in the rehearsal."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import time
import uuid

from release_evidence import require, write
from release_model import sha
from qcmix import update


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def switch(candidate, store, key, *, previous=None, journal=None, before_switch=None):
    import release_pipeline as flow
    if isinstance(store, RemoteLock) or key == update.UPDATE_PUBLIC_KEY:
        require(previous and journal and before_switch and key == update.UPDATE_PUBLIC_KEY,
                "缺少本机验收复核、签发记录或已核验的旧版")

    body, sig, files = candidate
    doc = flow.signed_manifest(body, sig, key)
    required = {f["path"]: f["sha256"] for f in doc["files"]}
    require(len(required) == len(files) == 4 and required == {p: h for _, p, h in files},
            "待上传四包与候选清单不符")
    for file, path, digest in files:
        require(path == f"releases/stable/{doc['version']}/{file.name}" and not file.is_symlink()
                and sha(file) == digest, "候选文件变化")
    names = flow.MANIFEST, flow.SIGNATURE
    new = body, sig

    def current():
        return tuple(store.read(name) for name in names)

    def record(stage, **extra):
        if journal is not None:
            write(journal / f"{time.time_ns()}-{stage}.json",
                  dict(at=time.time(), stage=stage, candidate=checksum(body), signature=checksum(sig), **extra))

    def state(pair, stage):
        record(stage, manifest_read=checksum(pair[0]), signature_read=checksum(pair[1]))

    def put(index, value, expected):
        require(current() == expected, "远端出现并发写入，停止切换")
        if hasattr(store, "conditional_put"):
            store.conditional_put(names[index], value, expected[index])
        else:
            store.put(names[index], value)

    def all_public():
        for _, path, digest in files:
            require(store.matches(path, digest), f"公网回读不符 {path}")
            record("verified", path=path, digest=digest)

    def verify_after():
        pair = current()
        require(pair == new, "切换后读到其他版本")
        flow.signed_manifest(*pair, key)
        all_public()
        require(current() == new, "公网回读期间通道发生改变")
        state(new, "public-files-checked")
        return "pending-client-verification"

    def rollback(pair):
        # Only restore the signature we wrote over the expected, unchanged old body.
        require(pair == (previous[0], sig), "不是本次可恢复的签名中间态")
        put(1, previous[1], pair)
        restored = current()
        require(restored == previous, "回退结果不确定，需人工复核")
        flow.signed_manifest(*restored, key)
        state(restored, "restored")

    with store.lock():
        live = current()
        state(live, "before")
        if previous is None:
            previous = live
        old = flow.signed_manifest(*previous, key)
        require(update.parse_version(doc["version"]) > update.parse_version(old["version"]),
                "重复版本或降级")
        if live == new:
            return verify_after()
        if live == (previous[0], sig):
            pending = journal and any(row["candidate"] == checksum(body)
                                      and row["previous"] == checksum(previous[0])
                                      and row["signature"] == checksum(sig)
                                      for p in journal.glob("*-switching.json")
                                      for row in [json.loads(p.read_bytes())])
            require(pending, "混合签名对缺少本次切换证据，禁止覆盖")
            rollback(live)
            raise ValueError("已恢复旧签名对，重新核对授权后方可继续")
        require(live == previous, "基线已改变或签名对混合，拒绝写入")
        # A new attempt uses only missing paths. A different, complete remote object is not ours.
        for file, path, digest in files:
            require(current() == previous, "上传中发现其他发布，停止")
            if store.exists(path):
                require(store.matches(path, digest), f"同名远端内容不一致 {path}")
                record("reused", path=path, digest=digest)
            else:
                record("uploading", path=path, digest=digest)
                store.upload(path, file)
                record("uploaded", path=path, digest=digest)
        all_public()
        if before_switch is not None:
            before_switch()
        record("switching", previous=checksum(previous[0]))
        try:
            put(1, sig, previous)
            put(0, body, (previous[0], sig))
            require(current() == new, "写入结果不确定")
        except Exception:
            observed = current()
            state(observed, "interrupted")
            if observed == new:
                return verify_after()
            if observed == (previous[0], sig):
                rollback(observed)
            raise
        return verify_after()


class RemoteLock:
    """Remote lock for cooperating operators. A stale or uncertain lock requires manual review."""
    LOCK = "releases/locks/stable.json"

    @contextmanager
    def lock(self):
        from release_parts import require_unversioned
        require_unversioned(self.client, self.bucket)
        token = uuid.uuid4().hex.encode()
        self.client.put_object(Bucket=self.bucket, Key=self.LOCK, Body=token, ForbidOverwrite="true",
                               CacheControl="no-store")
        self.owner = token
        self.ensure_owner()
        try:
            yield
        finally:
            etag = self.ensure_owner()
            self.client.delete_object(Bucket=self.bucket, Key=self.LOCK, IfMatch=etag)
            self.owner = None

    def ensure_owner(self):
        obj = self.client.get_object(Bucket=self.bucket, Key=self.LOCK)
        require(self.owner and obj["Body"].get_raw_stream().read(128) == self.owner, "发布锁已改变")
        return obj["ETag"]

    def conditional_put(self, path, body, expected):
        self.ensure_owner()
        old = self.client.get_object(Bucket=self.bucket, Key=path)
        require(old["Body"].get_raw_stream().read(1024**2) == expected, "远端对象已改变")
        self.client.put_object(Bucket=self.bucket, Key=path, Body=body, IfMatch=old["ETag"],
                               CacheControl="no-cache, max-age=0",
                               ContentType="application/json" if path.endswith(".json") else "text/plain")

    def exists(self, path):
        from qcloud_cos.cos_exception import CosServiceError
        self.ensure_owner()
        try:
            self.client.head_object(Bucket=self.bucket, Key=path)
        except CosServiceError as error:
            if int(error.get_status_code()) == 404:
                return False
            raise
        return True
