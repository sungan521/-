"""块级 delta：大文件改动只传变化的块（4MiB 定长分块，SHA-256 比对）。

与 deploy/minas_dav_expand.py 的 /__blocks、/__patch 端点配合：
- 上传：清单比对 → 只送变化块 + 复用配方，适配器拼装落盘
- 下载：清单比对 → Range 只拉变化块，本地拼装
仅对 ≥32MB 的文件启用；任何一步失败都回退整文件传输。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

BLOCK = 4 * 1024 * 1024      # 必须与适配器一致
DELTA_MIN = 32 * 1024 * 1024  # 小于此大小整传更划算


def hash_blocks(path: Path, bs: int = BLOCK) -> tuple[int, list[str]]:
    """顺序读文件 → (size, [每块 sha256])。"""
    hashes: list[str] = []
    size = 0
    with open(path, "rb") as f:
        while True:
            blk = f.read(bs)
            if not blk:
                break
            hashes.append(hashlib.sha256(blk).hexdigest())
            size += len(blk)
    return size, hashes


def plan(new_hashes: list[str], old_hashes: list[str]) -> tuple[set[int], list[int]]:
    """对比新旧块 → (可复用的旧块序号, 需要传输的新块序号)。

    仅当同序号同哈希才复用（定长分块下错位会落在不同序号，自然回退为传输）。
    """
    reuse: set[int] = set()
    send: list[int] = []
    for i, h in enumerate(new_hashes):
        if i < len(old_hashes) and old_hashes[i] == h:
            reuse.add(i)
        else:
            send.append(i)
    return reuse, send


def reuse_header(reuse: set[int]) -> str:
    """{0,1,3,4,5} → '0,1,3-5'（区间压缩，头更短）。"""
    if not reuse:
        return ""
    parts: list[str] = []
    seq = sorted(reuse)
    i = 0
    while i < len(seq):
        j = i
        while j + 1 < len(seq) and seq[j + 1] == seq[j] + 1:
            j += 1
        parts.append(f"{seq[i]}-{seq[j]}" if j > i else str(seq[i]))
        i = j + 1
    return ",".join(parts)


def read_block(path: Path, index: int, bs: int = BLOCK, tail_len: int | None = None) -> bytes:
    with open(path, "rb") as f:
        f.seek(index * bs)
        n = bs if tail_len is None else tail_len
        return f.read(n)
