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

# 内置模式下由 EmbeddedTailscale 注册 [tailscale, --socket=...] 前缀，
# 让状态查询/连接/断开全部落到内置守护进程而不是系统 CLI
_embedded_cmd: list[str] | None = None


def set_embedded_cli(prefix: list[str] | None) -> None:
    global _embedded_cmd
    _embedded_cmd = prefix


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
    if _embedded_cmd:
        cmd = [*_embedded_cmd, *args]
    else:
        cli = find_cli()
        if not cli:
            raise RuntimeError("未安装 Tailscale")
        cmd = [cli, *args]
    # GUI 程序唤起命令行工具时必须隐藏子控制台，否则每次都弹窗闪退
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout, encoding="utf-8", errors="replace",
                          **kwargs)


def fetch_status() -> NetStatus:
    st = NetStatus()
    if not _embedded_cmd and not find_cli():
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


def _login_via_browser(timeout: float = 180.0) -> None:
    """打开官方登录链接等用户在浏览器完成授权（authkey 失效时的回退）。"""
    import re
    import webbrowser

    if _embedded_cmd:
        cmd = [*_embedded_cmd, "login"]
    else:
        cli = find_cli()
        if not cli:
            raise RuntimeError("未安装 Tailscale")
        cmd = [cli, "login"]
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", **kwargs)
    urls: list[str] = []

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            m = re.search(r"https://login\.tailscale\.com/\S+", line)
            if m:
                urls.append(m.group(0))

    threading.Thread(target=reader, daemon=True).start()
    for _ in range(30):            # 最多等 15s 拿到登录链接
        if urls or proc.poll() is not None:
            break
        time.sleep(0.5)
    if urls:
        webbrowser.open(urls[0])
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError("登录等待超时，请重新点「连接」") from None
    if proc.returncode != 0:
        raise RuntimeError("浏览器登录未完成，请在打开的页面完成授权后重试")


def connect(authkey: str = "") -> None:
    """登录并连接。优先 authkey 免交互；密钥缺失/失效时回退浏览器授权。"""
    if not authkey:
        try:
            from .config import load_config

            authkey = load_config().ts_authkey
        except Exception:
            authkey = ""
    if authkey:
        proc = _run(["up", "--accept-dns=false", f"--authkey={authkey}",
                     "--timeout=25s"], timeout=40)
        if proc.returncode == 0:
            return
        key_err = (proc.stderr or proc.stdout or "tailscale up 失败").strip()
        try:
            _login_via_browser()
            return
        except RuntimeError as e:
            raise RuntimeError(f"{key_err[:80]}；{e}") from None
    _login_via_browser()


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
