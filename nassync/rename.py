"""超长文件名的改名建议：保留扩展名，中间打省略号，压进字节预算。"""

from __future__ import annotations

from pathlib import PurePosixPath

SAFE_NAME_BYTES = 200   # 建议名预算（低于 255 的 NAS 硬限，留余量）


def _truncate_stem(stem: str, budget: int) -> str:
    """把 stem 压进 budget 字节，中间省略号。"""
    if len(stem.encode("utf-8")) <= budget:
        return stem
    keep = max(4, (budget - len("…".encode("utf-8"))) // 2)
    head, used = [], 0
    for ch in stem:
        b = len(ch.encode("utf-8"))
        if used + b > keep:
            break
        head.append(ch)
        used += b
    tail, used = [], 0
    for ch in reversed(stem):
        b = len(ch.encode("utf-8"))
        if used + b > keep:
            break
        tail.append(ch)
        used += b
    return "".join(head) + "…" + "".join(reversed(tail))


def suggest_basename(name: str, limit: int = SAFE_NAME_BYTES) -> str:
    """给出「改短后的文件名」建议；名字不超限时原样返回。"""
    if len(name.encode("utf-8")) <= limit:
        return name
    p = PurePosixPath(name)
    suffix = p.suffix if len(p.suffix.encode("utf-8")) <= 12 else ""
    stem = p.name[: -len(suffix)] if suffix else p.name
    budget = limit - len(suffix.encode("utf-8"))
    return _truncate_stem(stem, budget) + suffix


def suggest_rel(rel: str, limit: int = SAFE_NAME_BYTES) -> str:
    """整条相对路径的改名建议（逐段压缩）。"""
    parts = rel.split("/")
    return "/".join(suggest_basename(seg, limit) for seg in parts)
