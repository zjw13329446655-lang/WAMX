"""从固定 Vora 官网页面发现实时模块，仅向隔离的前端返回代码与公开数据。"""
from __future__ import annotations

import gzip
import hashlib
import http.client
import io
import json
import re
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html.parser import HTMLParser
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Request, Response

_HOST = "vora.rightkey.studio"
_RELEASES = "/agent/releases.json"
_DATA = re.compile(r"/(?:agent/releases\.json|agent-media/vora-cup/"
                   r"(?:manifest\.json|parts/(?:head_keyforms\.json|[a-z_]{1,40}\.webp)))")
_LIMIT = 8 * 1024 * 1024
_BUNDLE_LIMIT = 12 * 1024 * 1024
_MAX_FILES = 24
_MAX_DEPTH = 8
_SLOTS = BoundedSemaphore(6)
_PAGES = BoundedSemaphore(2)


def _local(request: Request):
    origin = request.headers.get("origin")
    if (request.headers.get("x-wamx-vora") != "1"
            or request.url.hostname not in ("127.0.0.1", "localhost")
            or origin != "http://" + request.headers.get("host", "")):
        raise HTTPException(403)


router = APIRouter(prefix="/api/vora", dependencies=[Depends(_local)])


@dataclass(frozen=True)
class _Resource:
    body: bytes
    fetched: float
    etag: str = ""
    modified: str = ""
    expires: float = 0

    def validators(self):
        # 即使站点误用旧 ETag，也定期脱离缓存完整读取同名资源。
        if time.monotonic() - self.fetched < 600:
            if self.etag:
                return {"If-None-Match": self.etag}
            if self.modified:
                return {"If-Modified-Since": self.modified}
        return {}


# 仅保留上次成功检查的可重验证资源。新页面加载完成后整体替换，不使用过期内容兜底。
_cache: dict[str, _Resource] = {}


def _resource(path, res, raw, previous=None):
    now = time.monotonic()
    fetched = previous.fetched if previous else now
    control = res.getheader("Cache-Control", "").lower()
    if "no-store" in control:
        return _Resource(raw, fetched)
    expires = 0
    # 只复用明确标注 immutable 的静态文件。每次进入都重新检查入口和版本元数据。
    if path.startswith("/assets/") and "no-cache" not in control:
        directives = [part.strip() for part in control.split(",")]
        ages = [value for value in directives if value.startswith("max-age=")]
        age = res.getheader("Age", "0")
        if ("immutable" in directives and len(ages) == 1 and re.fullmatch(r"max-age=[0-9]{1,10}", ages[0])
                and re.fullmatch(r"[0-9]{1,10}", age)):
            remaining = int(ages[0].split("=")[1]) - int(age)
            expires = min(now + min(300, max(0, remaining)), fetched + 600)
    etag = res.getheader("ETag", previous.etag if previous else "")
    modified = res.getheader("Last-Modified", previous.modified if previous else "")
    return _Resource(raw, fetched,
                     etag if re.fullmatch(r'(?:W/)?"[!#-~]{1,192}"', etag) else "",
                     modified if re.fullmatch(r"[a-zA-Z0-9:, ]{1,64}", modified) else "", expires)


def _read(path: str, types: tuple[str, ...], previous: _Resource | None = None,
          limit: int = _LIMIT) -> _Resource:
    if previous and previous.expires > time.monotonic():
        return previous
    validators = previous.validators() if previous else {}
    limit = min(limit, _LIMIT)
    with _SLOTS:
        conn = http.client.HTTPSConnection(_HOST, timeout=12)
        try:
            conn.request("GET", path, headers={"Accept-Encoding": "gzip", **validators})
            res = conn.getresponse()
            if (res.getheader("Content-Disposition")
                    or res.getheader("Content-Encoding", "identity") not in ("identity", "gzip")):
                raise HTTPException(502)
            if path == "/agent" and any(res.getheader(key) for key in
                                        ("X-Frame-Options", "Content-Security-Policy", "Refresh")):
                raise HTTPException(409)
            if res.status == 304 and previous and validators:
                return _resource(path, res, previous.body, previous)
            if res.status != 200 or res.headers.get_content_type() not in types:
                raise HTTPException(502)
            raw = res.read(limit + 1)
            if len(raw) > limit:
                raise HTTPException(502)
            if res.getheader("Content-Encoding") == "gzip":
                raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read(limit + 1)
            if len(raw) > limit:
                raise HTTPException(502)
            return _resource(path, res, raw)
        except (OSError, EOFError, zlib.error, http.client.HTTPException):
            raise HTTPException(502) from None
        finally:
            conn.close()


