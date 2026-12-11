"""配置接入 Tailscale：备用地址 = MagicDNS 域名（真证书），严格校验开启。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync.config import load_config, save_config

cfg = load_config()
cfg.webdav.url_backup = "https://nas.tail47e5b0.ts.net/pool0/data/家庭云盘/"
cfg.webdav.verify_ssl = True   # IP 直连自动跳过校验；ts.net 域名走真证书严格校验
save_config(cfg)
print("主:", cfg.webdav.url)
print("备:", cfg.webdav.url_backup)
print("verify_ssl:", cfg.webdav.verify_ssl, "（IP 自动跳过，域名严格）")
