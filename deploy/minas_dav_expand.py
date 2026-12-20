#!/usr/bin/env python3
"""minas_dav_expand —— 小米智能存储（MINAS）WebDAV 的 Depth:infinity 适配器 + 变更推送。

背景：设备的 WebDAV 是 nginx/1.24.0 + dav-ext 模块，对 PROPFIND 的
Depth:infinity 直接 403 拒绝（模块没有实现递归列目录，也没有开关），
导致同步助手每轮要发几百次逐目录请求（弱 CPU 上要一分多钟）。

本适配器跑在 NAS 本机上（SSH 部署）：
  - 对外（局域网/tailnet）在 --port（默认 5010）提供 WebDAV；
  - 收到 Depth:infinity 的 PROPFIND 时，走本机回环对上游逐目录递归展开，
    合并成一个 207 响应返回 —— 几百次隧道往返变成一次；
  - 用 inotify 监听存储树（内核事件、零磁盘读），对外提供
    GET /__changes?since=N 变更通道 —— 同步助手借此只同步变化的文件，
    不再每轮全量扫描（仿 RFC 6578 的 sync-collection 语义）；
  - 其余请求（GET/PUT/MKCOL/DELETE/MOVE/Depth:1 PROPFIND…）原样转发。

对 NAS 的影响：读侧纯元数据；inotify 常驻内存 <1MB、不读盘无磨损；
每次全量展开有一个合并 XML 的内存尖峰（约 5-10MB）。不改系统 nginx、
不装任何包、随停随删，完全可回退。

用法（在 NAS 上）：
  python3 minas_dav_expand.py                      # 默认 5010 → https://127.0.0.1:5000
  python3 minas_dav_expand.py --port 5010 --watch /pool0/data

然后把同步助手的 NAS 地址端口从 5000 改成 5010 即可。
"""

from __future__ import annotations

import argparse
import ctypes
import http.client
import json
import os
import re
import ssl
import struct
import sys
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop>'
    '<d:resourcetype/><d:getcontentlength/><d:getlastmodified/><d:getetag/>'
    '</d:prop></d:propfind>'
).encode()

HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade",
       "te", "trailers", "proxy-authenticate", "proxy-authorization"}

_local = threading.local()


# ---------------------------------------------------------------- 变更日志


class ChangeLog:
    """单调递增的变更队列；seq 回退（进程重启）或积压溢出时要求全量。"""

    def __init__(self, cap: int = 50000):
        self._lock = threading.Lock()
        self.seq = 0
        self.entries: list[tuple[int, str, int]] = []   # (seq, path, is_dir)
        self.cap = cap

    def record(self, path: str, is_dir: int) -> None:
        with self._lock:
            self.seq += 1
            self.entries.append((self.seq, path, is_dir))
            if len(self.entries) > self.cap:
                self.entries = self.entries[-self.cap:]

    def since(self, token: int) -> tuple[list[tuple[str, int]], int, bool]:
        """返回 ([(path, is_dir)], 新序号, 是否有效)。token=-1 只取当前序号。"""
        with self._lock:
            if token > self.seq:            # 对方的基准比现在还大 → 本进程重启过
                return [], self.seq, False
            if token < 0:
                return [], self.seq, True
            if self.entries and token < self.entries[0][0] - 1:
                return [], self.seq, False  # 要的历史已被挤出缓冲
            out = [(p, d) for s, p, d in self.entries if s > token]
            return out, self.seq, True


# ---------------------------------------------------------------- 目录监听


