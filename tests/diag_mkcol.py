"""诊断：新建文件夹（MKCOL）在根目录和子目录分别什么结果。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import load_config
from nassync.webdav import WebDavClient

cfg = load_config()
c = WebDavClient(cfg.webdav.url, cfg.webdav.username, cfg.webdav.password,
                 verify_ssl=cfg.webdav.verify_ssl)

import requests


def probe(label, rel):
    resp = c._request("MKCOL", rel)
    print(f"[{label}] MKCOL {rel!r} -> HTTP {resp.status_code}")
    if resp.status_code not in (200, 201, 204, 405):
        print("   body:", (resp.text or "")[:200])
    if resp.status_code in (200, 201, 204, 405):
        # 405 = 已存在，也算「建目录机制可用」
        d = c._request("DELETE", rel)
        print(f"   cleanup DELETE -> HTTP {d.status_code}")
    return resp.status_code


probe("根目录", "nas-sync-诊断目录")
probe("子目录内", "小窝相册/nas-sync-诊断目录")

# 顺带确认 list_dir 的父目录可读
entries = c.list_dir("小窝相册")
print("小窝相册 条目数:", len(entries))
