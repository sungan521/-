"""内置 Tailscale：自带 tailscaled（用户态 + SOCKS5），用户零安装进组网。

设计：
- 系统已装官方 Tailscale → 借用（system 模式，不动它）
- 否则 → 启动随包分发的 tailscaled（embedded 模式）：
    * 用户态网络栈（--tun=userspace-networking）：不开系统虚拟网卡、无需管理员
    * 本地 SOCKS5 代理（127.0.0.1:1055）：同步助手的 WebDAV 流量从这里进 tailnet
    * 独立状态目录/管道/UDP 端口：与官方客户端共存互不干扰
- 认证：Auth Key 免登录（--authkey），或首次生成登录链接
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("nassync.embedded")

SOCKS_PORT = 1055
PIPE_NAME = "Tailscale-NasSync"


def _bin_dir() -> Path | None:
    """随包二进制目录（开发时在 nassync/assets/tailscale，打包后在 _MEIPASS）。"""
    p = Path(__file__).resolve().parent / "assets" / "tailscale"
    if (p / "tailscaled.exe").exists() or (p / "tailscaled").exists():
        return p
    return None


def _exe(name: str) -> str:
    if sys.platform == "win32":
        return name + ".exe"
    return name


class EmbeddedTailscale:
    """管理内置 tailscaled 的生命周期。"""

    def __init__(self, appdata_dir: Path, authkey: str = "", hostname: str = "",
                 proxy: str = ""):
        self.appdata = Path(appdata_dir)
        self.authkey = authkey
        self.hostname = hostname or "nas-sync"
        self.proxy = proxy            # 如 http://127.0.0.1:7897；控制服务器走它
        self.state_dir = self.appdata / "tsstate"
        self.log_path = self.appdata / "ts-embedded.log"
        self.mode = "none"        # system | embedded | none
        self._proc: subprocess.Popen | None = None
        self._socks = f"socks5h://127.0.0.1:{SOCKS_PORT}"

    # ---------------- 查询 ----------------

    @property
    def socks_proxy(self) -> str:
        """内置模式下 WebDAV 走的代理地址；系统模式返回空串（直连）。"""
        return self._socks if self.mode == "embedded" else ""

    def _cli(self, *args: str, timeout: float = 30.0) -> tuple[int, str]:
        from .tailscale import find_cli

        sys_cli = find_cli()
        if self.mode == "system" and sys_cli:
            cmd = [sys_cli, *args]
        else:
            bin_dir = _bin_dir()
            if bin_dir is None:
                return 1, "未找到内置 tailscale 二进制"
            sock = f"\\\\.\\pipe\\{PIPE_NAME}" if sys.platform == "win32" else str(self.state_dir / "tailscaled.sock")
            cmd = [str(bin_dir / _exe("tailscale")), f"--socket={sock}", *args]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                               creationflags=0x08000000 if sys.platform == "win32" else 0)
            return r.returncode, (r.stdout + r.stderr).strip()
        except Exception as e:
            return 1, str(e)

    def status_text(self) -> tuple[str, bool]:
        """返回 (状态描述, 是否已连接)。以 status --json 的 BackendState 为准。"""
        import json

        code, out = self._cli("status", "--json", timeout=12)
        try:
            state = (json.loads(out) or {}).get("BackendState") or ""
        except Exception:
            state = ""
        mapping = {
            "Running": ("已连接", True),
            "Starting": ("连接中…", False),
            "NeedsLogin": ("未登录", False),
            "NeedsMachineAuth": ("等待授权", False),
            "Stopped": ("已断开", False),
            "NoState": ("未登录", False),
        }
        return mapping.get(state, (state or "未知", False))

    # ---------------- 生命周期 ----------------

    def start(self) -> None:
        """按模式启动。系统已装则借用；否则起内置守护进程。"""
        from .tailscale import find_cli

        if find_cli():
            self.mode = "system"
            log.info("组网模式: 系统 Tailscale")
            self._ensure_up()
            return

        bin_dir = _bin_dir()
        if bin_dir is None:
            self.mode = "none"
            log.warning("未安装 Tailscale 且无内置二进制，组网不可用")
            return

        self.mode = "embedded"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        sock = f"\\\\.\\pipe\\{PIPE_NAME}" if sys.platform == "win32" else str(self.state_dir / "tailscaled.sock")
        args = [str(bin_dir / _exe("tailscaled")),
                "--tun=userspace-networking",
                f"--socks5-server=127.0.0.1:{SOCKS_PORT}",
                f"--statedir={self.state_dir}",
                f"--socket={sock}",
                "--port=0"]
        if sys.platform == "win32":
            args.append("--windows-mode=dev")
        logf = self.log_path.open("ab")
        flags = 0x08000000 | 0x00000200  # NO_WINDOW | DETACHED_PROCESS
        env = dict(os.environ)
        if self.proxy:
            # 控制服务器（controlplane.tailscale.com）在部分地区需走代理
            env["HTTP_PROXY"] = self.proxy
            env["HTTPS_PROXY"] = self.proxy
            env["NO_PROXY"] = "127.0.0.1,localhost"
        try:
            self._proc = subprocess.Popen(args, stdout=logf, stderr=logf, env=env,
                                          creationflags=flags if sys.platform == "win32" else 0)
            log.info("组网模式: 内置 Tailscale（PID %s）", self._proc.pid)
        except Exception as e:
            self.mode = "none"
            log.warning("内置 tailscaled 启动失败: %r", e)
            return
        finally:
            logf.close()
        self._ensure_up()

    def _ensure_up(self) -> None:
        for _ in range(20):   # 等守护进程就绪
            code, out = self._cli("status", timeout=8)
            if "NoState" not in out and code == 0 or "Logged out" in out:
                break
            time.sleep(1)
        code, out = self._cli("status", timeout=8)
        if "Logged out" in out or "NoState" in out:
            up_args = ["up", "--accept-dns=false"]
            if self.hostname:
                up_args.append(f"--hostname={self.hostname}")
            if self.authkey:
                up_args.append(f"--authkey={self.authkey}")
            c2, o2 = self._cli(*up_args, timeout=120)
            log.info("tailscale up: %s %s", c2, o2[:120])

    def stop(self) -> None:
        if self.mode == "embedded" and self._proc is not None:
            try:
                self._cli("down", timeout=10)
            except Exception:
                pass
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None
        self.mode = "none"