class Watcher(threading.Thread):
    """inotify 递归监听（Linux）；不可用时退化为 2 秒轮询。"""

    MASK = (0x2 | 0x8 | 0x100 | 0x200 | 0x40 | 0x80   # MODIFY CLOSE_WRITE CREATE DELETE MOVED_*
            | 0x400 | 0x800)                          # DELETE_SELF MOVE_SELF

    def __init__(self, root: str, log: ChangeLog):
        super().__init__(daemon=True)
        self.root = root.rstrip("/")
        self.log = log
        self._stop = threading.Event()
        self._libc = None
        self._fd = -1
        self._wds: dict[int, str] = {}

    def _setup_inotify(self) -> bool:
        if not sys.platform.startswith("linux"):
            return False
        try:
            self._libc = ctypes.CDLL("libc.so.6", use_errno=True)
            self._fd = self._libc.inotify_init1(0o4000 | 0o200000)  # NONBLOCK|CLOEXEC
            if self._fd < 0:
                return False
            os.set_blocking(self._fd, False)
            stack = [self.root]
            while stack:
                d = stack.pop()
                self._add_watch(d)
                try:
                    for name in os.listdir(d):
                        p = os.path.join(d, name)
                        if os.path.isdir(p):
                            stack.append(p)
                except OSError:
                    pass
            return True
        except Exception:
            return False

    def _add_watch(self, path: str) -> None:
        try:
            wd = self._libc.inotify_add_watch(self._fd, path.encode(), self.MASK)
            if wd >= 0:
                self._wds[wd] = path
        except OSError:
            pass

    def _emit(self, path: str, is_dir: int) -> None:
        rel = os.path.relpath(path, self.root).replace(os.sep, "/")
        name = rel.rsplit("/", 1)[-1]
        if name.endswith(".nas-sync.tmp") or name.endswith(".part") or name.endswith("~"):
            return                      # 同步器/编辑器的临时文件，真实事件在挪正时
        if rel in ("", "."):
            return
        self.log.record(rel, is_dir)

    def _run_inotify(self) -> None:
        fmt = struct.Struct("iIII")
        while not self._stop.is_set():
            try:
                data = os.read(self._fd, 65536)
            except (BlockingIOError, InterruptedError):
                self._stop.wait(0.2)
                continue
            except OSError:
                break
            off = 0
            while off + fmt.size <= len(data):
                wd, mask, _cookie, nlen = fmt.unpack_from(data, off)
                name = data[off + fmt.size:off + fmt.size + nlen].split(b"\0", 1)[0].decode(
                    "utf-8", "replace")
                off += fmt.size + nlen
                base = self._wds.get(wd)
                if base is None:
                    continue
                full = os.path.join(base, name) if name else base
                is_dir = 1 if (mask & 0x40000000) else 0
                if (mask & 0x100) and is_dir:        # 新目录 → 挂上监听
                    self._add_watch(full)
                self._emit(full, is_dir)

    def _run_poll(self) -> None:
        prev: dict[str, tuple[int, int]] = {}
        while not self._stop.is_set():
            cur: dict[str, tuple[int, int]] = {}
            for dirpath, dirnames, filenames in os.walk(self.root):
                for fn in filenames:
                    p = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(p)
                        cur[p] = (st.st_mtime_ns, st.st_size)
                    except OSError:
                        pass
            for p in cur:
                if p not in prev:
                    self._emit(p, 0)
                elif cur[p] != prev[p]:
                    self._emit(p, 0)
            for p in prev:
                if p not in cur:
                    self._emit(p, 0)
            prev = cur
            self._stop.wait(2.0)

    def run(self) -> None:
        if self._setup_inotify():
            self._run_inotify()
        else:
            self._run_poll()

    def stop(self) -> None:
        self._stop.set()


# ---------------------------------------------------------------- 上游代理


