"""按新语义（留新弃旧、覆盖不留副本）重写两个冲突测试。"""
from pathlib import Path

p = Path("tests/test_sync.py")
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)

new_block = '''def test_conflict_local_newer_overwrites_remote(env):
    """两边都改、本地较新 → 本地覆盖远端（新语义：不留副本）。"""
    local, remote_dir, engine, pair, _ = env
    f = local / "f.txt"
    f.write_text("old", encoding="utf-8")
    engine.sync_pair(pair)
    time.sleep(1.1)
    f.write_text("local-new", encoding="utf-8")
    (remote_dir / "f.txt").write_text("remote-new", encoding="utf-8")
    (remote_dir / "f.txt").touch()
    rep = engine.sync_pair(pair)
    assert any(a.kind == "upload" for a in rep.actions)
    assert f.read_text(encoding="utf-8") == "local-new"
    assert (remote_dir / "f.txt").read_text(encoding="utf-8") == "local-new"
    # 新语义：不留冲突副本
    assert not any("冲突" in n for n in (p.name for p in remote_dir.iterdir()))


def test_conflict_remote_newer_overwrites_local(env):
    """两边都改、远端较新 → 远端覆盖本地（新语义：不留副本）。"""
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
    assert any(a.kind == "download" for a in rep.actions)
    assert f.read_text(encoding="utf-8") == "remote-wins"
    assert not any("冲突" in n and n.startswith("g") for n in (q.name for q in local.iterdir()))
'''

# 替换第 304 行（含）到第 338 行（含）为新块
out = lines[:303] + [new_block] + lines[338:]
p.write_text("".join(out), encoding="utf-8")
print("patched lines 304-338")
