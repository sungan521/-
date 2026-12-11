"""窗口动效：平滑淡入（大厂质感的开场）。"""

from __future__ import annotations

import time


def fade_in(window, ms: int = 240) -> None:
    """窗口淡入。失败静默（不影响功能）。"""
    try:
        steps = 12
        window.attributes("-alpha", 0.0)
        window.update_idletasks()
        for i in range(1, steps + 1):
            window.attributes("-alpha", i / steps)
            window.update_idletasks()
            time.sleep(ms / 1000 / steps)
        window.attributes("-alpha", 1.0)
    except Exception:
        try:
            window.attributes("-alpha", 1.0)
        except Exception:
            pass