class Upstream:
    """到 NAS 本机 WebDAV 的 keep-alive 连接（每线程一条）。"""

    def __init__(self, host: str, port: int, tls: bool):
        self.host, self.port, self.tls = host, port, tls
        self.ctx = ssl._create_unverified_context() if tls else None

    def request(self, method: str, path: str, body: bytes | None,
                headers: dict[str, str], timeout: float | None = None):
        # 大请求（GB 级写入等）独享连接 + 放宽超时：keep-alive 默认 15s 会在
        # 上游落盘大文件时被 read 等待掐断（"连不上 NAS"实为传输超时）。
        if timeout:
            conn = self._new_conn(timeout)
            try:
                conn.request(method, path, body=body, headers=headers)
                return conn.getresponse()
            except (http.client.HTTPException, OSError):
                conn.close()
                conn = self._new_conn(timeout)
                conn.request(method, path, body=body, headers=headers)
                return conn.getresponse()
        conn = getattr(_local, "conn", None)
        if conn is None:
            conn = self._new_conn(15)
            _local.conn = conn
        try:
            conn.request(method, path, body=body, headers=headers)
            return conn.getresponse()
        except (http.client.HTTPException, OSError):
            conn.close()
            conn = self._new_conn(15)
            _local.conn = conn
            conn.request(method, path, body=body, headers=headers)
            return conn.getresponse()

    def _new_conn(self, timeout: float):
        if self.tls:
            return http.client.HTTPSConnection(self.host, self.port,
                                               context=self.ctx, timeout=timeout)
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "minas-dav-expand/1.0"
    upstream: Upstream = None      # 由 main 注入
    changelog: ChangeLog = None    # 由 main 注入
    staging_dir: str = ""          # 新文件分片上传暂存目录（由 main 注入）

    # ---------- 递归展开 ----------

    def _propfind_one(self, path: str, auth: str) -> bytes:
        resp = self.upstream.request(
            "PROPFIND", path, PROPFIND_BODY,
            {"Depth": "1", "Content-Type": "application/xml",
             "Content-Length": str(len(PROPFIND_BODY)),
             **({"Authorization": auth} if auth else {})})
        return resp.read()

    def _expand(self, root_path: str, auth: str) -> bytes:
        """Depth:infinity 就地展开。

        加固：有界并发（8 线程）、深度上限 32、条目上限 5 万、
        visited 防环（URL 归一化 + 本地 realpath 双保险，防软链接成环跑飞）。
        """
        from concurrent.futures import ThreadPoolExecutor
        from urllib.parse import unquote

        MAX_DEPTH = 32
        MAX_ENTRIES = 50000
        WORKERS = 8

        responses: list[bytes] = []
        seen_paths: set[str] = set()
        seen_real: set[str] = set()

        def norm(p: str) -> str:
            p = p.split("#", 1)[0].split("?", 1)[0]
            t = p.strip("/")
            return "/" + t if t else "/"

        def visit(p: str) -> bool:
            key = norm(p)
            if key in seen_paths:
                return False
            seen_paths.add(key)
            real = os.path.realpath(unquote(key))
            if real in seen_real:
                return False
            seen_real.add(real)
            return True

        def fetch_dir(job: tuple[str, int]) -> tuple[list[bytes], list[tuple[str, int]]]:
            path, depth = job
            try:
                raw = self._propfind_one(path, auth)
                doc = ET.fromstring(raw)
            except Exception:
                return [], []
            resp_bytes: list[bytes] = []
            children: list[tuple[str, int]] = []
            for el in list(doc):
                if not el.tag.endswith("}response"):
                    continue
                href = None
                for c in el:
                    if c.tag.endswith("}href") and c.text:
                        href = c.text
                        break
                resp_bytes.append(ET.tostring(el, encoding="utf-8"))
                if href is None:
                    continue
                is_col = any(
                    gc.tag.endswith("}collection")
                    for p in el.iter() if p.tag.endswith("}resourcetype")
                    for gc in list(p)
                )
                if is_col and norm(href) != norm(root_path) and depth < MAX_DEPTH:
                    children.append((href, depth + 1))
            return resp_bytes, children

        frontier: list[tuple[str, int]] = [(root_path, 0)]
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            while frontier and len(responses) < MAX_ENTRIES:
                jobs = [j for j in frontier if visit(j[0])]
                frontier = []
                if not jobs:
                    break
                for resp_bytes, children in pool.map(fetch_dir, jobs):
                    responses.extend(resp_bytes)
                    frontier.extend(children)
        merged = (b'<?xml version="1.0" encoding="utf-8"?>'
                  b'<D:multistatus xmlns:D="DAV:">' + b"".join(responses) +
                  b'</D:multistatus>')
        return merged

    # ---------- 请求入口 ----------

    def _auth(self) -> str:
        return self.headers.get("Authorization", "")

    def _rewrite_destination(self, dest: str) -> str:
        """Destination 主机 → 上游（保留路径）。"""
        from urllib.parse import urlparse, urlunparse

        d = urlparse(dest)
        scheme = "https" if self.upstream.tls else "http"
        port = self.upstream.port
        netloc = self.upstream.host if (scheme == "https" and port == 443) or \
            (scheme == "http" and port == 80) else f"{self.upstream.host}:{port}"
        return urlunparse((scheme, netloc, d.path, d.params, d.query, d.fragment))

    def do_PROPFIND(self) -> None:  # noqa: N802
        depth = (self.headers.get("Depth") or "infinity").strip().lower()
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        if depth == "infinity":
            try:
                body2 = self._expand(self.path, self._auth())
            except Exception as e:
                self.send_error(502, f"expand failed: {e}")
                return
            self.send_response(207)
            self.send_header("Content-Type", 'application/xml; charset="utf-8"')
            self.send_header("Content-Length", str(len(body2)))
            self.end_headers()
            self.wfile.write(body2)
            return
        # body 已消费，必须传给 _proxy，否则它会二次读取而永久阻塞
        self._proxy(body=body)

    def do_GET(self) -> None:      # noqa: N802
        if self.path.startswith("/__changes"):
            self._changes()
            return
        if self.path.startswith("/__blocks/"):
            self._blocks()
            return
        if self.path.startswith("/__upl/"):
            self._upl_status()
            return
        self._proxy()

    def do_POST(self) -> None:     # noqa: N802
        if self.path.startswith("/__patch/"):
            self._patch()
            return
        if self.path.startswith("/__upl/"):
            self._upl_finish()
            return
        self._proxy()

    def _changes(self) -> None:
        """GET /__changes?since=N —— 变更通道（同步助手专用，仿 RFC 6578 语义）。"""
        if self.changelog is None:
            self.send_error(404, "watcher disabled")
            return
        m = re.search(r"[?&]since=(-?\d+)", self.path)
        token = int(m.group(1)) if m else -1
        items, seq, ok = self.changelog.since(token)
        body = json.dumps(
            {"seq": seq, "ok": ok,
             "paths": [{"p": p, "d": d} for p, d in items]},
            ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------- 块级 delta（/__blocks 与 /__patch，同步助手专用） ----------

    BLOCK = 4 * 1024 * 1024   # 固定 4MiB 分块（与客户端一致）

    def _dav_path(self, url_path: str) -> str:
        from urllib.parse import unquote

        return unquote(url_path.split("?", 1)[0])

    def _upath(self, dav_path: str) -> str:
        """上游请求路径：折掉重复斜杠并转 ASCII（http.client 只吃 ASCII 路径）。

        /__blocks /__patch /__upl 的 dav_path 由客户端 URL 单次解包得来，
        含明文中文与双重斜杠；原样发给上游会 UnicodeEncodeError（表现为 502）。
        """
        import re as _re
        from urllib.parse import quote as _q

        p = _re.sub(r"/{2,}", "/", dav_path)
        return _q(p, safe="/%")

    def _upstream_blocks(self, dav_path: str):
        """顺序读上游文件，按块产出 (序号, bytes)。"""
        resp = self.upstream.request("GET", self._upath(dav_path), None,
                                     {"Authorization": self._auth()})
        if resp.status != 200:
            resp.read()
            raise RuntimeError(f"upstream GET {resp.status}")
        idx, buf = 0, bytearray()
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            buf.extend(chunk)
            while len(buf) >= self.BLOCK:
                yield idx, bytes(buf[: self.BLOCK])
                del buf[: self.BLOCK]
                idx += 1
        if buf:
            yield idx, bytes(buf)

    def _blocks(self) -> None:
        """GET /__blocks/<path> → {"ok":true,"size":N,"bs":B,"hashes":[...]}"""
        import hashlib

        dav_path = self._dav_path(self.path[len("/__blocks") :])
        hashes: list[str] = []
        size = 0
        try:
            for _i, blk in self._upstream_blocks(dav_path):
                hashes.append(hashlib.sha256(blk).hexdigest())
                size += len(blk)
        except Exception as e:
            self._json(404, {"ok": False, "err": str(e)[:120]})
            return
        self._json(200, {"ok": True, "size": size, "bs": self.BLOCK, "hashes": hashes})

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _patch(self) -> None:
        """POST /__patch/<path> —— 块级补丁上传。

        头：X-Block-Size、X-New-Size、X-Reuse(可复用的旧块序号，逗号/连字符区间)
        体：未复用的新块按序号升序拼接（末块可短）。
        适配器按序号单趟合并旧文件与新块，再走安全覆盖写（PUT 上游）。
        """
        import re as _re
        import tempfile

        try:
            bs = int(self.headers.get("X-Block-Size") or self.BLOCK)
            new_size = int(self.headers.get("X-New-Size") or -1)
            if bs <= 0 or bs > 64 * 1024 * 1024 or new_size < 0:
                raise ValueError("bad headers")
            reuse: set[int] = set()
            for part in (self.headers.get("X-Reuse") or "").split(","):
                part = part.strip()
                if not part:
                    continue
                m = _re.match(r"^(\d+)(?:-(\d+))?$", part)
                if not m:
                    raise ValueError("bad X-Reuse")
                a = int(m.group(1))
                b = int(m.group(2) or a)
                reuse.update(range(a, min(b, (new_size + bs - 1) // bs) + 1))
        except Exception as e:
            self._json(400, {"ok": False, "err": f"bad request: {e}"})
            return

        dav_path = self._dav_path(self.path[len("/__patch") :])
        n_blocks = (new_size + bs - 1) // bs if new_size else 0
        body_left = int(self.headers.get("Content-Length") or -1)

        def take_body(n: int) -> bytes:
            nonlocal body_left
            data = bytearray()
            while len(data) < n:
                chunk = self.rfile.read(n - len(data))
                if not chunk:
                    break
                data.extend(chunk)
            if body_left >= 0:
                body_left -= len(data)
            return bytes(data)

        try:
            old_iter = iter(self._upstream_blocks(dav_path))
            old_next = next(old_iter, None)

            def take_old(i: int) -> bytes:
                nonlocal old_next
                while old_next is not None and old_next[0] < i:
                    old_next = next(old_iter, None)
                if old_next is not None and old_next[0] == i:
                    blk = old_next[1]
                    old_next = next(old_iter, None)
                    return blk
                raise RuntimeError(f"reuse block {i} missing in old")

            with tempfile.NamedTemporaryFile("w+b", delete=True) as tmp:
                wrote = 0
                for i in range(n_blocks):
                    need = min(bs, new_size - i * bs)
                    blk = take_old(i) if i in reuse else take_body(need)
                    if len(blk) != need:
                        raise RuntimeError(f"block {i} size mismatch")
                    tmp.write(blk)
                    wrote += len(blk)
                if wrote != new_size:
                    raise RuntimeError("size mismatch after merge")
                tmp.seek(0)

                def gen():
                    while True:
                        chunk = tmp.read(256 * 1024)
                        if not chunk:
                            break
                        yield chunk

                # 与客户端一致的安全覆盖写：临时名 PUT → MOVE 挪正
                # （直接 PUT 覆盖会触发该设备「覆盖写不截断」的损坏坑）
                tmp_path = dav_path + ".nas-sync.tmp"
                resp = self.upstream.request(
                    "PUT", self._upath(tmp_path), gen(),
                    {"Authorization": self._auth(),
                     "Content-Length": str(new_size)},
                    timeout=max(120, new_size // (1024 * 1024)) + 60)
                resp.read()
                if resp.status not in (200, 201, 204):
                    raise RuntimeError(f"upstream PUT {resp.status}")
                scheme = "https" if self.upstream.tls else "http"
                port = self.upstream.port
                netloc = self.upstream.host if (scheme == "https" and port == 443) or \
                    (scheme == "http" and port == 80) else f"{self.upstream.host}:{port}"
                dest = f"{scheme}://{netloc}{self._upath(dav_path)}"
                resp = self.upstream.request(
                    "MOVE", self._upath(tmp_path), None,
                    {"Authorization": self._auth(), "Destination": dest,
                     "Overwrite": "T"})
                resp.read()
                if resp.status not in (201, 204):
                    raise RuntimeError(f"upstream MOVE {resp.status}")
        except Exception as e:
            import traceback

            self._json(502, {"ok": False, "err": str(e)[:160],
                             "tb": traceback.format_exc()[-600:]})
            return
        self._json(200, {"ok": True, "size": new_size})

    # ---------- 新文件分片上传（/__upl，断点续传，同步助手专用） ----------

    def _upl_paths(self, dav_path: str) -> tuple[str, str]:
        """暂存文件与元数据文件路径（sha1 命名，避免特殊字符）。"""
        import hashlib
        import os
        import tempfile

        base = self.staging_dir or tempfile.gettempdir()
        key = hashlib.sha1(dav_path.encode("utf-8")).hexdigest()
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, key + ".part"), os.path.join(base, key + ".meta")

    def _upl_status(self) -> None:
        """GET /__upl/<path>?size=N&mtime=T → {"ok":true,"bs":B,"staged":M}

        声明的 (size, mtime) 与暂存元数据不一致 → 清空重传（防止改过内容的
        文件续传出错块）；staged 按整块边界给客户端续传。
        """
        import os
        import time

        from urllib.parse import parse_qs

        try:
            qs = parse_qs(self.path.partition("?")[2])
            dav_path = self._dav_path(self.path[len("/__upl"):])
            declared = qs.get("size", [""])[0] + "|" + qs.get("mtime", [""])[0]
            part, meta_path = self._upl_paths(dav_path)
            if os.path.exists(part):
                meta = ""
                if os.path.exists(meta_path):
                    with open(meta_path, encoding="utf-8") as f:
                        meta = f.read().strip()
                stale = time.time() - os.path.getmtime(part) > 7 * 86400
                if meta != declared or stale:
                    os.remove(part)
                    try:
                        os.remove(meta_path)
                    except OSError:
                        pass
            if not os.path.exists(part):
                with open(part, "wb"):
                    pass
                with open(meta_path, "w", encoding="utf-8") as f:
                    f.write(declared)
            staged = os.path.getsize(part)
            self._json(200, {"ok": True, "bs": self.BLOCK,
                             "staged": staged - staged % self.BLOCK})
        except Exception as e:
            self._json(502, {"ok": False, "err": str(e)[:120]})

    def _upl_block(self) -> None:
        """PUT /__upl/<path>?i=N —— 写第 N 块到暂存（4MiB 级单请求，永不超时）。"""
        import os

        from urllib.parse import parse_qs

        try:
            qs = parse_qs(self.path.partition("?")[2])
            idx = int(qs.get("i", [""])[0])
            bs = int(self.headers.get("X-Block-Size") or self.BLOCK)
            length = int(self.headers.get("Content-Length") or -1)
            if (idx < 0 or bs <= 0 or bs > 64 * 1024 * 1024
                    or length < 0 or length > 64 * 1024 * 1024):
                raise ValueError("bad headers")
            dav_path = self._dav_path(self.path[len("/__upl"):])
            part, _ = self._upl_paths(dav_path)
            data = self.rfile.read(length) if length else b""
            if len(data) != length:
                raise ValueError("short body")
            with open(part, "r+b" if os.path.exists(part) else "wb") as f:
                f.seek(idx * bs)
                f.write(data)
            self._json(200, {"ok": True, "i": idx, "n": len(data)})
        except Exception as e:
            self._json(502, {"ok": False, "err": str(e)[:120]})

    def _upl_finish(self) -> None:
        """POST /__upl/<path>?finish=1 —— 校验暂存完整 → 安全落盘。

        落盘沿用 _patch 的安全覆盖写：临时名 PUT → MOVE 挪正（直接 PUT 覆盖
        会触发该设备「覆盖写不截断」的损坏坑）。
        """
        import os

        try:
            new_size = int(self.headers.get("X-New-Size") or -1)
            if new_size < 0:
                raise ValueError("bad X-New-Size")
            dav_path = self._dav_path(self.path[len("/__upl"):])
            part, meta_path = self._upl_paths(dav_path)
            staged = os.path.getsize(part) if os.path.exists(part) else 0
            if staged > new_size:
                os.remove(part)          # 文件缩水，暂存作废
                self._json(409, {"ok": False, "staged": 0, "reset": True})
                return
            if staged < new_size:
                self._json(409, {"ok": False, "staged": staged})
                return

            def gen():
                with open(part, "rb") as f:
                    while True:
                        chunk = f.read(256 * 1024)
                        if not chunk:
                            break
                        yield chunk

            tmp_path = dav_path + ".nas-sync.tmp"
            resp = self.upstream.request(
                "PUT", self._upath(tmp_path), gen(),
                {"Authorization": self._auth(),
                 "Content-Length": str(new_size)},
                timeout=max(120, new_size // (1024 * 1024)) + 60)
            resp.read()
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"upstream PUT {resp.status}")
            scheme = "https" if self.upstream.tls else "http"
            port = self.upstream.port
            netloc = self.upstream.host if (scheme == "https" and port == 443) or \
                (scheme == "http" and port == 80) else f"{self.upstream.host}:{port}"
            dest = f"{scheme}://{netloc}{self._upath(dav_path)}"
            resp = self.upstream.request(
                "MOVE", self._upath(tmp_path), None,
                {"Authorization": self._auth(), "Destination": dest,
                 "Overwrite": "T"})
            resp.read()
            if resp.status not in (201, 204):
                raise RuntimeError(f"upstream MOVE {resp.status}")
            for p in (part, meta_path):
                try:
                    os.remove(p)
                except OSError:
                    pass
        except Exception as e:
            import traceback

            self._json(502, {"ok": False, "err": str(e)[:160],
                             "tb": traceback.format_exc()[-600:]})
            return
        self._json(200, {"ok": True, "size": new_size})

    def do_HEAD(self) -> None:     # noqa: N802
        self._proxy()

    def do_PUT(self) -> None:      # noqa: N802
        if self.path.startswith("/__upl/"):
            self._upl_block()
            return
        self._proxy()

    def do_DELETE(self) -> None:   # noqa: N802
        self._proxy()

    def do_MKCOL(self) -> None:    # noqa: N802
        self._proxy()

    def do_MOVE(self) -> None:     # noqa: N802
        self._proxy()

    def do_COPY(self) -> None:     # noqa: N802
        self._proxy()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._proxy()

    def _proxy(self, body: bytes | None = None) -> None:
        if body is None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in HOP and k.lower() != "host"}
        # MOVE/COPY 的 Destination 是客户端眼里的绝对地址（:5010），
        # 必须重写成上游地址，否则 nginx 视为跨主机移动直接 400
        if self.command in ("MOVE", "COPY"):
            for key in ("Destination", "destination"):
                if key in headers:
                    headers[key] = self._rewrite_destination(headers[key])
                    break
        try:
            resp = self.upstream.request(self.command, self.path, body, headers)
        except Exception as e:
            self.send_error(502, f"upstream error: {e}")
            return
        data = resp.read()
        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() not in HOP and k.lower() != "content-length":
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main() -> int:
    ap = argparse.ArgumentParser(description="MINAS WebDAV Depth:infinity 适配器 + 变更推送")
    ap.add_argument("--listen", default="0.0.0.0:5010", help="监听地址:端口")
    ap.add_argument("--upstream", default="https://127.0.0.1:5000",
                    help="NAS 本机 WebDAV 地址")
    ap.add_argument("--watch", default="",
                    help="监听的存储树（如 /pool0/data）；留空则关闭变更通道")
    args = ap.parse_args()

    up = re.match(r"^(https?)://([^:/]+)(?::(\d+))?$", args.upstream)
    if not up:
        print("upstream 格式应为 http(s)://host[:port]", file=sys.stderr)
        return 2
    scheme, host, port = up.group(1), up.group(2), int(up.group(3) or 443)
    Handler.upstream = Upstream(host, port, tls=(scheme == "https"))

    # 分片上传暂存：watch 树同级目录（同卷、不被同步、不触发 inotify）
    Handler.staging_dir = (os.path.join(os.path.dirname(args.watch.rstrip("/")),
                                        ".nas-sync-upl") if args.watch else "")

    if args.watch:
        Handler.changelog = ChangeLog()
        Watcher(args.watch, Handler.changelog).start()
        print(f"变更通道已启用：{args.watch}（inotify，事件经 /__changes 对外）", flush=True)

    listen_host, _, listen_port = args.listen.rpartition(":")
    print(f"minas_dav_expand: {args.listen} → {args.upstream} "
          f"(Depth:infinity 就地展开，其余透传)", flush=True)
    ThreadingHTTPServer((listen_host or "0.0.0.0", int(listen_port)),
                        Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
