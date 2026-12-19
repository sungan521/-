"""实验 I：LAN vs 隧道对照（未认证/带认证 PROPFIND），确认 451 只是未认证应答。

密码经 load_config() 解出，绝不打印。
"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NO_WINDOW = 0x08000000

from nassync.config import load_config  # noqa: E402

cfg = load_config()
user = cfg.webdav.username
pw = cfg.webdav.password


def curl(url, auth=None, method=None):
    args = ["curl.exe", "-k", "-m", "12", "-o", "NUL", "-sS",
            "-w", "code=%{http_code} t=%{time_total}s"]
    if method:
        args += ["-X", method, "-H", "Depth: 0"]
    if auth:
        args += ["-u", auth]
    args.append(url)
    r = subprocess.run(args, capture_output=True, text=True, timeout=25,
                       creationflags=NO_WINDOW)
    err = (r.stderr or "").strip().replace("\n", " ")[:70]
    return f"{(r.stdout or '').strip()} | {err}"


def curl_socks(url, auth=None, method=None):
    args = ["curl.exe", "--socks5-hostname", "127.0.0.1:18085",
            "-k", "-m", "12", "-o", "NUL", "-sS",
            "-w", "code=%{http_code} t=%{time_total}s"]
    if method:
        args += ["-X", method, "-H", "Depth: 0"]
    if auth:
        args += ["-u", auth]
    args.append(url)
    r = subprocess.run(args, capture_output=True, text=True, timeout=25,
                       creationflags=NO_WINDOW)
    err = (r.stderr or "").strip().replace("\n", " ")[:70]
    return f"{(r.stdout or '').strip()} | {err}"


auth = f"{user}:{pw}"
lan = "http://192.168.31.64:5010/pool0/data/"
tun = "http://nas.tail47e5b0.ts.net:5010/pool0/data/"

print("== LAN 未认证 ==")
print("  GET     ->", curl(lan))
print("  PROPFIND->", curl(lan, method="PROPFIND"))
print("== LAN 带认证 ==")
print("  PROPFIND->", curl(lan, auth=auth, method="PROPFIND"))
print("== 隧道 带认证（经 SOCKS）==")
print("  PROPFIND->", curl_socks(tun, auth=auth, method="PROPFIND"))
print("done")
