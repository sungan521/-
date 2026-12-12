#!/usr/bin/env python3
"""minas_dav_expand —— 小米智能存储（MINAS）WebDAV 的 Depth:infinity 适配器。

背景：设备的 WebDAV 是 nginx/1.24.0 + dav-ext 模块，对 PROPFIND 的
Depth:infinity 直接 403 拒绝（模块没有实现递归列目录，也没有开关），
导致同步助手每轮要发几百次逐目录请求（弱 CPU 上要一分多钟）。

本适配器跑在 NAS 本机上（SSH 部署）：
  - 对外（局域网/tailnet）在 --port（默认 5010）提供 WebDAV；
  - 收到 Depth:infinity 的 PROPFIND 时，走本机回环对上游逐目录递归展开，
    合并成一个 207 响应返回 —— 几百次隧道往返变成一次；
  - 其余请求（GET/PUT/MKCOL/DELETE/MOVE/Depth:1 PROPFIND…）原样转发。

对 NAS 的影响：只读递归 + 一个合并 XML 的内存尖峰（约 5-10MB），
不写盘、不动系统 nginx、随停随删，完全可回退。

用法（在 NAS 上）：
  python3 minas_dav_expand.py                      # 默认 5010 → https://127.0.0.1:5000
  python3 minas_dav_expand.py --port 5010 --upstream https://127.0.0.1:5000

然后把同步助手的 NAS 地址端口从 5000 改成 5010 即可。
"""

from __future__ import annotations

import argparse
import http.client
import re
import ssl
import sys
import threading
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


class Upstream:
    """到 NAS 本机 WebDAV 的 keep-alive 连接（每线程一条）。"""

    def __init__(self, host: str, port: int, tls: bool):
        self.host, self.port, self.tls = host, port, tls
        self.ctx = ssl._create_unverified_context() if tls else None

    def request(self, method: str, path: str, body: bytes | None,
                headers: dict[str, str]):
        conn = getattr(_local, "conn", None)
        if conn is None:
            if self.tls:
                conn = http.client.HTTPSConnection(self.host, self.port,
                                                   context=self.ctx, timeout=60)
            else:
                conn = http.client.HTTPConnection(self.host, self.port, timeout=60)
            _local.conn = conn
        try:
            conn.request(method, path, body=body, headers=headers)
            return conn.getresponse()
        except (http.client.HTTPException, OSError):
            conn.close()
            if self.tls:
                conn = http.client.HTTPSConnection(self.host, self.port,
                                                   context=self.ctx, timeout=60)
            else:
                conn = http.client.HTTPConnection(self.host, self.port, timeout=60)
            _local.conn = conn
            conn.request(method, path, body=body, headers=headers)
            return conn.getresponse()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "minas-dav-expand/1.0"
    upstream: Upstream = None  # 由 main 注入

    # ---------- 递归展开 ----------

    def _propfind_one(self, path: str, auth: str) -> bytes:
        resp = self.upstream.request(
            "PROPFIND", path, PROPFIND_BODY,
            {"Depth": "1", "Content-Type": "application/xml",
             "Content-Length": str(len(PROPFIND_BODY)),
             **({"Authorization": auth} if auth else {})})
        return resp.read()

    def _expand(self, root_path: str, auth: str) -> bytes:
        responses: list[bytes] = []
        queue = [root_path]
        seen = 0
        while queue:
            path = queue.pop(0)
            try:
                raw = self._propfind_one(path, auth)
                doc = ET.fromstring(raw)
            except Exception:
                continue
            for el in list(doc):
                if not el.tag.endswith("}response"):
                    continue
                href = None
                for c in el:
                    if c.tag.endswith("}href") and c.text:
                        href = c.text
                        break
                responses.append(ET.tostring(el, encoding="utf-8"))
                if href is None:
                    continue
                is_col = any(
                    gc.tag.endswith("}collection")
                    for p in el.iter() if p.tag.endswith("}resourcetype")
                    for gc in list(p)
                )
                if is_col and href.rstrip("/") != root_path.rstrip("/") \
                        and seen < 20000:
                    seen += 1
                    queue.append(href)
        merged = (b'<?xml version="1.0" encoding="utf-8"?>'
                  b'<D:multistatus xmlns:D="DAV:">' + b"".join(responses) +
                  b'</D:multistatus>')
        return merged

    # ---------- 请求入口 ----------

    def _auth(self) -> str:
        return self.headers.get("Authorization", "")

    def do_PROPFIND(self) -> None:  # noqa: N802
        depth = (self.headers.get("Depth") or "infinity").strip().lower()
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if depth == "infinity":
            try:
                body = self._expand(self.path, self._auth())
            except Exception as e:
                self.send_error(502, f"expand failed: {e}")
                return
            self.send_response(207)
            self.send_header("Content-Type", 'application/xml; charset="utf-8"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._proxy()

    def do_GET(self) -> None:      # noqa: N802
        self._proxy()

    def do_HEAD(self) -> None:     # noqa: N802
        self._proxy()

    def do_PUT(self) -> None:      # noqa: N802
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

    def _proxy(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in HOP and k.lower() != "host"}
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
    ap = argparse.ArgumentParser(description="MINAS WebDAV Depth:infinity 适配器")
    ap.add_argument("--listen", default="0.0.0.0:5010", help="监听地址:端口")
    ap.add_argument("--upstream", default="https://127.0.0.1:5000",
                    help="NAS 本机 WebDAV 地址")
    args = ap.parse_args()

    up = re.match(r"^(https?)://([^:/]+)(?::(\d+))?$", args.upstream)
    if not up:
        print("upstream 格式应为 http(s)://host[:port]", file=sys.stderr)
        return 2
    scheme, host, port = up.group(1), up.group(2), int(up.group(3) or 443)
    Handler.upstream = Upstream(host, port, tls=(scheme == "https"))

    listen_host, _, listen_port = args.listen.rpartition(":")
    print(f"minas_dav_expand: {args.listen} → {args.upstream} "
          f"(Depth:infinity 就地展开，其余透传)", flush=True)
    ThreadingHTTPServer((listen_host or "0.0.0.0", int(listen_port)),
                        Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