def _name(path: str, extension: str) -> str:
    if path.startswith(f"https://{_HOST}/assets/"):
        path = path.removeprefix(f"https://{_HOST}")
    elif path.startswith(("assets/", "./assets/")):
        path = "/" + path.removeprefix("./")
    if (len(path) > 150 or not re.fullmatch(r"/assets/[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*\.(?:js|css)", path)
            or not path.endswith(extension)):
        raise HTTPException(409)
    return path.removeprefix("/assets/")


class _Entry(HTMLParser):
    """只读取单入口 ES 模块页面的资源路径和挂载点。绝不在 WAMX 里渲染站点 HTML。"""

    def __init__(self):
        super().__init__()
        self.root = self.entry = self.block = ""
        self.styles = []
        self.inline = {}
        self.modules = []

    def handle_starttag(self, tag, attrs):
        props = {key: value or "" for key, value in attrs}
        if self.block or len(props) != len(attrs):
            raise HTTPException(409)
        rel = props.get("rel", "").lower().split()
        href = props.get("href", "")
        # 官网带有外部字体样式和 onload。整条忽略，不复制属性，也不发起外部请求。
        if (tag == "link" and rel == ["stylesheet"]
                and href.startswith("https://fonts.googleapis.com/css2?")):
            return
        if any(key.startswith("on") for key in props) or tag not in {
                "html", "head", "body", "noscript", "title", "style", "meta", "link", "div", "script"}:
            raise HTTPException(409)
        if tag == "meta" and props.get("http-equiv", "").strip().lower() in {
                "refresh", "content-security-policy", "x-frame-options"}:
            raise HTTPException(409)
        if tag in {"div", "script", "style", "title"}:
            self.block = tag
        if tag == "div":
            root = props.get("id", "")
            if self.root or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", root):
                raise HTTPException(409)
            self.root = root
        elif tag == "style":
            # 内联样式仅作为文本传递，和外部样式保持原有先后顺序。名称不会用作请求路径。
            if props.get("media") or len(self.styles) + len(self.modules) >= _MAX_FILES - 1:
                raise HTTPException(409)
            name = f"@inline-{len(self.inline)}.css"
            self.inline[name] = ""
            self.styles.append(name)
        elif tag == "script":
            if self.entry or props.get("type", "").strip().lower() != "module":
                raise HTTPException(409)
            self.entry = _name(props.get("src", ""), ".js")
        elif tag == "link":
            if "stylesheet" in rel:
                self.styles.append(_name(href, ".css"))
            elif "modulepreload" in rel or ("preload" in rel and props.get("as", "").lower() == "script"):
                self.modules.append(_name(href, ".js"))
            if len(self.styles) + len(self.modules) >= _MAX_FILES:
                raise HTTPException(409)

    def handle_data(self, data):
        if self.block == "style":
            self.inline[self.styles[-1]] += data
        elif self.block != "title" and data.strip():
            raise HTTPException(409)

    def handle_endtag(self, tag):
        if self.block:
            if tag != self.block:
                raise HTTPException(409)
            self.block = ""


# 仅发现打包器的字面量依赖。跳过注释、展示用的示例字符串和常见正则字面量。
# 长文本按连续片段跳过，用占有量词避免失败时回溯。出站路径仍逐个经过 _name 校验。
_TOKEN = re.compile(r"""
    //[^\r\n]*+ | /\*.*?(?:\*/|\Z) |
    (?<=[=(:,?!&|;])\s*+/(?![*/])(?:\\.|[^/\\\[\n\r]++|\[(?:\\.|[^\]\\\r\n]++)*+\])++/[a-z]*+ |
    "(?:\\.|[^"\\]++)*+(?:"|\Z) | '(?:\\.|[^'\\]++)*+(?:'|\Z) | `(?:\\.|[^`\\]++)*+(?:`|\Z) |
    (?<![\w$.])(?P<key>import|from)\b
""", re.X | re.S)
_GAP = re.compile(r"(?:\s++|//[^\n\r]*+|/\*.*?\*/)*+", re.S)
_SPECIFIER = re.compile(r"""(["'])(?:\./|(?:https://vora\.rightkey\.studio)?/assets/)([^"']{1,150})\1""")


def _dependencies(code: str) -> list[str]:
    found = {}
    for token in _TOKEN.finditer(code):
        if not token["key"]:
            continue
        start = _GAP.match(code, token.end()).end()
        dynamic = token["key"] == "import" and code.startswith("(", start)
        if dynamic:
            start = _GAP.match(code, start + 1).end()
        elif not code.startswith(("'", '"'), start):
            continue
        match = _SPECIFIER.match(code, start)
        if not match or (dynamic and not code.startswith(")", _GAP.match(code, match.end()).end())):
            raise HTTPException(409)
        found[_name("/assets/" + match[2], ".js")] = None
        if len(found) >= _MAX_FILES:
            raise HTTPException(409)
    return list(found)


