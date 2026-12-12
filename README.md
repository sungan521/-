# NAS 同步助手（nas-sync）

一个干净的跨平台桌面同步工具（Windows / macOS）：把本地文件夹和 NAS（WebDAV）**双向同步**，
装在任意一台电脑上都能用——和微云同步助手的使用方式一样，但同步目标是你自己的 NAS。

不收集任何数据，不依赖任何云服务，代码完全由你自己掌控。

## 功能

- 双向同步：本地新增/修改 → 上传；NAS 新增/修改 → 下载
- 删除同步：本地删了 → NAS 删；NAS 删了 → 本地进回收站（保留 30 天可找回）
- 冲突处理：两边同时改同一个文件时，**按修改时间保留新版本直接覆盖旧的**，不留副本；同名、同大小且修改时间接近视为同一份，**零传输对账**
- 块级增量：≥32MB 的大文件改动**只传变化的块**（4MiB 分块比对，`/__blocks` + `/__patch` 自研协议），失败自动回退整传
- 变更通道：NAS 侧 inotify 监听 + `/__changes` 推送，客户端**只同步变化的文件**（秒级）；事件风暴/失效自动转全量，24 小时全量兜底
- 安全保护：单轮删除超过 50 个且超过总量 10% 自动拦截（防误删），确认后点「立即同步」才执行；扫描不完整的一轮不执行任何删除
- 状态主界面：同步动画 + 扫描/传输全程进度（含文件计数）+ 文件夹胶囊
- 托盘常驻：立即同步 / 暂停 / 开机自启；关窗后继续后台同步（动画自动停渲染省电）
- 内置 Tailscale 组网：免安装用户态隧道，外网走 `*.ts.net` 备用地址；失败自动 30 秒快速重试
- 多文件夹对：可同时同步多个本地目录到 NAS 的不同目录
- 健壮性：单个文件出错不影响其他文件；覆盖写带回读校验（防固件不截断损坏文件）

## 环境要求

- Windows 10/11，或 macOS 12+
- Python 3.10+（打包成 exe / .app 后不需要）
- NAS 已开启 WebDAV（群晖：套件中心 → WebDAV 服务；威联通：控制台 → WebDAV；小米智能存储自带）

## 安装运行

```powershell
cd nas-sync
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# 启动（主界面 + 托盘 + 后台同步）
.venv\Scripts\python main.py

# 只同步一轮后退出（调试 / 计划任务）
.venv\Scripts\python main.py --once

# 直接打开设置
.venv\Scripts\python main.py --settings
```

macOS 打包成 .app（需 Homebrew 的 Python 3.12）：

```bash
brew install python@3.12
PYTHON=python3.12 ./build_mac.sh     # 产出 dist/NasSync.app（首次打开需在
                                     # 系统设置 → 隐私与安全性 中放行）
```

## 使用

1. 启动后出现**状态主界面**（同步动画）；点右上角 **⚙** 打开设置
2. 填入 WebDAV 服务器地址，例如：
   - 群晖：`https://你的NAS:5006/dav`（注意端口 5006，不是 5005）
   - 威联通：`https://你的NAS:5005/webdav` 或 `http://你的NAS:8080/webdav`
3. 填入 NAS 账号密码，点 **测试连接**
4. 点 **添加**，选本地文件夹，再填 NAS 上的远端目录（如 `/同步/文档`）
5. 保存后按设定的间隔自动全量同步（默认 5 分钟）；**本地改动由文件监听秒级触发**，主界面 **立即同步** 可随时手动触发
6. 证书校验、同步间隔、开机自启都在设置页底部的 **高级设置** 里（默认折叠）

## 在家外同步（远程访问）

不要依赖 DDNS 域名直连——IPv6 前缀漂移会间歇性失效。永久方案见
[`deploy/README.md`](deploy/README.md)：**Tailscale**（推荐，设备直连）或
**Cloudflare Tunnel**（固定公网域名），隧道常驻 NAS，不再依赖某台电脑开机。
同步助手里把内网地址填「服务器地址」、穿透地址填「备用地址」，自动切换。

## 数据都存在哪

| 内容 | 位置 |
|------|------|
| 配置文件 | `%APPDATA%\nas-sync\config.json` |
| 同步状态库 | `%APPDATA%\nas-sync\state.db` |
| 回收站（被删除的本地文件） | `%APPDATA%\nas-sync\trash\` |
| 运行日志 | `%APPDATA%\nas-sync\nas-sync.log` |

> 账号密码在配置文件里做了 base64 混淆，防的是随手翻文件，
> 不防本机上的恶意软件。NAS 账号建议单独建一个只用于同步的用户。

## 打包成 exe（装到其他电脑）

已打包好**无控制台**版本，双击不会弹 cmd 窗口：

```
dist\NasSync.exe        ← 桌面快捷方式「NAS 同步助手」指向它
```

单文件 exe 可以直接拷到任何 Windows 电脑上用（每台首次运行填一遍 NAS 连接）。
重新打包：

```powershell
.venv\Scripts\pip install pyinstaller
.venv\Scripts\python -m PyInstaller --noconsole --onefile --name NasSync --collect-all customtkinter main.py
```

## 在 macOS 上打包

```bash
./build_mac.sh          # 自动生成 .icns 图标并打包出 dist/NasSync.app
```

说明：
- 依赖同 requirements.txt；pystray 在 Mac 上另需 `pip install pyobjc-framework-Cocoa`
- 首次打开 .app 需 系统设置 → 隐私与安全性 → 允许（未签名应用的正常流程）
- 平台差异已内置：字体自动切换苹方、开机自启等 Windows 特性在 Mac 上自动降级，
  文件定位用 Finder、目录监听用 FSEvents（watchdog 自动选择）
- Mac 上暂无「单实例锁」和「开机自启」开关（后续可加 LaunchAgent）

## 同步规则速查

| 本地 | NAS | 结果 |
|------|-----|------|
| 新文件 | — | 上传 |
| — | 新文件 | 下载 |
| 已删除 | 仍在 | NAS 上删除 |
| 仍在 | 已删除 | 本地进回收站 |
| 有修改 | 没变 | 上传 |
| 没变 | 有修改 | 下载 |
| 有修改 | 有修改 | 冲突：新的做主文件，旧的改名 `(冲突-…)` 留档 |

## 开发

```powershell
.venv\Scripts\pip install wsgidav cheroot pytest
.venv\Scripts\python -m pytest tests\ -v      # 单元/集成测试（含本地假 NAS）
.venv\Scripts\python tests\smoke_main.py      # 全链路冒烟
```

## 已知边界（v1.0）

- 只同步**文件**，空目录不同步（下轮有文件时自动建）
- 本地改动走**文件监听实时同步**（秒级）；NAS 侧的改动靠全量轮发现（默认 5 分钟，可调）
- 超大文件（>2GB）：已支持**块级增量**（改动只传变化块）；断点续传未做，中断后下轮自动重试（块级下重试代价很小）
- 已同步文件的改名按「删除 + 新增」处理（未同步的超长名改名是普通新增，无副作用）
- 文件名超出 NAS 文件系统 255 字节限制的会被跳过，主界面提供「待处理清单」
  （前后对照建议 + 定位文件 + 一键改名）
