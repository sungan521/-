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

SOCKS_PORT = 18085   # 避开常见本地代理端口（1080/7897/1055…），防止与用户代理撞车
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
        self._keepalive: subprocess.Popen | None = None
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
        """返回 (状态描述, 是否已连接)。复用 status_cached，不重复起子进程。"""
        from . import tailscale as ts

        st = ts.status_cached()
        mapping = {
            "Running": ("已连接", True),
            "Starting": ("连接中…", False),
            "NeedsLogin": ("未登录", False),
            "NeedsMachineAuth": ("等待授权", False),
            "Stopped": ("已断开", False),
            "NoState": ("未登录", False),
        }
        return mapping.get(st.state, (st.state or "未知", False))

    # ---------------- 生命周期 ----------------

    def start(self) -> None:
        """按模式启动。系统守护进程可用则借用；否则起内置守护进程。"""
        from .tailscale import find_cli

        cli = find_cli()
        if cli:
            # 有 CLI 不等于守护进程在跑（如只装了命令行没启动服务），必须实测
            try:
                r = subprocess.run([cli, "status"], capture_output=True, text=True,
                                   timeout=8)
                probe = (r.stdout + r.stderr).lower()
            except Exception:
                probe = "failed to connect"
            if "failed to connect" not in probe:
                self.mode = "system"
                log.info("组网模式: 系统 Tailscale")
                self._ensure_up()
                return
            log.info("系统 tailscale CLI 存在但守护进程未运行，改用内置模式")

        bin_dir = _bin_dir()
        if bin_dir is None:
            self.mode = "none"
            log.warning("未安装 Tailscale 且无内置二进制，组网不可用")
            return

        self.mode = "embedded"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        sock = f"\\\\.\\pipe\\{PIPE_NAME}" if sys.platform == "win32" else str(self.state_dir / "tailscaled.sock")
        # 守护进程日志超 2MB 轮转，防止无限膨胀
        try:
            if self.log_path.exists() and self.log_path.stat().st_size > 2 * 1024 * 1024:
                self.log_path.replace(Path(str(self.log_path) + ".1"))
        except OSError:
            pass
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
        # 控制服务器在部分地区需走代理（格式如 http://127.0.0.1:7897）；
        # 防呆：无 scheme 的地址 Go 不认、指向内置 SOCKS 自己的（自引用）不能用
        if self.proxy and "://" in self.proxy and not self.proxy.endswith(f":{SOCKS_PORT}"):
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
        from . import tailscale as ts_mod
        ts_mod.set_embedded_cli([str(bin_dir / _exe("tailscale")), f"--socket={sock}"])
        self._start_keepalive(bin_dir, sock)
        self._ensure_up()

    def _start_keepalive(self, bin_dir: Path, sock: str) -> None:
        """常驻一条 LocalAPI 连接（debug daemon-logs 流）。

        Windows 非管理员跑 tailscaled 必须 --windows-mode=dev，而 dev 模式把
        守护生命周期挂在客户端连接上：最后一个客户端断开即掉线（tailscale up
        一次性命令退出就会触发，登录/路由随之被拆掉）。等价 GUI 的做法就是
        常挂一个客户端——没有它内置模式会反复掉线，SOCKS 永远不通。
        """
        if sys.platform != "win32":
            return  # macOS/类 Unix 的 dev 守护无此生命周期问题
        try:
            self._keepalive = subprocess.Popen(
                [str(bin_dir / _exe("tailscale")), f"--socket={sock}",
                 "debug", "daemon-logs"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=0x08000000 | 0x00000200)
        except Exception as e:
            log.warning("组网常驻连接启动失败（内置模式可能随 CLI 退出掉线）: %r", e)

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
            if self._keepalive is not None:
                try:
                    self._keepalive.terminate()
                except Exception:
                    pass
                self._keepalive = None
            try:
                self._cli("down", timeout=10)
            except Exception:
                pass
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None
        from . import tailscale as ts_mod
        ts_mod.set_embedded_cli(None)
        self.mode = "none"
