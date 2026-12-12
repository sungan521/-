"""插桩：WebDavClient 内部到底哪一步卡住。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nassync.config import load_config
from nassync.webdav import WebDavClient, WebDavError

cfg = load_config()
u = cfg.webdav.url
print("config url:", repr(u))
c = WebDavClient(u, cfg.webdav.username, cfg.webdav.password,
                 verify_ssl=cfg.webdav.verify_ssl, meta_timeout=8)
print("built url(''):", repr(c._url("")))
print("trust_env:", c.session.trust_env, "| proxies:", c.session.proxies)

t0 = time.time()
try:
    r = c.session.request("PROPFIND", c._url(""), timeout=(6, 6),
                          headers={"Depth": "0"}, data=b"<x/>")
    print(f"session.request: HTTP {r.status_code} {time.time()-t0:.1f}s")
except Exception as e:
    print(f"session.request FAIL {time.time()-t0:.1f}s {type(e).__name__}: {str(e)[:120]}")

t0 = time.time()
try:
    ok = c.ping()
    print(f"ping: {ok} {time.time()-t0:.1f}s")
except Exception as e:
    print(f"ping FAIL {time.time()-t0:.1f}s {str(e)[:120]}")
