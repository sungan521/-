"""把真实 NAS 的 WebDAV 连接写入配置并测试连通（不在输出里回显密码）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import AppConfig, WebDavConfig, load_config, save_config
from nassync.webdav import WebDavClient

NAS_URL = "https://nas.xyzs.ink:5000/pool0/data/家庭云盘/"
NAS_USER = "u625306858"
NAS_PASS = "1~3Wx11g0425@o9D#XFRSV6BZfuSm@RnOT69U6o$9q(_P4AE!2iFXn4JDyoZm29+"

cfg = load_config()
cfg.webdav = WebDavConfig(
    url=NAS_URL, username=NAS_USER, password=NAS_PASS, verify_ssl=False
)
save_config(cfg)
print("配置已写入:", "webdav url =", cfg.webdav.url, "| verify_ssl =", cfg.webdav.verify_ssl)
print("账号:", cfg.webdav.username, "| 密码: ******（已混淆存储）")

client = WebDavClient(NAS_URL, NAS_USER, NAS_PASS, verify_ssl=False)

try:
    print("ping:", client.ping())
except Exception as e:
    print("ping 失败:", e)
    sys.exit(1)

try:
    root_entries = client.list_dir("")
    print(f"根目录条目数: {len(root_entries)}")
    for e in sorted(root_entries, key=lambda x: (not x.is_dir, x.path))[:20]:
        kind = "目录" if e.is_dir else f"{e.size}B"
        print(f"  [{kind}] {e.path}")
except Exception as e:
    print("列根目录失败:", e)
    sys.exit(1)

try:
    sub = client.list_dir("小窝数据")
    print(f"小窝数据/ 条目数: {len(sub)}")
    for e in sub[:5]:
        print("  ", e.path)
except Exception as e:
    print("列子目录失败:", e)