def _ordered(entry: _Entry, graph: dict[str, list[str]]) -> list[str]:
    """依赖先于引用方，主模块始终最后。循环引用无法转成无外链的 blob 模块。"""
    order = []
    visiting = set()
    depths = {}

    def visit(name):
        if name in visiting:
            raise HTTPException(409)
        if name not in depths:
            visiting.add(name)
            depths[name] = 1 + max((visit(dep) for dep in graph[name]), default=0)
            if depths[name] > _MAX_DEPTH:
                raise HTTPException(409)
            visiting.remove(name)
            order.append(name)
        return depths[name]

    for name in [*entry.styles, *entry.modules]:
        if name != entry.entry:
            visit(name)
    visit(entry.entry)
    if order[-1] != entry.entry:
        raise HTTPException(409)
    return order


def _release_revision(releases: str) -> bytes:
    # 发布附件的下载计数会频繁变化，当前官网不展示该字段。
    # 只在比较快照时忽略它，交给官网模块的版本数据仍然完整。
    records = json.loads(releases)
    if not isinstance(records, list):
        raise HTTPException(409)
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("assets", []), list):
            raise HTTPException(409)
        for asset in record.get("assets", []):
            if not isinstance(asset, dict):
                raise HTTPException(409)
            asset.pop("download_count", None)
    return json.dumps(records, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _discover():
    global _cache
    previous = _cache
    html = _read("/agent", ("text/html",), limit=256 * 1024).body
    entry = _Entry()
    try:
        entry.feed(html.decode("utf-8-sig"))
        entry.close()
    except AssertionError:  # HTMLParser 遇到不支持的标记声明
        raise HTTPException(409) from None
    if entry.block or not entry.root or not entry.entry:
        raise HTTPException(409)

    def fetch(path):
        if path == _RELEASES:
            return _read(path, ("application/json",), previous.get(path), 2 * 1024 * 1024)
        types = ("text/css",) if path.endswith(".css") else ("text/javascript", "application/javascript")
        return _read(path, types, previous.get(path), 4 * 1024 * 1024)

    # 广度优先分批获取，限制层数、数量、并发及解压后总量。新资源只允许同目录的单一文件名。
    graph = {name: [] for name in entry.inline}
    resources = {}
    code = dict(entry.inline)
    pending = dict.fromkeys(name for name in [*entry.styles, *entry.modules, entry.entry] if name not in graph)
    total = len(html)
    depth = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        while pending:
            depth += 1
            if depth > _MAX_DEPTH or len(graph) + len(pending) > _MAX_FILES:
                raise HTTPException(409)
            paths = ["/assets/" + name for name in pending]
            if depth == 1:
                paths.insert(0, _RELEASES)
            pending = {}
            for pos in range(0, len(paths), 4):
                batch = paths[pos:pos + 4]
                for path, resource in zip(batch, pool.map(fetch, batch)):
                    total += len(resource.body)
                    if total > _BUNDLE_LIMIT:
                        raise HTTPException(502)
                    resources[path] = resource
                    if path == _RELEASES:
                        continue
                    name = path.removeprefix("/assets/")
                    code[name] = resource.body.decode()
                    graph[name] = _dependencies(code[name]) if name.endswith(".js") else []
            for deps in graph.values():
                for name in deps:
                    if name not in graph:
                        pending[name] = None

    releases = resources[_RELEASES].body.decode()
    assets = [(name, code[name]) for name in _ordered(entry, graph)]
    revision = hashlib.sha256(html)
    for path, resource in resources.items():
        revision.update(path.encode() + b"\0")
        content = _release_revision(releases) if path == _RELEASES else resource.body
        revision.update(hashlib.sha256(content).digest())
    _cache = {path: item for path, item in resources.items() if item.expires > time.monotonic() or item.validators()}
    return dict(revision=revision.hexdigest(), root=entry.root, assets=assets, releases=releases)


@router.post("/page")
def page(request: Request, response: Response):
    if not _PAGES.acquire(blocking=False):
        raise HTTPException(503)
    try:
        data = _discover()
    except (ValueError, RecursionError):
        raise HTTPException(409) from None
    finally:
        _PAGES.release()
    response.headers["Cache-Control"] = "no-store"
    if request.headers.get("x-wamx-vora-revision") == data["revision"]:
        data = {"revision": data["revision"]}
    return {"data": data}


@router.post("/data/{path:path}")
def public_data(path: str):
    path = "/" + path
    if not _DATA.fullmatch(path):
        raise HTTPException(404)
    mime = "image/webp" if path.endswith(".webp") else "application/json"
    return Response(_read(path, (mime,)).body, media_type=mime,
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
