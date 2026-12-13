"""UI 冒烟测试（无头、无需屏幕录制权限）。

v4 起主界面是原生 CTk 控件（不再是 Canvas+PIL 合成），离线合成验收随之退役；
本测试用假服务构造真实 HomeWindow，校验四页面骨架、关键文案与导航切换，
专治「合并后新属性没人初始化」这类启动即崩（AttributeError）。
视觉验收用 tests/shot_v4.py（需要屏幕录制权限，见其文件头说明）。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import customtkinter as ctk

import nassync.home as h
from nassync.config import AppConfig, SyncPair, WebDavConfig

FAKE_PAIRS = [
    SyncPair(local_path="/tmp/示例目录A", remote_path="/示例A", enabled=True),
    SyncPair(local_path="/tmp/示例目录B", remote_path="/示例B", enabled=True, direction="both"),
]


class FakeDB:
    def pair_counts(self):
        from nassync.engine import pair_id_of
        return {pair_id_of(FAKE_PAIRS[0]): 10, pair_id_of(FAKE_PAIRS[1]): 20}


class FakeService:
    phase = "idle"
    current_file = ""
    progress = -1.0
    last_status = "已同步"
    last_error = ""
    last_summary = "本轮同步：↑上传 0 · 跳过 0"
    last_skipped = []
    paused = False
    db = FakeDB()

    def sync_now(self):
        pass

    def toggle_pause(self):
        pass

    def reload_config(self):
        pass

    def ts_status(self):
        return ("系统模式 · 已连接", True, "system")


def fake_config():
    return AppConfig(
        webdav=WebDavConfig(url="https://127.0.0.1:5010/x", url_backup="https://127.0.0.1:5010/x",
                            username="u", password="p", verify_ssl=True),
        pairs=list(FAKE_PAIRS), interval_seconds=300, autostart=False,
        ts_authkey="", ts_proxy="",
    )


def walk_texts(widget):
    out = []

    def rec(w):
        try:
            t = w.cget("text")
            if isinstance(t, str) and t.strip():
                out.append(t.strip())
        except Exception:
            pass
        for child in w.winfo_children():
            rec(child)

    rec(widget)
    return out


def check(name, cond):
    print(f"[{name}] {'PASS' if cond else 'FAIL'}")
    return bool(cond)


def main():
    ok = True
    h.load_config = fake_config
    win = h.HomeWindow(FakeService())
    win.root.withdraw()               # 不打扰桌面
    for _ in range(12):
        win.root.update()
        time.sleep(0.02)

    texts = walk_texts(win.root)
    joined = " | ".join(texts)
    ok &= check("窗口标题存在", "NAS 同步助手" in joined)
    ok &= check("侧栏四导航齐", all(x in joined for x in ("状态总览", "同步文件夹", "组网管理", "设置")))
    ok &= check("主操作按钮",
                getattr(getattr(win, "btn_sync", None), "text", "") == "立即同步"
                and "暂停" in joined)
    ok &= check("导航句柄完整", set(win._nav_buttons) >= {"status", "pairs", "net", "settings"} or len(win._nav_buttons) == 4)

    for pane in ("pairs", "net", "settings", "status"):
        try:
            win.show_pane(pane)
            for _ in range(6):
                win.root.update()
                time.sleep(0.01)
            ok &= check(f"切页 {pane}", win._pane == pane)
        except Exception as e:                      # noqa: BLE001
            ok &= check(f"切页 {pane}（异常 {type(e).__name__}: {e}）", False)

    try:
        win.destroy()
    except Exception:
        pass
    print("全部通过" if ok else "有用例失败")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
