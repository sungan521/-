"""集成验证：适配器 + 客户端 walk 的三种场景。"""
import http.client
import os
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_DEPLOY_PY = __import__("pathlib").Path(__file__).resolve().parents[1] / "deploy" / "minas_dav_expand.py"
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

PROPFIND_BODY = (b'<?xml version="1.0" encoding="utf-8"?>'
                 b'<d:propfind xmlns:d="DAV:"><d:prop>'
                 b'<d:resourcetype/><d:getcontentlength/><d:getlastmodified/>'
                 b'<d:getetag/></d:prop></d:propfind>')

# ---- 本地假目录树：a/x.txt, a/b/y.txt, c/z.txt ----
ROOT = Path(tempfile.mkdtemp())
for p in ["a/x.txt", "a/b/y.txt", "c/z.txt"]:
    f = ROOT / p
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("hello")

MODE = {"infinity": "403"}   # 403 | expand | collapse


class MockDav(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _href(self, rel):
        return "/" + rel if rel else "/"

    def _entry_xml(self, rel, is_dir, size):
        href = self._href(rel)
        rt = "<d:collection/>" if is_dir else ""
        return (f'<d:response><d:href>{href}</d:href><d:propstat><d:prop>'
                f'<d:resourcetype>{rt}</d:resourcetype>'
                f'<d:getcontentlength>{size}</d:getcontentlength>'
                f'<d:getlastmodified>Thu, 01 Jan 2026 00:00:00 GMT</d:getlastmodified>'
                f'<d:getetag>"e{size}"</d:getetag>'
                f'</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>')

    def _list(self, rel):
        base = ROOT / rel if rel else ROOT
        items = [("", True, 0)]
        if base.exists():
            for child in sorted(base.iterdir()):
                r = f"{rel}/{child.name}" if rel else child.name
                items.append((r, child.is_dir(), child.stat().st_size if child.is_file() else 0))
        return items

    def do_PROPFIND(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        depth = (self.headers.get("Depth") or "infinity").lower()
        rel = self.path.strip("/")
        if depth == "infinity":
            mode = MODE["infinity"]
            if mode == "403":
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if mode == "collapse":
                items = self._list(rel)          # 只回一层
            else:
                items = []
                stack = [rel]
                while stack:
                    d = stack.pop()
                    for r, is_dir, sz in self._list(d):
                        if r == "":
                            r = d
                            items.append((r, True, 0))
                            continue
                        items.append((r, is_dir, sz))
                        if is_dir:
                            stack.append(r)
        else:
            items = self._list(rel)
        body = ('<?xml version="1.0" encoding="utf-8"?>'
                '<D:multistatus xmlns:D="DAV:" xmlns:d="DAV:">' +
                "".join(self._entry_xml(r, d, s) for r, d, s in items) +
                '</D:multistatus>').encode()
        self.send_response(207)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", 0), MockDav)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

# ---- 起适配器 ----
adapter = subprocess.Popen(
    [sys.executable, str(_DEPLOY_PY),
     "--listen", "127.0.0.1:0" if False else "127.0.0.1:5019",
     "--upstream", f"http://127.0.0.1:{port}"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.0)

from nassync.webdav import WebDavClient, WebDavError  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok = ok and cond
    print(f"[{name}] {'PASS' if cond else 'FAIL'}")


# 场景 A：直连拒绝 infinity 的上游 → 回退逐目录，结果应完整
MODE["infinity"] = "403"
c = WebDavClient(f"http://127.0.0.1:{port}", verify_ssl=False, meta_timeout=5)
entries, complete = c.walk("")
check("A 拒绝infinity→回退仍完整", complete and len([k for k in entries if not entries[k].is_dir]) == 3)

# 场景 B：走适配器 → infinity 快路径，结果应完整
c2 = WebDavClient("http://127.0.0.1:5019", verify_ssl=False, meta_timeout=8)
fast = c2._walk_infinity("")
check("B 适配器快路径", fast is not None and len([k for k in fast if not fast[k].is_dir]) == 3)
e2, ok2 = c2.walk("")
check("B walk 走快路径且完整", ok2 and len([k for k in e2 if not e2[k].is_dir]) == 3)

# 场景 C：上游把 infinity 折叠成一层 → 防呆必须拒绝并回退
MODE["infinity"] = "collapse"
c3 = WebDavClient(f"http://127.0.0.1:{port}", verify_ssl=False, meta_timeout=5)
got = c3._walk_infinity("")
check("C 伪递归被识破", got is None)
e3, ok3 = c3.walk("")
check("C 回退后完整", ok3 and len([k for k in e3 if not e3[k].is_dir]) == 3)

adapter.terminate()
srv.shutdown()
print("全部通过" if ok else "有用例失败")
sys.exit(0 if ok else 1)
