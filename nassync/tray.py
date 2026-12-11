"""Windows 托盘图标与菜单。"""

from __future__ import annotations

import threading
from typing import Callable

from PIL import Image, ImageDraw

from .branding import app_icon
from .config import load_config


def make_icon_image() -> Image.Image:
    return app_icon(64)


class TrayIcon:
    def __init__(
        self,
        on_show: Callable[[], None],
        on_settings: Callable[[], None],
        on_net: Callable[[], None],
        on_sync_now: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_open_folder: Callable[[], None],
        on_exit: Callable[[], None],
    ):
        import pystray

        self._pystray = pystray
        self.on_show = on_show
        self.on_settings = on_settings
        self.on_net = on_net
        self.on_sync_now = on_sync_now
        self.on_toggle_pause = on_toggle_pause
        self.on_open_folder = on_open_folder
        self.on_exit = on_exit
        self.paused = False
        self.status = "就绪"

        self.icon = pystray.Icon(
            "nas-sync",
            make_icon_image(),
            "NAS 同步助手",
            menu=pystray.Menu(
                pystray.MenuItem(lambda item: f"状态：{self.status}", None, enabled=False),
                pystray.MenuItem("显示主界面", self._act_show, default=True),
                pystray.MenuItem("立即同步", self._act_sync_now),
                pystray.MenuItem(lambda item: "恢复同步" if self.paused else "暂停同步", self._act_toggle_pause),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("组网状态", self._act_net),
                pystray.MenuItem("设置…", self._act_settings),
                pystray.MenuItem("打开同步文件夹", self._act_open_folder),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", self._act_exit),
            ),
        )

    # 菜单回调在托盘线程执行；耗时操作一律丢到后台线程

    def _act_show(self, *_):
        self.on_show()

    def _act_net(self, *_):
        self.on_net()

    def _act_sync_now(self, *_):
        threading.Thread(target=self.on_sync_now, daemon=True).start()

    def _act_toggle_pause(self, *_):
        self.paused = not self.paused
        self.on_toggle_pause()
        self.icon.update_menu()

    def _act_settings(self, *_):
        threading.Thread(target=self.on_settings, daemon=True).start()

    def _act_open_folder(self, *_):
        self.on_open_folder()

    def _act_exit(self, *_):
        self.icon.stop()
        self.on_exit()

    def set_status(self, text: str) -> None:
        self.status = text
        self.icon.title = f"NAS 同步助手 - {text}"
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def run(self) -> None:
        self.icon.run()

    def stop(self) -> None:
        self.icon.stop()
