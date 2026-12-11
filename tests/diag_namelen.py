"""验证 NAS 对超长文件名的处理：找出 500 的确切阈值。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import load_config
from nassync.webdav import connect_with_fallback

cfg = load_config()
client, used = connect_with_fallback([cfg.webdav.url, cfg.webdav.url_backup],
                                     cfg.webdav.username, cfg.webdav.password,
                                     verify_ssl=False)
print("连接:", used)
client.ensure_dir("_长度测试")

import tempfile
tmp = Path(tempfile.mkdtemp())

# 逐步加长中文文件名（中文 = 3 字节 UTF-8）
for n_chars in (40, 60, 70, 75, 80, 85, 90, 120):
    name = ("测试文件名" * 40)[:n_chars] + ".txt"
    nbytes = len(name.encode("utf-8"))
    local = tmp / "t.txt"
    local.write_text("x", encoding="utf-8")
    rel = f"_长度测试/{name}"
    try:
        client.upload(rel, local)
        print(f"  {n_chars} 字 / {nbytes} 字节: 上传 OK")
        client.delete(rel)
    except Exception as e:
        print(f"  {n_chars} 字 / {nbytes} 字节: 失败 -> {str(e)[:60]}")

client.delete("_长度测试")
print("测试完毕")
