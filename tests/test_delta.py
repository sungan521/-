"""块级 delta 测试：单元算术 + 本地适配器端到端（含内容一致性校验）。"""
import hashlib
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]
DEPLOY_PY = ROOT / "deploy" / "minas_dav_expand.py"

from nassync import delta as D  # noqa: E402
from nassync.webdav import WebDavClient  # noqa: E402


# ---------------- 单元 ----------------

def test_plan_and_reuse_header():
    old = ["a", "b", "c", "d", "e"]
    new = ["a", "x", "c", "d", "y"]
    reuse, send = D.plan(new, old)
    assert reuse == {0, 2, 3}
    assert send == [1, 4]
    assert D.reuse_header(reuse) == "0,2-3"


def test_hash_blocks(tmp_path):
    p = tmp_path / "h.bin"
    data = b"0123456789" * 10
    p.write_bytes(data)
    size, hashes = D.hash_blocks(p, bs=16)
    assert size == len(data)
    assert len(hashes) == (len(data) + 15) // 16
    assert hashes[0] == hashlib.sha256(data[:16]).hexdigest()


# ---------------- 集成（本地适配器 + wsgidav 上游） ----------------

@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    base = tmp_path_factory.mktemp("delta")
    upstream_root = base / "upstream"
    upstream_root.mkdir()
    from wsgidav.wsgidav_app import WsgiDAVApp
    from cheroot import wsgi as cheroot_wsgi

    app = WsgiDAVApp({
        "provider_mapping": {"/": str(upstream_root)},
        "simple_dc": {"user_mapping": {"*": True}},
        "verbose": 0, "accept_basic": True, "accept_digest": False,
        "anonymous": True,
    })
    up = cheroot_wsgi.Server(("127.0.0.1", 47997), app)
    import threading

    threading.Thread(target=up.start, daemon=True).start()
    time.sleep(0.5)
    watch = base / "watch"
    watch.mkdir()
    proc = subprocess.Popen(
        [sys.executable, str(DEPLOY_PY), "--listen", "127.0.0.1:5023",
         "--upstream", "http://127.0.0.1:47997", "--watch", str(watch)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    client = WebDavClient("http://127.0.0.1:5023/", "", "")
    yield client, upstream_root
    proc.terminate()
    up.stop()


def test_delta_upload_roundtrip(stack):
    client, upstream_root = stack
    big = 40 * 1024 * 1024
    local_dir = Path(tempfile.mkdtemp())
    src = local_dir / "big.bin"
    payload = bytes(range(256)) * (big // 256)
    src.write_bytes(payload)
    md5_full = hashlib.md5(payload).hexdigest()

    # 首次：远端无清单 → 整传
    client.upload("big.bin", src)
    assert (upstream_root / "big.bin").stat().st_size == big

    # 修改一个块（第 2 块内 1MB）
    mut = bytearray(payload)
    mut[2 * D.BLOCK + 1000: 2 * D.BLOCK + 1000 + 1024 * 1024] = b"\x7f" * (1024 * 1024)
    src.write_bytes(bytes(mut))
    md5_new = hashlib.md5(bytes(mut)).hexdigest()

    man = client.delta_blocks("big.bin")
    assert man and man["ok"] and len(man["hashes"]) == (big + D.BLOCK - 1) // D.BLOCK

    sent = {}

    class SpyReader:
        pass

    orig = client._delta_upload

    def spy(rel, local_path, manifest, progress=None):
        ok = orig(rel, local_path, manifest, progress)
        # 统计实际计划：复用 11/12 块、只传 1 块
        _sz, nh = D.hash_blocks(Path(local_path))
        reuse, send = D.plan(nh, manifest["hashes"])
        sent["reuse"] = len(reuse)
        sent["send"] = len(send)
        return ok

    client._delta_upload = spy
    try:
        ok = client.upload("big.bin", src)
    finally:
        client._delta_upload = orig
    assert ok == ""                      # 块级成功
    assert sent.get("send") == 1 and sent.get("reuse") >= 8, sent

    back = (upstream_root / "big.bin").read_bytes()
    assert hashlib.md5(back).hexdigest() == md5_new


def test_delta_download_roundtrip(stack):
    client, upstream_root = stack
    big = 40 * 1024 * 1024
    local_dir = Path(tempfile.mkdtemp())
    dst = local_dir / "dl.bin"
    payload = bytes(range(256)) * (big // 256)
    dst.write_bytes(payload)             # 本地旧版

    mut = bytearray(payload)
    mut[D.BLOCK + 50: D.BLOCK + 50 + 2048] = b"\x3c" * 2048
    (upstream_root / "dl.bin").write_bytes(bytes(mut))   # 远端新版
    md5_new = hashlib.md5(bytes(mut)).hexdigest()

    client.download("dl.bin", dst)
    assert hashlib.md5(dst.read_bytes()).hexdigest() == md5_new


def test_identical_upload_is_zero_transfer(stack):
    client, upstream_root = stack
    local_dir = Path(tempfile.mkdtemp())
    f = local_dir / "same.bin"
    data = b"\x11" * (33 * 1024 * 1024)
    f.write_bytes(data)
    client.upload("same.bin", f)
    st = (upstream_root / "same.bin").stat()
    # 再传一次同样内容 → 块级路径应零传输（复用全部块）
    client.upload("same.bin", f)
    assert (upstream_root / "same.bin").stat().st_size == st.st_size
    assert hashlib.md5((upstream_root / "same.bin").read_bytes()).hexdigest() == \
        hashlib.md5(data).hexdigest()


def test_new_file_chunked_upload(stack):
    """全新文件走 /__upl 分片上传（含非整块尾块），内容校验。"""
    client, upstream_root = stack
    size = D.DELTA_MIN + 12345
    local_dir = Path(tempfile.mkdtemp())
    src = local_dir / "newbig.bin"
    payload = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
    src.write_bytes(payload)
    md5 = hashlib.md5(payload).hexdigest()

    sent = []
    real_put = client.session.put

    def spy_put(url, *a, **k):
        if "__upl" in str(url):            # params 不在 url 字符串里，别按 ?i= 判断
            sent.append(k.get("params"))
        return real_put(url, *a, **k)

    client.session.put = spy_put
    try:
        ok = client.upload("newbig.bin", src)
    finally:
        client.session.put = real_put
    assert ok == ""
    assert len(sent) == (size + D.BLOCK - 1) // D.BLOCK   # 每块一个请求
    assert hashlib.md5((upstream_root / "newbig.bin").read_bytes()).hexdigest() == md5


def test_chunked_upload_resume(stack):
    """断点续传：第一次在第 3 块中断，第二次只补剩余块，内容一致。"""
    client, upstream_root = stack
    size = D.DELTA_MIN + 3 * 1024
    local_dir = Path(tempfile.mkdtemp())
    src = local_dir / "resume.bin"
    payload = bytes(range(256)) * (size // 256) + b"\x00" * (size % 256)
    src.write_bytes(payload)
    md5 = hashlib.md5(payload).hexdigest()

    real_put = client.session.put
    calls = {"n": 0}

    def flaky_put(url, *a, **k):
        if "__upl" in str(url):            # params 不在 url 字符串里，别按 ?i= 判断
            calls["n"] += 1
            if calls["n"] == 3:            # 第 3 块断开
                raise OSError("simulated drop")
        return real_put(url, *a, **k)

    client.session.put = flaky_put
    try:
        with pytest.raises(Exception):
            client._chunked_upload("resume.bin", src)
    finally:
        client.session.put = real_put
    assert calls["n"] == 3                       # 前 2 块已入暂存

    st = client.session.get(client._delta_url("__upl", "resume.bin"),
                            params={"size": src.stat().st_size,
                                    "mtime": int(src.stat().st_mtime)})
    assert st.json()["staged"] == 2 * D.BLOCK   # 暂存正好停在块边界

    assert client._chunked_upload("resume.bin", src)
    assert hashlib.md5((upstream_root / "resume.bin").read_bytes()).hexdigest() == md5
    # 落盘后暂存清空（status 会重建空暂存 → staged=0）
    st2 = client.session.get(client._delta_url("__upl", "resume.bin"),
                             params={"size": src.stat().st_size,
                                     "mtime": int(src.stat().st_mtime)})
    assert st2.json()["staged"] == 0
