"""真机验证：40MB 文件改 1KB+，块级上传/下载的实际表现。"""
import hashlib
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync import delta as D
from nassync.config import load_config
from nassync.webdav import connect_with_fallback

cfg = load_config()
c, used = connect_with_fallback([cfg.webdav.url], cfg.webdav.username,
                                cfg.webdav.password, verify_ssl=False)
print("连接:", used)
c.ensure_dir("_delta测试")

d = Path(tempfile.mkdtemp())
src = d / "big.bin"
payload = bytes(range(256)) * (40 * 1024 * 1024 // 256)
src.write_bytes(payload)
c.upload("_delta测试/big.bin", src)
print("首次整传 40MB: OK")

mut = bytearray(payload)
mut[2 * D.BLOCK + 1000: 2 * D.BLOCK + 3000] = b"\x7f" * 2048
src.write_bytes(bytes(mut))
md5_new = hashlib.md5(bytes(mut)).hexdigest()

sent = {}
orig = c._delta_upload


def spy(rel, lp, man, progress=None):
    sz, nh = D.hash_blocks(Path(lp))
    reuse, send = D.plan(nh, man["hashes"])
    sent["reuse"], sent["send"] = len(reuse), len(send)
    return orig(rel, lp, man, progress)


c._delta_upload = spy
t0 = time.time()
etag = c.upload("_delta测试/big.bin", src)
dt = time.time() - t0
print(f"块级上传: 返回={etag!r} 复用={sent.get('reuse')}块 传输={sent.get('send')}块 用时{dt:.1f}s")

ent = c.stat("_delta测试/big.bin")
print("远端大小:", ent.size if ent else None)

# 块级下载：本地放旧版，远端是新版
(d / "dl.bin").write_bytes(payload)
t0 = time.time()
c.download("_delta测试/big.bin", d / "dl.bin")
ok = hashlib.md5((d / "dl.bin").read_bytes()).hexdigest() == md5_new
print(f"块级下载: 用时{time.time()-t0:.1f}s 内容一致={ok}")

c.delete("_delta测试")
print("清理完成")
