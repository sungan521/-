"""配置管理：WebDAV 连接 + 同步文件夹对。

配置文件放在 %APPDATA%/nas-sync/config.json，
密码做 base64 混淆存储（不是强加密，防的是随手翻文件，不是防本机恶意软件）。
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "nas-sync"


def app_data_dir() -> Path:
    root = os.environ.get("APPDATA") or str(Path.home())
    d = Path(root) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return app_data_dir() / "config.json"


def state_db_path() -> Path:
    return app_data_dir() / "state.db"


def trash_dir() -> Path:
    d = app_data_dir() / "trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


_KEY = b"nas-sync-home-tool"  # 混淆用固定串，够用即可


def _obfuscate(plain: str) -> str:
    raw = plain.encode("utf-8")
    xored = bytes(b ^ _KEY[i % len(_KEY)] for i, b in enumerate(raw))
    return base64.b64encode(xored).decode("ascii")


def _deobfuscate(token: str) -> str:
    if not token:
        return ""
    xored = base64.b64decode(token.encode("ascii"))
    raw = bytes(b ^ _KEY[i % len(_KEY)] for i, b in enumerate(xored))
    return raw.decode("utf-8")


@dataclass
class WebDavConfig:
    url: str = ""
    url_backup: str = ""   # 备用地址（如外网通道），主地址不通时自动切换
    username: str = ""
    password: str = ""
    verify_ssl: bool = True  # 自签证书的 NAS 需要关掉

    def to_json(self) -> dict:
        return {
            "url": self.url.rstrip("/"),
            "url_backup": self.url_backup.rstrip("/"),
            "username": self.username,
            "password_obf": _obfuscate(self.password),
            "verify_ssl": self.verify_ssl,
        }

    @classmethod
    def from_json(cls, d: dict) -> "WebDavConfig":
        return cls(
            url=(d.get("url") or "").rstrip("/"),
            url_backup=(d.get("url_backup") or "").rstrip("/"),
            username=d.get("username") or "",
            password=_deobfuscate(d.get("password_obf") or ""),
            verify_ssl=bool(d.get("verify_ssl", True)),
        )


@dataclass
class SyncPair:
    """一对同步文件夹：本地目录 ↔ WebDAV 远端目录。

    direction: both=双向 | upload=仅上传（备份） | download=仅下载（拉取）
    """

    local_path: str
    remote_path: str  # 相对 WebDAV 根的路径，如 "/docs"，末尾不带斜杠
    enabled: bool = True
    direction: str = "both"

    def normalized_remote(self) -> str:
        p = "/" + self.remote_path.strip("/")
        return "" if p == "/" else p

    def to_json(self) -> dict:
        return {
            "local_path": self.local_path,
            "remote_path": self.normalized_remote(),
            "enabled": self.enabled,
            "direction": self.direction or "both",
        }

    @classmethod
    def from_json(cls, d: dict) -> "SyncPair":
        return cls(
            local_path=d.get("local_path") or "",
            remote_path=d.get("remote_path") or "",
            enabled=bool(d.get("enabled", True)),
            direction=d.get("direction") or "both",
        )


@dataclass
class AppConfig:
    webdav: WebDavConfig = field(default_factory=WebDavConfig)
    pairs: list[SyncPair] = field(default_factory=list)
    interval_seconds: int = 300   # 全量扫描间隔；本地改动走事件驱动实时同步
    ts_authkey: str = ""          # 内置组网的 Auth Key（免登录）
    ts_proxy: str = ""            # 内置组网控制通道代理，如 http://127.0.0.1:7897
    autostart: bool = False

    def to_json(self) -> dict:
        return {
            "webdav": self.webdav.to_json(),
            "pairs": [p.to_json() for p in self.pairs],
            "interval_seconds": self.interval_seconds,
            "autostart": self.autostart,
            "ts_authkey": self.ts_authkey,
            "ts_proxy": self.ts_proxy,
        }

    @classmethod
    def from_json(cls, d: dict) -> "AppConfig":
        return cls(
            webdav=WebDavConfig.from_json(d.get("webdav") or {}),
            pairs=[SyncPair.from_json(p) for p in d.get("pairs") or []],
            interval_seconds=int(d.get("interval_seconds") or 60),
            autostart=bool(d.get("autostart", False)),
            ts_authkey=d.get("ts_authkey") or "",
            ts_proxy=d.get("ts_proxy") or "",
        )


def load_config() -> AppConfig:
    p = config_path()
    if not p.exists():
        return AppConfig()
    try:
        return AppConfig.from_json(json.loads(p.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    p = config_path()
    p.write_text(
        json.dumps(cfg.to_json(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
