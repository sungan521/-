"""走产品代码路径的登录验证（打印 up/login 的真实输出）。"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nassync.tailscale as ts_mod

ts_mod.find_cli = lambda: None
import nassync.tailscale_embedded as tse

AUTH = "tskey-auth-ktoDqMawRy11CNTRL-qbN467w8jh8eTLTbwyYkh8ZJVzcPXwSCT"

emb = tse.EmbeddedTailscale(Path(tempfile.mkdtemp()), authkey=AUTH,
                            hostname="nas-sync-embedded-5")
emb.start()
print("mode:", emb.mode)
time.sleep(2)
print("① status:", emb._cli("status", timeout=15))
print("② login --authkey:")
c, o = emb._cli("login", f"--authkey={AUTH}", timeout=90)
print("   exit:", c, "| out:", o[:400])
time.sleep(8)
print("③ status --json:")
c, o = emb._cli("status", "--json", timeout=15)
try:
    d = json.loads(o)
    print("   BackendState:", d.get("BackendState"),
          "| Self:", (d.get("Self") or {}).get("HostName"),
          (d.get("Self") or {}).get("TailscaleIPs"))
except Exception:
    print("   raw:", o[:300])
emb.stop()
