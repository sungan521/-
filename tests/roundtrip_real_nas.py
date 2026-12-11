"""真实 NAS 写入往返验证：上传→下载→删除，只动一个临时小文件。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import load_config
from nassync.webdav import connect_with_fallback

cfg = load_config()
c, used = connect_with_fallback([cfg.webdav.url, cfg.webdav.url_backup],
                               cfg.webdav.username, cfg.webdav.password,
                               verify_ssl=cfg.webdav.verify_ssl)
print("连接:", used)

rel = "_同步助手测试/roundtrip.txt"
body = "nas-sync 写入往返验证 OK"

with tempfile.TemporaryDirectory() as td:
    local = Path(td) / "roundtrip.txt"
    local.write_text(body, encoding="utf-8")

    etag = c.upload(rel, local)
    print("上传 OK, etag:", (etag or "(空)")[:20])

    back = Path(td) / "back.txt"
    c.download(rel, back)
    ok = back.read_text(encoding="utf-8") == body
    print("下载比对:", "一致" if ok else "不一致!")

    c.delete("_同步助手测试")
    left = c.list_dir("")
    cleaned = not any(e.path.startswith("_同步助手测试") for e in left)
    print("清理:", "已删除" if cleaned else "残留!")

    sys.exit(0 if (ok and cleaned) else 1)
