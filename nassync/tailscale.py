"""Tailscale 本地控制：调用官方 CLI（tailscale status --json 等）。

官方客户端界面闭源改不了，但它只当后台服务用——
所有展示和操作都在我们自己的组网面板里完成。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

_WIN_PATHS = [
    r"C:\Program Files\Tailscale\tailscale.exe",
    r"C:\Program Files (x86)\Tailscale\tailscale.exe",
]


def find_cli() -> str | None:
    exe = shutil.which("tailscale")
    if exe:
        return exe
    for p in _WIN_PATHS:
        if Path(p).exists():
            return p
    return None


@dataclass
class Device:
    hostname: str
    ip: str
    online: bool
    os: str = ""
    is_self: bool = False


@dataclass
class NetStatus:
    installed: bool = False
    state: str = "Unknown"          # Running / Stopped / NeedsLogin / ...
    self_device: Device | None = None
    peers: list[Device] = field(default_factory=list)
    error: str = ""

    @property
    def connected(self) -> bool:
        return self.installed and self.state == "Running"

    def online_count(self) -> int:
        n = sum(1 for p in self.peers if p.online)
        return n + (1 if self.self_device and self.self_device.online else 0)


def _run(args: list[str], timeout: float = 12.0) -> subprocess.CompletedProcess:
    cli = find_cli()
    if not cli:
        raise RuntimeError("未安装 Tailscale")
    # GUI 程序唤起命令行工具时必须隐藏子控制台，否则每次都弹窗闪退
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run([cli, *args], capture_output=True, text=True,
                          timeout=timeout, encoding="utf-8", errors="replace",
                          **kwargs)


def fetch_status() -> NetStatus:
    st = NetStatus()
    if not find_cli():
        st.installed = False
        st.state = "NotInstalled"
        return st
    st.installed = True
    try:
        proc = _run(["status", "--json"])
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
        st.error = str(e)
        return st
    if proc.returncode != 0 and not proc.stdout:
        st.error = (proc.stderr or "tailscale status 失败").strip()[:80]
        return st
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        st.error = "无法解析 Tailscale 状态"
        return st

    st.state = data.get("BackendState") or "Unknown"
    self_raw = data.get("Self") or {}
    if self_raw:
        st.self_device = Device(
            hostname=self_raw.get("HostName") or "本机",
            ip=(self_raw.get("TailscaleIPs") or [""])[0],
            online=bool(self_raw.get("Online")),
            os=self_raw.get("OS") or "",
            is_self=True,
        )
    for peer in (data.get("Peer") or {}).values():
        if not isinstance(peer, dict):
            continue
        st.peers.append(Device(
            hostname=peer.get("HostName") or peer.get("DNSName", "").split(".")[0] or "设备",
            ip=(peer.get("TailscaleIPs") or [""])[0],
            online=bool(peer.get("Online")),
            os=peer.get("OS") or "",
        ))
    st.peers.sort(key=lambda d: (not d.online, d.hostname.lower()))
    return st


def connect(authkey: str = "") -> None:
    """tailscale up；带 authkey 时免交互登录。"""
    args = ["up"]
    if authkey:
        args.append(f"--authkey={authkey}")
    proc = _run(args, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "tailscale up 失败").strip()[:120])


def disconnect() -> None:
    proc = _run(["down"], timeout=30)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "tailscale down 失败").strip()[:120])


# ---- 带缓存的查询（UI 轮询用，避免频繁起进程） ----
cache: dict = {"at": 0.0, "status": NetStatus()}
_cache_lock = threading.Lock()
CACHE_TTL = 25.0


def status_cached(refresh: bool = False) -> NetStatus:
    with _cache_lock:
        if not refresh and time.time() - cache["at"] < CACHE_TTL:
            return cache["status"]
        st = fetch_status()
        cache.update(at=time.time(), status=st)
        return st
