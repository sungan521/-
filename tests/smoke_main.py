"""全链路冒烟：本地 WebDAV 假 NAS + main.py --once。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
nas = tmp / "nasroot"; nas.mkdir()
local = tmp / "local"; local.mkdir()
appdata = tmp / "appdata"; appdata.mkdir()
(local / "note.txt").write_text("从本地同步上去", encoding="utf-8")
(nas / "smoke").mkdir()
(nas / "smoke" / "from_nas.txt").write_text("从 NAS 同步下来", encoding="utf-8")

from wsgidav.wsgidav_app import WsgiDAVApp
from cheroot import wsgi as cheroot_wsgi

app = WsgiDAVApp({
    "provider_mapping": {"/": str(nas)},
    "simple_dc": {"user_mapping": {"*": True}},
    "verbose": 0, "accept_basic": True, "accept_digest": False, "anonymous": True,
})
server = cheroot_wsgi.Server(("127.0.0.1", 47993), app)
threading.Thread(target=server.start, daemon=True).start()
time.sleep(0.5)

os.environ["APPDATA"] = str(appdata)
cfgdir = appdata / "nas-sync"; cfgdir.mkdir(parents=True, exist_ok=True)
(cfgdir / "config.json").write_text(json.dumps({
    "webdav": {"url": "http://127.0.0.1:47993", "username": "", "password_obf": ""},
    "pairs": [{"local_path": str(local), "remote_path": "/smoke", "enabled": True}],
    "interval_seconds": 60, "autostart": False,
}, ensure_ascii=False), encoding="utf-8")

env = dict(os.environ, APPDATA=str(appdata))
r = subprocess.run([sys.executable, "main.py", "--once"],
                   capture_output=True, text=True, env=env, encoding="utf-8")
print(r.stdout[-800:])
if r.stderr:
    print("STDERR:", r.stderr[-500:])
print("exit:", r.returncode)

up_ok = (nas / "smoke" / "note.txt").exists()
down_ok = (local / "from_nas.txt").exists()
print("upload ->", up_ok, "| download ->", down_ok)
server.stop()
sys.exit(0 if (r.returncode == 0 and up_ok and down_ok) else 1)
