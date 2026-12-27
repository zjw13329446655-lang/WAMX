"""Resume only this signed candidate's multipart upload, under the channel lock.

The ordinary COS high-level uploader may omit ForbidOverwrite at completion.
Use the low-level API at both boundaries. A failed/uncertain operation leaves
its upload ID for inspection. Never enumerate or adopt other writers' uploads.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path

from release_evidence import digest, read, require, write
from release_model import sha
from qcmix import update

PART_SIZE = 8 * 1024**2
WORKERS = 4


def require_unversioned(client, bucket):
    """Only accept the SDK's explicit, empty VersioningConfiguration XML."""
    versioning = client.get_bucket_versioning(Bucket=bucket)
    require(isinstance(versioning, dict) and len(versioning) == 1, "无法确认存储桶版本控制状态")
    name, value = next(iter(versioning.items()))
    require(name.split("}")[-1] == "VersioningConfiguration" and
            (value is None or isinstance(value, str) and not value.strip()),
            "无法确认存储桶从未启用版本控制，禁止写入")


def _identity(path, file):
    import release_pipeline as flow

    base, platform = file.parent.parent, file.parent.name
    folder = base / "candidate"
    doc, sig = folder / "manifest.json", folder / "manifest.json.minisig"
    require(platform in flow.FILES and file.name in flow.FILES[platform] and
            not any(p.is_symlink() for p in (base, file.parent, file, folder, doc, sig)), "候选位置错误")
    body, signature = doc.read_bytes(), sig.read_bytes()
    manifest = flow.signed_manifest(body, signature, update.UPDATE_PUBLIC_KEY)
    record, = [x for x in manifest["files"] if x["name"] == file.name]
    manifest_sha = hashlib.sha256(body).hexdigest()
    require(manifest["version"] == flow.VERSION and manifest["build"]["build_commit"] == base.name
            and len(manifest["files"]) == 4 and read(base / "signed.json")["manifest"] == manifest_sha
            and path == record["path"] == f"releases/stable/{flow.VERSION}/{file.name}"
            and (record["kind"], record["platform"]) == flow.release.classify_artifact(file.name)
            and file.stat().st_size == record["size"] > 0 and sha(file) == record["sha256"],
            "上传文件或清单与已签发候选不同")
    return dict(manifest=manifest_sha, signature=hashlib.sha256(signature).hexdigest(),
                size=record["size"], sha256=record["sha256"], part_size=PART_SIZE)


def _session(client, target, expected, index):
    if index.exists():
        saved = read(index)
        require(saved["binding"] == expected and saved["checksum"] == digest([expected, saved["upload"]]),
                "分片记录与本次候选不同，拒绝接续")
        uid = saved["upload"]
    else:
        response = client.create_multipart_upload(**target, ForbidOverwrite="true",
                                                  ContentType="application/octet-stream",
                                                  CacheControl="public, max-age=86400")
        uid = response["UploadId"]
        require(all(response[k] == v for k, v in target.items()), "分片目标不符")
        write(index, dict(binding=expected, upload=uid, checksum=digest([expected, uid])))
    require(isinstance(uid, str) and uid, "分片上传 ID 为空")
    return dict(**target, UploadId=uid)


def _existing(client, session, count):
    parts = {}
    marker = 0
    while True:
        page = client.list_parts(**session, PartNumberMarker=marker, MaxParts=1000)
        require(all(page[k] == v for k, v in session.items()), "远端分片会话与本次候选不同")
        for item in page.get("Part", []):
            number = int(item["PartNumber"])
            require(marker < number <= count and number not in parts, "分片序号异常")
            parts[number] = (int(item["Size"]), item["ETag"])
        if page["IsTruncated"] == "false":
            return parts
        require(page["IsTruncated"] == "true" and int(page["NextPartNumberMarker"]) == max(parts, default=0)
                and marker < max(parts, default=0) < count, "分片分页不完整")
        marker = int(page["NextPartNumberMarker"])


def _part(client, session, number, data, previous):
    # MD5 is the COS wire ETag. The signed SHA-256 covers the complete source
    # here and the independent full public readback in release_promotion.
    if previous is None:
        tag = client.upload_part(**session, PartNumber=number, Body=data, EnableMD5=True)["ETag"]
    else:
        size, tag = previous
        require(size == len(data), "已上传分片长度不符")
    expected = hashlib.md5(data, usedforsecurity=False).hexdigest()
    require(isinstance(tag, str) and tag.lower() in (expected, f'"{expected}"'), "分片 ETag 不符")
    return dict(PartNumber=number, ETag=tag)


def upload(store, path, file):
    file = Path(file)
    client = store.client
    target = dict(Bucket=store.bucket, Key=path)
    source = _identity(path, file)
    count = (source["size"] + PART_SIZE - 1) // PART_SIZE
    require(count <= 10000, "分片超过上限")
    folder = file.parent.parent / "promotion" / "parts"
    index = folder / (digest(target) + ".json")
    require(not any(p.is_symlink() for p in (folder.parent, folder, index)), "分片记录不能使用链接")

    def guard():
        require_unversioned(client, store.bucket)
        require(store.exists(path) is False, "同名对象已存在，停止并回读")
        store.ensure_owner()

    guard()
    session = _session(client, target, dict(**source, **target), index)
    existing = _existing(client, session, count)
    ordered = []
    actual = hashlib.sha256()
    # Bound memory to one batch. On failure only in-flight parts can finish.
    with file.open("rb") as stream, ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for start in range(1, count + 1, WORKERS):
            jobs = []
            for number in range(start, min(start + WORKERS, count + 1)):
                block = stream.read(PART_SIZE)
                require(len(block) == min(PART_SIZE, source["size"] - (number - 1) * PART_SIZE), "上传中长度变化")
                actual.update(block)
                jobs.append(pool.submit(_part, client, session, number, block, existing.get(number)))
            ordered.extend(job.result() for job in jobs)
        require(not stream.read(1) and actual.hexdigest() == source["sha256"], "上传中的文件摘要变化")
    require(_identity(path, file) == source, "上传中候选发生变化")
    guard()
    result = client.complete_multipart_upload(**session, MultipartUpload={"Part": ordered}, ForbidOverwrite="true")
    require(result.get("ETag"), "分片合并结果未知，须先回读")
    return dict(parts=count, reused=len(existing), sha256=source["sha256"])
