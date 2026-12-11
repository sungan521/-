"""内置 Tailscale 生产代码的端到端验证（强制 embedded 模式）。"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nassync.tailscale as ts_mod
import nassync.tailscale_embedded as tse

ts_mod.find_cli = lambda: None          # 强制走内置路径
AUTHKEY = "tskey-auth-ktoDqMawRy11CNTRL-qbN467w8jh8eTLTbwyYkh8ZJVzcPXwSCT"

appdata = Path(tempfile.mkdtemp())
emb = tse.EmbeddedTailscale(appdata, authkey=AUTHKEY, hostname="nas-sync-embedded-2")

print("① 启动内置 tailscaled ...")
emb.start()
print("   mode =", emb.mode, "| socks =", emb.socks_proxy)
for i in range(12):
    st, ok = emb.status_text()
    print(f"   [{i}] 状态: {st}")
    if ok:
        break
    time.sleep(5)

print("② 经 SOCKS5 连 NAS（真证书域名）...")
import socks
s = socks.socksocket()
s.set_proxy(socks.SOCKS5, "127.0.0.1", tse.SOCKS_PORT, rdns=True)
s.settimeout(25)
try:
    s.connect(("nas.tail47e5b0.ts.net", 443))
    print("   SOCKS5 → nas.tail47e5b0.ts.net:443  ✓ 连通")
    s.close()
except Exception as e:
    print("   ✗ 失败:", e)

print("③ requests 走代理拉 WebDAV（全链路）...")
import requests
try:
    r = requests.get("https://nas.tail47e5b0.ts.net/pool0/data/家庭云盘/",
                     auth=("u625306858",
                           "1~3Wx11g0425@o9D#XFRSV6BZfuSm@RnOT69U6o$9q(_P4AE!2iFXn4JDyoZm29+"),
                     proxies={"https": emb.socks_proxy, "http": emb.socks_proxy},
                     verify=True, timeout=25)
    print("   WebDAV PROPFIND 状态:", r.status_code, "（207/200 即全链路通）")
except Exception as e:
    print("   ✗ 失败:", str(e)[:120])

print("④ 清理 ...")
emb.stop()
print("   done")
