"""冲突规则验证：同名同时间跳过、新者覆盖不留档。"""
import sys, os, time, tempfile
from pathlib import Path

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from nassync.engine import SyncEngine, MTIME_TOL
from nassync.webdav import RemoteEntry
from nassync.config import SyncPair

class FakeClient:
    def __init__(self):
        self.calls = []
        self.remote_size = 0
        self.remote_mtime = 0.0
    def upload(self, rel, lp, progress=None):
        self.calls.append(("upload", rel))
        self.remote_size = lp.stat().st_size
        self.remote_mtime = lp.stat().st_mtime
        return "etag-x"
    def download(self, rel, dest, progress=None):
        self.calls.append(("download", rel))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"R" * self.remote_size)
        os.utime(dest, (self.remote_mtime, self.remote_mtime))
    def stat(self, rel):
        return RemoteEntry(path=rel, is_dir=False, size=self.remote_size,
                           mtime=self.remote_mtime, etag="etag-x")
    def delete(self, rel):
        self.calls.append(("delete", rel))

def run_case(name, l_size, l_mtime, r_size, r_mtime, expect, direction="both"):
    """l_size/r_size 传 None 表示该侧没有这个文件。"""
    tmp = Path(tempfile.mkdtemp())
    lp = tmp / "doc.docx"
    if l_size is not None:
        lp.write_bytes(b"L" * l_size)
        os.utime(lp, (l_mtime, l_mtime))
    client = FakeClient()
    client.remote_size = r_size or 0
    client.remote_mtime = r_mtime
    eng = SyncEngine(client, db=None)
    report_actions = []
    def notify(*a): pass
    local = {"doc.docx": (l_size, l_mtime)} if l_size is not None else {}
    remote = ({"doc.docx": RemoteEntry(path="doc.docx", is_dir=False, size=r_size,
                                       mtime=r_mtime, etag="etag-r")}
              if r_size is not None else {})
    state = {}   # 都没见过（首次同步/账本丢失）
    new_state = {}
    class R:
        actions = report_actions
    class Pair:
        local_path = str(tmp)
        remote_path = ""
        enabled = True

    Pair.direction = direction
    eng._sync_one(Pair(), "pid", "doc.docx", local, remote, state, new_state, R(), notify)
    kinds = [(a.kind, a.detail) for a in report_actions]
    archives = [p.name for p in tmp.iterdir() if p.name != "doc.docx"]
    ok = True
    for e_kind in expect:
        if not any(k == e_kind for k, _ in kinds):
            ok = False
    if expect == [] and kinds:
        ok = False
    if archives:
        ok = False
    print(f"[{name}] 动作={kinds or '无'} 残留文件={archives or '无'} → {'PASS' if ok else 'FAIL'}")
    return ok

now = time.time()
ok = True
# 1) 同名同修改时间、大小相同 → 零传输跳过（安全语义：大小也必须一致，
#    否则「同步后 2.5 秒内改文件」会被误判同一份而丢改动）
ok &= run_case("同名同时间同大小→跳过", 100, now, 100, now + 1, [])
ok &= run_case("同名同时间异大小→上传", 100, now, 999, now + 1, ["upload"])
# 方向语义：仅上传＝只推本地，远端独有不下载；仅下载＝只拉远端，本地独有不上传
ok &= run_case("仅上传：远端独有不下载", None, now, 500, now, [], direction="upload")
ok &= run_case("仅下载：本地独有不上传", 500, now, None, now, [], direction="download")
ok &= run_case("双向：远端独有→下载（对照）", None, now, 500, now, ["download"])
ok &= run_case("仅上传：本地覆盖远端（远端更新也推）", 200, now, 300, now + 100, ["upload"], direction="upload")
# 2) 两边都变、本地较新 → upload 覆盖，无留档
ok &= run_case("本地较新→覆盖远端", 200, now + 100, 300, now, ["upload"])
# 3) 两边都变、远端较新 → download 覆盖，无留档
ok &= run_case("远端较新→覆盖本地", 200, now, 300, now + 100, ["download"])
print("全部通过" if ok else "有用例失败")
sys.exit(0 if ok else 1)
