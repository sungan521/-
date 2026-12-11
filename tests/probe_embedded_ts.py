"""原理验证：用户态 tailscaled + SOCKS5 → 经 tailnet 访问 NAS。

独立命名管道/UDP 端口/状态目录，不干扰系统已装的 Tailscale。
"""
import subprocess
import sys
import time
from pathlib import Path

BIN = Path("nassync/assets/tailscale")
STATE = Path("C:/Users/sunga/AppData/Local/Temp/ts_embed_test")
STATE.mkdir(parents=True, exist_ok=True)
PIPE = r"\\.\pipe\Tailscale-NasSyncTest"
SOCKS = "127.0.0.1:11055"
AUTHKEY = "tskey-auth-ktoDqMawRy11CNTRL-qbN467w8jh8eTLTbwyYkh8ZJVzcPXwSCT"

print("① 启动用户态 tailscaled（userspace + SOCKS5）...")
d = subprocess.Popen(
    [str(BIN / "tailscaled.exe"),
     "--tun=userspace-networking",
     f"--socks5-server={SOCKS}",
     f"--statedir={STATE}",
     f"--socket={PIPE}",
     "--port=0",
     "--windows-mode=dev"],
    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
time.sleep(3)
if d.poll() is not None:
    print("tailscaled 启动失败:", d.stderr.read().decode(errors="replace")[:400])
    sys.exit(1)
print("   tailscaled 已运行 (PID", d.pid, ")")

def ts(*args):
    r = subprocess.run([str(BIN / "tailscale.exe"), f"--socket={PIPE}", *args],
                       capture_output=True, text=True, timeout=90)
    return r.returncode, (r.stdout + r.stderr).strip()

print("② 注册入网（authkey，免登录）...")
code, out = ts("up", f"--authkey={AUTHKEY}", "--hostname=nas-sync-embedded-test")
print("   up:", code, out[:160])
code, out = ts("status")
print("   status:", out[:300])

print("③ 通过 SOCKS5 访问 NAS（tailnet 通道）...")
import socket
import socks  # pysocks
s = socks.socksocket()
s.set_proxy(socks.SOCKS5, "127.0.0.1", 11055, rdns=True)
s.settimeout(20)
try:
    s.connect(("nas.tail47e5b0.ts.net", 443))
    print("   SOCKS5 → nas.tail47e5b0.ts.net:443  连接成功 ✓")
    s.close()
except Exception as e:
    print("   SOCKS5 失败:", e)

print("④ 清理测试进程...")
code, out = ts("logout")
d.terminate()
print("   done:", out[:80])
