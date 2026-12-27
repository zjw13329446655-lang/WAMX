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


def _history(journal, new, previous):
    """A confirmed switch is final. Only an open switch can explain a mixed pair."""
    if journal is None:
        return False, False, False, 0
    published = False
    pending = False
    uncertain = False
    last = 0
    target = tuple(map(checksum, new))
    baseline = tuple(map(checksum, previous))
    # A post-check can fail before reading the channel. Only actual observations
    # (including those archived by later attempts) can consume the authorization.
    checks = journal.parent / "post-release"
    for path in (journal.parent / "post-release.json", *checks.glob("*/*.json")):
        if path.exists():
            check = json.loads(path.read_bytes())
            if check["status"] == "verified" or any(
                    (pair["manifest"], pair["signature"]) == target for pair in check.get("pairs", [])):
                published = True
                break
    paths = sorted(journal.glob("*-*.json"), key=lambda p: int(p.name.split("-", 1)[0]))
    for path in paths:
        stamp, stage = path.stem.split("-", 1)
        require(int(stamp) > last and not path.is_symlink(), "切换日志顺序不明确，需人工复核")
        last = int(stamp)
        row = json.loads(path.read_bytes())
        require(row["stage"] == stage, "切换日志与阶段不符")
        observed = row.get("manifest_read"), row.get("signature_read")
        # Include older logs where a lost ACK was recorded before public checks finished.
        if stage in ("switched", "public-files-checked") or observed == target:
            published = True
        if stage == "switching":
            pending = ((row["candidate"], row["signature"]) == target
                       and (row["previous"], row.get("previous_signature")) == baseline)
        elif stage == "submitting":
            # A crash can hide both a completed manifest PUT and a subsequent rollback.
            uncertain = True
            pending = pending and (row["candidate"], row["signature"]) == target
        elif stage == "restored" and pending and observed == baseline:
            uncertain = pending = False
        elif stage in ("before", "interrupted"):
            pending = pending and observed == (baseline[0], target[1])
        else:
            pending = False
    return published, pending, uncertain, last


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
    require(journal is None or previous, "切换日志必须提供配套基线")
    published, pending, uncertain, last = _history(journal, new, previous)
    initial = None

    def check_baseline(pair):
        old = flow.signed_manifest(*pair, key)
        require(update.parse_version(doc["version"]) > update.parse_version(old["version"]),
                "重复版本或降级")

    def current():
        return tuple(store.read(name) for name in names)

    def record(stage, **extra):
        nonlocal last
        if journal is not None:
            last = max(last + 1, time.time_ns())
            write(journal / f"{last}-{stage}.json",
                  dict(at=time.time(), stage=stage, candidate=checksum(body), signature=checksum(sig), **extra))

    def state(pair, stage):
        record(stage, manifest_read=checksum(pair[0]), signature_read=checksum(pair[1]))

    def put(index, value, expected, *, start=False):
        nonlocal pending
        observed = current()
        if observed != expected:
            pending = False
            state(observed, "conflict")
            raise ValueError("远端出现并发写入，停止切换")
        if start:
            record("switching", previous=checksum(previous[0]), previous_signature=checksum(previous[1]))
            pending = True
        elif index == 0:
            record("submitting")
        if hasattr(store, "conditional_put"):
            try:
                store.conditional_put(names[index], value, expected[index])
            except Exception as exc:
                # A refused precondition never proves ownership of a matching signature.
                code = getattr(exc, "get_status_code", lambda: None)()
                if isinstance(exc, ValueError) or str(code) in ("409", "412"):
                    pending = False
                    record("conflict")
                raise
        else:
            store.put(names[index], value)

    def all_public():
        for _, path, digest in files:
            require(store.matches(path, digest), f"公网回读不符 {path}")
            record("verified", path=path, digest=digest)

    def verify_after(pair):
        if pair != new:
            state(pair, "interrupted")
        require(pair == new, "切换后读到其他版本")
        # Record the switch before any further I/O. Even failed public readbacks
        # must never allow the same approval to undo an operator's rollback.
        if not published:
            state(pair, "switched")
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

    # A repeated invocation for a published candidate must not even create a COS lock.
    if previous is not None:
        check_baseline(previous)
        initial = current()
        if initial == new:
            return verify_after(initial)
        require(not published, "本次候选已切换，禁止使用原授权重放")
        if initial == previous:
            require(not uncertain, "清单写入结果不确定，需先核对人工回退记录")
        if initial == (previous[0], sig):
            require(pending, "混合签名对缺少本次切换证据，禁止覆盖")
        if initial not in (previous, (previous[0], sig)):
            state(initial, "conflict")
            raise ValueError("基线已改变或签名对混合，拒绝写入")
    with store.lock():
        live = current()
        state(live, "before")
        if previous is None:
            previous = live
            check_baseline(previous)
        if live == new:
            return verify_after(live)
        if initial is not None and live != initial:
            state(live, "conflict")
            raise ValueError("获得发布锁期间通道发生改变，停止切换")
        if live == (previous[0], sig):
            require(pending, "混合签名对缺少本次切换证据，禁止覆盖")
            rollback(live)
            raise ValueError("已恢复旧签名对，重新核对授权后方可继续")
        require(live == previous, "基线已改变或签名对混合，拒绝写入")
        # A new attempt uses only missing paths. A different, complete remote object is not ours.
        for file, path, digest in files:
            observed = current()
            if observed == new:
                return verify_after(observed)
            if observed != previous:
                state(observed, "conflict")
                raise ValueError("上传中发现其他发布，停止")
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
        pending = False
        try:
            put(1, sig, previous, start=True)
            put(0, body, (previous[0], sig))
        except Exception:
            observed = current()
            state(observed, "interrupted")
            if observed == new:
                return verify_after(observed)
            if pending and observed == (previous[0], sig):
                rollback(observed)
            raise
        return verify_after(current())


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
