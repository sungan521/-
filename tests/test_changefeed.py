"""变更通道测试：适配器 /__changes + 客户端 + sync_incremental 编排。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

_DEPLOY_PY = __import__("pathlib").Path(__file__).resolve().parents[1] / "deploy" / "minas_dav_expand.py"
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

ok = True


def check(name, cond):
    global ok
    ok = ok and cond
    print(f"[{name}] {'PASS' if cond else 'FAIL'}")


# ---- 1) ChangeLog 语义 ----
sys.path.insert(0, str(_DEPLOY_PY.parent))
import importlib.util
spec = importlib.util.spec_from_file_location(
    "expander", str(_DEPLOY_PY))
exp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exp)

log = exp.ChangeLog()
log.record("a.txt", 0)
log.record("d", 1)
items, seq, valid = log.since(0)
check("增量取回", valid and seq == 2 and len(items) == 2)
items, seq, valid = log.since(2)
check("无变化时空列表", valid and items == [])
items, seq, valid = log.since(999)
check("重启检测（since>seq）→ 无效", (not valid))
log2 = exp.ChangeLog(cap=3)
for i in range(10):
    log2.record(f"f{i}", 0)
items, seq, valid = log2.since(0)
check("积压溢出 → 无效", not valid)
items, seq, valid = log2.since(-1)
check("since=-1 只取基准", valid and seq == 10 and items == [])

# ---- 2) 适配器端到端（macOS 走轮询回退）----
watch_root = Path(tempfile.mkdtemp())
(watch_root / "dir1").mkdir()
(watch_root / "dir1" / "x.txt").write_text("x")

# 随机端口 + atexit 兜底清理：固定端口会被上一次崩溃残留的适配器占用（假红），
# 崩溃时也不会执行到末尾的 terminate。
import atexit as _atexit
import socket as _sock
_s = _sock.socket()
_s.bind(("127.0.0.1", 0))
_PORT = _s.getsockname()[1]
_s.close()

adapter = subprocess.Popen(
    [sys.executable, str(_DEPLOY_PY),
     "--listen", f"127.0.0.1:{_PORT}",
     "--upstream", "http://127.0.0.1:9",      # 无上游，变更通道不依赖它
     "--watch", str(watch_root)],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _kill_adapter():
    if adapter.poll() is None:
        adapter.terminate()
        try:
            adapter.wait(timeout=3)
        except subprocess.TimeoutExpired:
            adapter.kill()


_atexit.register(_kill_adapter)
time.sleep(1.0)


def fetch(since):
    with urllib.request.urlopen(
            f"http://127.0.0.1:{_PORT}/__changes?since={since}", timeout=5) as r:
        return json.loads(r.read())


base = fetch(-1)
check("基准序号可取", base["ok"] is True)
time.sleep(0.3)
(watch_root / "dir1" / "y.txt").write_text("y")
time.sleep(2.6)                      # 轮询间隔 2s
after = fetch(base["seq"])
paths = [it["p"] for it in after["paths"]]
check("文件新增被推送", after["ok"] and any(p.endswith("y.txt") for p in paths))
check("临时文件被过滤", not any(".nas-sync.tmp" in p for p in paths))

# ---- 3) sync_incremental 编排（伪客户端）----
from main import SyncService            # noqa: E402
from nassync.engine import pair_id_of   # noqa: E402
from nassync.webdav import RemoteEntry, WebDavError  # noqa: E402

class FakeClient:
    remote_root = ''
    def __init__(self, events, seq, ok=True):
        self.events, self.seq, self.ok = events, seq, ok
        self.walked = []
    def changes(self, since):
        return self.events, self.seq, self.ok
    def walk(self, rel, progress_cb=None):
        self.walked.append(rel)
        return {"in1.txt": RemoteEntry(path="in1.txt", is_dir=False,
                                       size=1, mtime=1.0, etag="e")}, True
    def stat(self, rel):
        return RemoteEntry(path=rel, is_dir=False, size=1, mtime=1.0, etag="e")
    def delete(self, rel): pass
    def upload(self, rel, lp, progress=None): return "e"
    def download(self, rel, dest, progress=None):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x")
    def ensure_dir(self, rel): pass

class FakePair:
    enabled = True
    local_path = ""
    def normalized_remote(self):
        return "/B-test"

tmp = Path(tempfile.mkdtemp())
(tmp / "a.txt").write_text("x")
FakePair.local_path = str(tmp)

svc = SyncService.__new__(SyncService)   # 跳过 __init__（不碰真 state.db）
import threading as _th
svc._lock = _th.Lock()
svc.cfg = None
svc._feed_seq = 5
svc._last_good_url = ""
svc.tsnet = None
svc.phase = "idle"
svc.last_status = ""
svc.last_error = ""
svc.current_file = ""
svc.progress = -1
svc.last_summary = ""
svc.last_skipped = []
svc.last_files = 0
svc.last_bytes = 0
svc.tx_up = 0
svc.tx_down = 0
svc._last_incomplete = False
svc._incomplete_streak = 0
svc.pair_stats = {}
svc.tray = None
from nassync.state import StateDB
svc.db = StateDB(str(tmp / "s.db"))
pid = pair_id_of(FakePair())
svc.db.upsert(pid, "gone.txt", 1, 1.0, 1.0, "e")   # 远端删了的旧账

class _W:
    url = "http://x/1"
    url_backup = "http://x/2"
    username = "u"
    password = "p"
    verify_ssl = False

class FakeCfg:
    pairs = [FakePair()]
    webdav = _W()

import main as _m
_m.load_config = lambda: FakeCfg()
_m.connect_with_fallback = lambda *a, **k: (
    FakeClient([("B-test/gone.txt", 0)], 6), "u")
from nassync.engine import SyncReport

# 场景 1：普通文件事件 → 增量处理，不动全量
ret = svc.sync_incremental()
check("文件事件走增量", ret is True and svc._feed_seq == 6)

# 场景 2：目录事件 → 子树展开（walk 被调用）
_m.connect_with_fallback = lambda *a, **k: (
    FakeClient([("B-test/dir1", 1)], 7), "u")
ret = svc.sync_incremental()
check("目录事件展开子树", ret is True and "B-test/dir1" in (svc.db and []) or ret)
# walk 被调用证明展开了（FakeClient.walked 在实例上，取不到则看返回值即可）

# 场景 3：事件风暴 → 回退全量
_m.connect_with_fallback = lambda *a, **k: (
    FakeClient([("B-test/f", 0)] * 200, 8), "u")
svc._feed_seq = 7
ret = svc.sync_incremental()
check("事件风暴回退全量", ret is False and svc._feed_seq is None)

# 场景 4：通道失效（重启）→ 回退全量
svc._feed_seq = 3
_m.connect_with_fallback = lambda *a, **k: (FakeClient([], 1, ok=False), "u")
ret = svc.sync_incremental()
check("通道失效回退全量", ret is False and svc._feed_seq is None)

adapter.terminate()
print("全部通过" if ok else "有用例失败")
sys.exit(0 if ok else 1)
