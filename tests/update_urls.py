"""更新配置里的 NAS 地址（内网主、通道备），并验证自动切换。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import load_config, save_config
from nassync.webdav import connect_with_fallback

LAN = "https://192.168.31.64:5000/pool0/data/家庭云盘/"
TUN = "https://home.xyzs.ink:18443/pool0/data/家庭云盘/"

cfg = load_config()
cfg.webdav.url = LAN
cfg.webdav.url_backup = TUN
cfg.webdav.verify_ssl = False   # 内网自签证书；关掉后通道的真证书也不影响
save_config(cfg)
print("配置已更新:")
print("  主:", cfg.webdav.url)
print("  备:", cfg.webdav.url_backup)

# ① 正常情况：应优先走内网
client, used = connect_with_fallback(
    [cfg.webdav.url, cfg.webdav.url_backup],
    cfg.webdav.username, cfg.webdav.password,
    verify_ssl=cfg.webdav.verify_ssl,
)
print("① 主地址可用时 ->", used)

# ② 主地址不通时：应自动落到通道（用必然拒绝连接的地址模拟）
client2, used2 = connect_with_fallback(
    ["https://127.0.0.1:9/nope/", TUN],
    cfg.webdav.username, cfg.webdav.password,
    verify_ssl=cfg.webdav.verify_ssl, meta_timeout=8,
)
print("② 主地址不通时 ->", used2)

assert used == LAN and used2 == TUN, "自动切换结果不符合预期"
print("自动切换验证通过")
