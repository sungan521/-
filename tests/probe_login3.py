"""决定性测试：内置 tailscaled 带代理登录 → Running + 100.x IP。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nassync.tailscale as ts_mod

ts_mod.find_cli = lambda: None
import nassync.tailscale_embedded as tse

emb = tse.EmbeddedTailscale(
    Path("C:/Users/sunga/AppData/Local/Temp/tsdbg2"),
    authkey="tskey-auth-ktoDqMawRy11CNTRL-qbN467w8jh8eTLTbwyYkh8ZJVzcPXwSCT",
    hostname="nas-sync-embedded-7",
    proxy="http://127.0.0.1:7897",
)
emb.start()
print("mode:", emb.mode)
for i in range(15):
    st, ok = emb.status_text()
    code, out = emb._cli("status", "--json", timeout=12)
    try:
        d = json.loads(out)
        ip = (d.get("Self") or {}).get("TailscaleIPs")
    except Exception:
        ip = None
    print(f"  [{i}] {st}  IP={ip}")
    if ok:
        break
    time.sleep(4)

print("SOCKS5 独立验证（连 NAS 的 tailnet 443）...")
import socks
s = socks.socksocket()
s.set_proxy(socks.SOCKS5, "127.0.0.1", tse.SOCKS_PORT, rdns=True)
s.settimeout(25)
try:
    s.connect(("nas.tail47e5b0.ts.net", 443))
    print("  ✓ 连通")
    s.close()
except Exception as e:
    print("  ✗", e)
emb.stop()
