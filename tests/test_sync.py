"""端到端同步测试：起本地 wsgidav 当假 NAS，跑真实引擎。

每个用例用独立的远端命名空间，互不串扰。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import SyncPair  # noqa: E402
from nassync.engine import SyncEngine  # noqa: E402
from nassync.state import StateDB  # noqa: E402
from nassync.webdav import WebDavClient  # noqa: E402

PORT = 47991


@pytest.fixture(scope="module")
def dav_server(tmp_path_factory):
    root = tmp_path_factory.mktemp("nas")
    from wsgidav.wsgidav_app import WsgiDAVApp
    from cheroot import wsgi as cheroot_wsgi

    app = WsgiDAVApp({
        "provider_mapping": {"/": str(root)},
        "simple_dc": {"user_mapping": {"*": True}},
        "verbose": 0,
        "accept_basic": True,
        "accept_digest": False,
        "anonymous": True,
    })
    server = cheroot_wsgi.Server(("127.0.0.1", PORT), app)
    t = threading.Thread(target=server.start, daemon=True)
    t.start()
    time.sleep(0.5)
    yield root
    server.stop()


@pytest.fixture()
def env(dav_server, tmp_path):
    """返回 (本地目录, 远端目录, engine, pair, db)。远端按用例隔离。"""
    local = tmp_path / "local"
    local.mkdir()
    ns = tmp_path.name  # 每个用例唯一的命名空间
    remote_dir = dav_server / "同步" / ns
    client = WebDavClient(f"http://127.0.0.1:{PORT}")
    db = StateDB(tmp_path / "state.db")
    engine = SyncEngine(client, db)
    pair = SyncPair(local_path=str(local), remote_path=f"/同步/{ns}")
    yield local, remote_dir, engine, pair, db
    db.close()


def test_ping(env):
    _, _, engine, _, _ = env
    assert engine.client.ping() is True


def test_upload_new_local_file(env):
    local, remote_dir, engine, pair, _ = env
    (local / "a.txt").write_text("hello", encoding="utf-8")
    rep = engine.sync_pair(pair)
    assert rep.error is None
    assert (remote_dir / "a.txt").read_text(encoding="utf-8") == "hello"


def test_progress_reports_direction(env):
    local, remote_dir, engine, pair, _ = env
    (local / "up.txt").write_text("x", encoding="utf-8")
    remote_dir.mkdir(parents=True, exist_ok=True)
    (remote_dir / "down.txt").write_text("y", encoding="utf-8")
    kinds: dict[str, str] = {}

    def cb(rel, i, total, kind, frac=1.0):
        kinds[rel] = kind

    engine.sync_pair(pair, progress_cb=cb)
    assert kinds.get("up.txt") == "upload"
    assert kinds.get("down.txt") == "download"


def test_byte_level_progress_moves_bar(env):
    """大文件传输中必须持续上报 0~1 的中间进度（进度条不再卡死）。"""
    local, remote_dir, engine, pair, _ = env
    (local / "big.bin").write_bytes(b"x" * (300 * 1024))  # 跨多个 256KB 分块
    fracs: list[float] = []

    def cb(rel, i, total, kind, frac=1.0):
        if kind == "upload":
            fracs.append(frac)

    engine.sync_pair(pair, progress_cb=cb)
    assert fracs and max(fracs) == 1.0
    assert any(0 < f < 1 for f in fracs), "传输中应出现中间进度值"


def test_upload_request_has_content_length(tmp_path):
    """回归：进度包装类必须给出长度，否则请求帧畸形、服务端挂死。"""
    from requests import Request

    from nassync.webdav import _ProgressReader

    f = tmp_path / "data.bin"
    f.write_bytes(b"a" * 12345)
    size = f.stat().st_size
    data = _ProgressReader(open(f, "rb"), size, lambda d, t: None)
    try:
        req = Request("PUT", "http://example.com/x", data=data).prepare()
        assert req.headers.get("Content-Length") == str(size)
        assert "Transfer-Encoding" not in req.headers
    finally:
        data.close()


def test_urls_are_ascii_including_chinese_base():
    """回归：中文 WebDAV 基础路径必须整体百分号编码。

    否则 MOVE 的 Destination 头（必须 latin-1）抛 UnicodeEncodeError，
    直接杀死同步线程——「卡死在处理冲突」的真凶。
    """
    from nassync.webdav import WebDavClient

    c = WebDavClient("https://nas.example.com/pool0/data/家庭云盘/", verify_ssl=False)
    for rel in ("", "小窝数据", "小窝数据/文件（副本）.docx"):
        url = c._url(rel)
        assert url.isascii(), f"非 ASCII URL: {url}"
        assert "家庭云盘" not in url


def test_rename_suggestion():
    """改名建议：超长名字压进字节预算并保留扩展名，短名字原样返回。"""
    from nassync.rename import suggest_basename

    long_name = "第16讲 实验：探究平抛运动的特点" * 10 + ".docx"
    assert len(long_name.encode("utf-8")) > 250
    sug = suggest_basename(long_name)
    assert len(sug.encode("utf-8")) <= 200
    assert sug.endswith(".docx")
    assert "…" in sug
    assert suggest_basename("短名字.docx") == "短名字.docx"


def test_quick_path_only_syncs_dirty_files(env):
    """事件驱动快路径：只动脏文件，不全盘扫描，也不得清掉其他文件的账。"""
    local, remote_dir, engine, pair, _ = env
    (local / "keep.txt").write_text("k", encoding="utf-8")
    (local / "dirty.txt").write_text("v1", encoding="utf-8")
    engine.sync_pair(pair)   # 全量建账

    (local / "dirty.txt").write_text("v2-longer", encoding="utf-8")
    (local / "brand-new.txt").write_text("n", encoding="utf-8")
    rep = engine.sync_pair(pair, only={"dirty.txt", "brand-new.txt"})
    kinds = {a.relpath: a.kind for a in rep.actions}
    assert kinds.get("dirty.txt") == "upload"
    assert kinds.get("brand-new.txt") == "upload"
    assert "keep.txt" not in kinds
    assert (remote_dir / "dirty.txt").read_text(encoding="utf-8") == "v2-longer"

    # 快速通道不得误删其他文件的账：全量轮对 keep.txt 无事可做
    rep2 = engine.sync_pair(pair)
    assert not any(a.relpath == "keep.txt" for a in rep2.actions)


def test_long_filename_skipped_not_errored(env):
    """超过 255 字节的名字（如 90 个汉字）直接跳过，不再每轮去撞 HTTP 500。"""
    local, remote_dir, engine, pair, _ = env
    long_name = ("很长的文件名" * 20)[:90] + ".txt"   # 90 汉字 ≈ 270+ 字节
    assert len(long_name.encode("utf-8")) > 250
    (local / long_name).write_text("x", encoding="utf-8")
    rep = engine.sync_pair(pair)
    assert any(a.kind == "skipped" and "过长" in a.detail for a in rep.actions)
    assert not (remote_dir / long_name).exists()   # 即使服务器接受也不该尝试


def test_same_content_both_sides_no_conflict(env):
    """两边内容一致（大小同、时间接近）时不产生冲突。"""
    local, remote_dir, engine, pair, _ = env
    remote_dir.mkdir(parents=True, exist_ok=True)
    f = local / "same.txt"
    f.write_text("same", encoding="utf-8")
    (remote_dir / "same.txt").write_text("same", encoding="utf-8")
    rep = engine.sync_pair(pair)
    assert not any(a.kind == "conflict" for a in rep.actions)


def test_same_size_far_mtime_reconciles_not_conflicts(env):
    """大小相同、时间戳差一年（拷贝工具不保留 mtime 的典型情况）→ 直接对账，
    不得判冲突、不得传任何数据。这是海量假冲突风暴的回归测试。"""
    import os
    import time

    local, remote_dir, engine, pair, _ = env
    remote_dir.mkdir(parents=True, exist_ok=True)
    f = local / "photo.jpg"
    f.write_text("1234567890", encoding="utf-8")
    (remote_dir / "photo.jpg").write_text("1234567890", encoding="utf-8")
    old = time.time() - 86400 * 365
    os.utime(f, (old, old))

    rep = engine.sync_pair(pair)
    kinds = [a.kind for a in rep.actions]
    assert "conflict" not in kinds and "upload" not in kinds and "download" not in kinds
    rep2 = engine.sync_pair(pair)
    assert rep2.actions == []   # 对账后完全安静


def test_incomplete_scan_suppresses_deletes(env, monkeypatch):
    """扫描不完整时禁止删除传播（防止把没扫到当成已删除）。"""
    from nassync.webdav import WebDavError

    local, remote_dir, engine, pair, _ = env
    f = local / "keep.txt"
    f.write_text("x", encoding="utf-8")
    engine.sync_pair(pair)
    assert f.exists()

    monkeypatch.setattr(engine.client, "walk", lambda rel: ({}, False))
    rep = engine.sync_pair(pair)
    assert f.exists(), "扫描不完整时不得删除本地文件"
    assert not any(a.kind == "delete_local" for a in rep.actions)


def test_conflict_failure_keeps_both_files(env, monkeypatch):
    """冲突处理半途失败时，两边原文件都必须原样保留（事务化回滚）。"""
    import os
    import time

    from nassync.webdav import WebDavError

    local, remote_dir, engine, pair, _ = env
    remote_dir.mkdir(parents=True, exist_ok=True)
    f = local / "doc.txt"
    f.write_text("local-old", encoding="utf-8")
    rp = remote_dir / "doc.txt"
    rp.write_text("remote-new-content", encoding="utf-8")
    future = time.time() + 60
    os.utime(rp, (future, future))   # 远端较新 → 走「下载为主」分支

    def boom(*_a, **_k):
        raise WebDavError("模拟下载失败")

    monkeypatch.setattr(engine.client, "download", boom)
    engine.sync_pair(pair)
    assert f.exists() and f.read_text(encoding="utf-8") == "local-old"
    assert rp.exists() and rp.read_text(encoding="utf-8") == "remote-new-content"


def test_download_new_remote_file(env):
    local, remote_dir, engine, pair, _ = env
    remote_dir.mkdir(parents=True, exist_ok=True)
    (remote_dir / "b.txt").write_text("world", encoding="utf-8")
    rep = engine.sync_pair(pair)
    assert rep.error is None
    assert (local / "b.txt").read_text(encoding="utf-8") == "world"


def test_subdirs_and_idempotent(env):
    local, remote_dir, engine, pair, _ = env
    (local / "x" / "y").mkdir(parents=True)
    (local / "x" / "y" / "c.txt").write_text("deep", encoding="utf-8")
    engine.sync_pair(pair)
    assert (remote_dir / "x" / "y" / "c.txt").exists()
    rep2 = engine.sync_pair(pair)
    assert rep2.actions == []  # 第二轮无事可做


def test_local_delete_propagates(env):
    local, remote_dir, engine, pair, _ = env
    f = local / "d.txt"
    f.write_text("bye", encoding="utf-8")
    engine.sync_pair(pair)
    assert (remote_dir / "d.txt").exists()
    f.unlink()
    rep = engine.sync_pair(pair)
    assert not (remote_dir / "d.txt").exists()
    assert any(a.kind == "delete_remote" for a in rep.actions)


def test_remote_delete_moves_local_to_trash(env):
    local, remote_dir, engine, pair, _ = env
    f = local / "e.txt"
    f.write_text("keep me", encoding="utf-8")
    engine.sync_pair(pair)
    (remote_dir / "e.txt").unlink()
    rep = engine.sync_pair(pair)
    assert not f.exists()
    assert any(a.kind == "delete_local" for a in rep.actions)
    from nassync.config import trash_dir

    trashed = list(trash_dir().rglob("e.txt"))
    assert trashed, "本地删除应进回收站而不是直接消失"
    assert trashed[0].read_text(encoding="utf-8") == "keep me"


def test_conflict_local_newer_keeps_both(env):
    local, remote_dir, engine, pair, _ = env
    f = local / "f.txt"
    f.write_text("old", encoding="utf-8")
    engine.sync_pair(pair)
    time.sleep(1.1)
    f.write_text("local-new", encoding="utf-8")
    (remote_dir / "f.txt").write_text("remote-new", encoding="utf-8")
    (remote_dir / "f.txt").touch()
    rep = engine.sync_pair(pair)
    assert any(a.kind == "conflict" for a in rep.actions)
    # 本地较新 → 本地版本为主，远端旧版留档
    assert f.read_text(encoding="utf-8") == "local-new"
    remote_files = [p.name for p in remote_dir.iterdir()]
    assert any("冲突" in n and n != "f.txt" for n in remote_files), remote_files
    archived = [p for p in remote_dir.iterdir() if "冲突" in p.name][0]
    assert archived.read_text(encoding="utf-8") == "remote-new"


def test_conflict_remote_newer_keeps_both(env):
    local, remote_dir, engine, pair, _ = env
    f = local / "g.txt"
    f.write_text("old", encoding="utf-8")
    engine.sync_pair(pair)
    time.sleep(1.1)
    f.write_text("local-old", encoding="utf-8")
    rp = remote_dir / "g.txt"
    rp.write_text("remote-wins", encoding="utf-8")
    future = time.time() + 60
    os.utime(rp, (future, future))
    rep = engine.sync_pair(pair)
    assert any(a.kind == "conflict" for a in rep.actions)
    assert f.read_text(encoding="utf-8") == "remote-wins"
    local_archived = [p for p in local.iterdir() if "冲突" in p.name and p.name.startswith("g")]
    assert local_archived and local_archived[0].read_text(encoding="utf-8") == "local-old"
