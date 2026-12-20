"""诊断：本地/远端/状态三方比对，看待删除、待上传、待下载各是哪些。

只读不写。输出计数 + 每类样例路径。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nassync.config import load_config  # noqa: E402
from nassync.engine import pair_id_of  # noqa: E402
from nassync.state import StateDB  # noqa: E402
from nassync.util import walk_local_files  # noqa: E402
from nassync.webdav import connect_with_fallback  # noqa: E402

cfg = load_config()
db = StateDB(str(Path(__import__("os").environ["APPDATA"]) / "nas-sync" / "state.db"))
client, used = connect_with_fallback([cfg.webdav.url, cfg.webdav.url_backup],
                                     cfg.webdav.username, cfg.webdav.password,
                                     verify_ssl=cfg.webdav.verify_ssl)
print("connected via:", used)

for p in cfg.pairs:
    pid = pair_id_of(p)
    local, local_ok = walk_local_files(Path(p.local_path))
    remote, remote_ok = client.walk(p.remote_path)
    state = db.load(pid)
    L, R, S = set(local), set(remote), set(state)
    print(f"\n===== {p.local_path} <-> {p.remote_path}  dir={p.direction} =====")
    print(f"local={len(L)}({local_ok}) remote={len(R)}({remote_ok}) state={len(S)}")
    del_local = sorted((L & S) - R)          # 对端删了 → 待本地删（进回收站）
    del_remote = sorted((R & S) - L)         # 本地删了 → 待远端删
    up_new = sorted(L - R - S)               # 仅本地有且没状态 → 当新文件上传
    down_new = sorted(R - L - S)             # 仅远端有且没状态 → 当新文件下载
    both = L & R
    changed = [r for r in both if r in S and local[r][1] != state[r][1]]
    print(f"待本地删(对端已删): {len(del_local)}")
    for x in del_local[:8]:
        print("   ", x)
    print(f"待远端删(本地已删): {len(del_remote)}")
    for x in del_remote[:5]:
        print("   ", x)
    print(f"仅本地无状态(会上传): {len(up_new)}")
    for x in up_new[:5]:
        print("   ", x)
    print(f"仅远端无状态(会下载): {len(down_new)}")
    for x in down_new[:5]:
        print("   ", x)
    print(f"两侧都有但内容/mtime 待比: {len(changed)}")
db.close()
print("\ndone")
