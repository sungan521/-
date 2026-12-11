"""公共小工具：路径归一化、文件指纹、冲突命名、本地回收站。"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def detect_rival_sync() -> str | None:
    """检测可能与本工具打架的其他双向同步软件（同目录双同步 = 冲突永动机）。"""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq weiyunsync.exe"],
            capture_output=True, text=True, timeout=8,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        ).stdout or ""
        if "weiyunsync" in out.lower():
            return "微云同步助手"
    except Exception:
        pass
    return None


def rel_key(rel: str) -> str:
    """统一相对路径写法：正斜杠、无首尾斜杠、大小写保留。"""
    p = rel.replace("\\", "/").strip("/")
    return p


def file_signature(path: Path) -> tuple[int, float]:
    st = path.stat()
    return (st.st_size, st.st_mtime)


def md5_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def conflict_name(rel: str, side: str) -> str:
    """把 'a/b.txt' 变成 'a/b (冲突-本机-20260101-120000).txt'。"""
    p = Path(rel)
    stem, suffix = p.stem, p.suffix
    stamp = time.strftime("%Y%m%d-%H%M%S")
    new_name = f"{stem} (冲突-{side}-{stamp}){suffix}"
    return rel_key(str(p.with_name(new_name)))


def move_to_trash(path: Path) -> Path:
    """把本地文件/目录挪进回收站目录（按时间分桶，不覆盖）。"""
    from .config import trash_dir

    bucket = trash_dir() / time.strftime("%Y%m%d-%H%M%S")
    bucket.mkdir(parents=True, exist_ok=True)
    target = bucket / path.name
    # 极端情况下同名，加序号
    n = 1
    while target.exists():
        target = bucket / f"{path.name}.{n}"
        n += 1
    shutil.move(str(path), str(target))
    return target


def walk_local_files(root: Path) -> tuple[dict[str, tuple[int, float]], bool]:
    """递归扫描本地目录 → ({相对路径: (size, mtime)}, 扫描是否完整)。

    跳过隐藏/临时文件。任何文件读取失败都会标记不完整——
    调用方应据此禁止删除传播，避免把「没扫到」当成「已删除」。
    """
    out: dict[str, tuple[int, float]] = {}
    complete = True
    if not root.is_dir():
        return out, False
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if fn.startswith(".") or fn.endswith("~") or fn.endswith(".tmp") \
                    or fn.endswith(".part") or fn.endswith(".nas-sync.tmp"):
                continue
            fp = Path(dirpath) / fn
            try:
                size, mtime = file_signature(fp)
            except OSError:
                complete = False
                continue
            rel = rel_key(str(fp.relative_to(root)))
            out[rel] = (size, mtime)
    return out, complete
