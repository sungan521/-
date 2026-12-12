# nas-sync 工作交接（2026-12-12，UI 像素对齐收尾 + NAS 适配器待加固）

> 本文是给「换一台电脑继续做」的完整交接。读完第 0、5、6 节即可开工；其余是背景与证据。

> **进展更新（2026-12-12 深夜，Windows 侧会话完成）**：
> - **T1 已完成并部署**：适配器根因是 PROPFIND 请求体**双读死锁**（非软链接环）+ MOVE 的 Destination 未重写；
>   已修复并加装并发展开/深度条目上限/防环/上游超时。watch 路径修正为
>   `/nas/pool0/u625306858/data/家庭云盘`（原 `/pool0/data` 在文件系统上不存在）。线上验收 5/5。
> - **T2 已完成**：端口 5010、变更通道 `/__changes` 已启用（inotify 日志「变更通道已启用」），
>   客户端增量编排工作正常（事件风暴按设计转全量）。
> - **新增块级 delta**：`/__blocks` 清单 + `/__patch` 差量上传 + Range 差量下载；
>   实测 40MB 文件改 2KB → 只传 1 个 4MiB 块；任何失败自动回退整传。
> - **Windows 端修复**：skin.py 字体链跨平台化（旧版在 Windows 因 Hiragino 缺失启动即崩）；
>   修合并引入的零传输误判（丢改动）与 infinity 目录泄漏。
> - 剩余待办：T3（设置界面重设计）、T4（按钮去留）；push 三个本地提交待网络恢复。

## 0. 一句话现状

桌面端（macOS/Windows）NAS 双向同步助手已完整可用（含事件驱动秒级增量与块级 delta）；
**适配器已加固并部署、5010 变更通道已启用**。设置界面重设计尚未开始。

## 1. 项目是什么

- 目录：`/Users/zelda/nas-sync`（本文以仓库根为基准）；远端 `https://github.com/sungan521/-.git`
- 功能：与小米智能存储（MINAS）NAS 做双向 WebDAV 同步（本地目录 ↔ NAS 目录），
  含冲突规则、批量删除保险丝、回收站、变更增量、内置 Tailscale 组网、mac 托盘/打包。
- 栈：Python 3.12 + customtkinter 6（UI 全部为 Canvas + PIL 烘焙图层，无 CTk 控件底块）、pyinstaller 打包。
- 目标 NAS：`https://192.168.31.64:5000/pool0/data/家庭云盘`，备用 `nas.tail47e5b0.ts.net`；
  设备 WebDAV 是 nginx/1.24.0 + dav-ext（`Depth:infinity` 403、覆盖写不截断——两者都已在客户端/适配器侧处理）。

## 2. 新电脑环境搭建

```sh
git clone https://github.com/sungan521/-.git nas-sync && cd nas-sync
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt customtkinter pyinstaller
export PATH="/opt/homebrew/bin:$PATH"        # mac 上建议
.venv/bin/python main.py                      # 源码直跑
# 打包：
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple PYTHON=python3.12 ./build_mac.sh
pkill -f "/Applications/NasSync.app"; rm -rf /Applications/NasSync.app \
  && cp -R dist/NasSync.app /Applications/ && open /Applications/NasSync.app
```

- 运行时配置（**不入 git**，含密码/密钥）：`~/Library/Application Support/…` 由 `nassync.config.config_path()`
  定位（新机器上首次启动在「设置」里填 NAS 地址/账号、Tailscale authkey 即可）。
  `config.json`/`state.db`/`*.log`/`tsstate/` 均已 gitignore。
- git 推送需在新机器上自备凭据（GitHub PAT 或 gh auth）。**不要把 PAT 写进任何仓库文件**。
- NAS 若需远程部署：本机有专用密钥 `~/.ssh/nas_deploy`（公钥 `ssh-ed25519 … nas-sync-deploy`，
  需已装入 NAS 的 `~/.ssh/authorized_keys`；换机器要带私钥或重新生成）。

## 3. 已完成的工作（全部已实现并验证）

**同步引擎（`nassync/engine.py`）**：mtime 相同零传输跳过（±1s 容差）；冲突按修改时间留新不留副本；
批量删除保险丝（一次删除过多则整体跳过并提示）；账本批量提交；回收站 30 天清理。

**WebDAV（`nassync/webdav.py`）**：防系统代理劫持隧道（自建 socket 隧道）；16 路扫描并发；
`Depth:infinity` 快路径（被 403 自动回退逐目录；另有「伪递归防呆」——服务器悄悄折叠成一层会被识破回退，防误删）；
**安全覆盖写**（临时名 PUT + MOVE + 回读校验，绕开设备「覆盖写不截断」的损坏坑，真机验证过 1MB→512KB）。

**变更通道（双层，Syncthing 式）**：
- 客户端 `sync_incremental`：每轮先问 `/__changes?since=N`，只同步变化路径（目录事件展开账本+远端子树防漏）；
  事件风暴 >150 自动转全量；首轮/强制/每 24h 必做全量兜底；适配器重启或事件积压由序号比对识破并转全量。
- NAS 侧 `deploy/minas_dav_expand.py`：inotify 监听存储树（零磁盘读、<1MB 内存，无 inotify 退化轮询）+
  `Depth:infinity` 本机展开合并。**12 项测试全过**（序号/重启/积压、推送、临时文件过滤、目录展开、风暴回退等）。
- 客户端已完全向后兼容：适配器不在就走全量，行为与旧版一致。

**内置 Tailscale**：守护未跑自动降级内置；UI 与同步共用一路 socket；authkey 失效转浏览器登录；SOCKS 端口防撞/防自引用。

**UI（今天完成，验收图 = `mimo-paste-1797076091564-a4e77x.png`，源出 `design-demos/第二季-静态真玻璃.html` B 流霞粉紫）**：
- `nassync/skin.py`（新文件）：整窗背景/玻璃卡/胶囊/按钮全部 PIL 2x 烘焙；
  `text_png`/`text_run_png` 文字精渲染（Hiragino W3/W6 + SFNS + Apple Symbols 三级字形兜底，支持混排字色/字重/绝对字距/透明度）。
- `nassync/home.py`：Canvas 叠图式主界面（无 CTk 控件底块）；文字位置按验收图逐行实测对齐（≤1px）；
  明细卡行数随同步对数量动态烘焙（1..3 行）；吉祥物贴纸 `assets/mascot.png`（从验收图抠出）。
- 验收结果：12 个色点全 Δ<24（合计 258→11）；文字墨迹行与目标逐行一致；色网平均 Δ≈16，
  残差仅字形轮廓（Hiragino vs 图中 PingFang，后者系统装不上）。对比图可用 `tests/ui_composite.py` 复现。

**其他**：mac 托盘 AppKit 主线程修复、Finder 定位、中文字体/长串显示、全程进度条、暂停继续、
配置即时生效、失败 30s 快速重试、`design-demos/` 设计稿（已入库）。

## 4. 本次提交的状态

HEAD 为 `c079e4a`（README）。本次一并提交的未入库内容：
8 个修改文件（engine/webdav/main/theme/home、deploy 适配器+文档、icon）+ 新文件
`nassync/skin.py`、`nassync/assets/mascot.png`、`design-demos/`、`refs/`、
`tests/test_engine_rules.py`、`tests/test_dav_integration.py`、`tests/test_changefeed.py`、
`tests/ui_composite.py`、`tests/ui_diff.py`（由 /tmp 收编，路径已相对化）。
`refs/`（App Store 截图参考，版权属第三方）**未入库**，留在原电脑上；需要时在新机器重新收集。

## 5. 待办任务（按优先级）

### T1（先做）适配器加固 + 更新部署 —— 现场是坏的
**现场实测（2026-12-12 22:00 左右，经 192.168.31.64:5010）**：
- 进程在跑（`Server: minas-dav-expand/1.0 Python/3.12.4`），但**是旧版**：`GET /__changes?since=0`
  被原样转发到上游（新版会自己应答 200 JSON 或 404 "watcher disabled"），说明部署的是加变更通道之前的版本。
- **PROPFIND 全部卡死**：`B-高中物理题`（12,705 文件）的 `Depth:infinity` 5 分钟无响应；
  之后连最小目录 `/pool0/data/` 的 `Depth:1` 也 20s 超时；而**直连上游 :5000 同请求 0.1s 返回**。
  GET 仍正常（0.1s）。疑似大目录递归展开在弱 CPU 上跑飞（可能软链接成环/无上限）拖死 PROPFIND 路径。
- 同步助手配置仍指 **5000**，所以同步未受影响（先别切 5010）。

**要改（`deploy/minas_dav_expand.py`）**：
1. 上游每请求加超时（如 15s）+ 重试一次；展开加**深度上限**（如 32）、**条目上限**（如 5 万）、
   **防环**（`os.path.realpath` 去重 visited 集合——重点怀疑软链接环）；
2. 展开改**有界并发**（如 8 线程取目录），合并 XML 流式拼接，控制内存；
3. 确认 `do_PROPFIND`：`Depth != infinity` 一律快速 `_proxy()`（现场 Depth:1 也卡，需回归验证这条路径）；
4. 保持 `/__changes` 语义不变（`{"seq","ok","paths":[{p,d}]}`，`since` 单调序号，
   重启/积压置 `ok=false` 让客户端转全量）。

**部署/验证（在 NAS 上，SSH）**：
```sh
pkill -f minas_dav_expand                      # 先停掉现在卡死的旧进程
scp deploy/minas_dav_expand.py user@NAS_IP:/tmp/
nohup python3 /tmp/minas_dav_expand.py --port 5010 \
      --upstream https://127.0.0.1:5000 --watch /pool0/data >/tmp/expand.log 2>&1 &
# 验证（可从 Mac 执行；密码用你自己的）：
#   GET  /pool0/data/           -> 200（秒回）
#   PROPFIND Depth:1  /pool0/data/ -> 207（秒回）
#   PROPFIND Depth:infinity B-高中物理题 -> 207 且 entries≈12705（几十秒内）
#   GET /__changes?since=0 -> 200 JSON（ok/seq/paths）
#   /tmp/expand.log 有「变更通道已启用」
```

### T2 切端口启用增量
设置里两个地址 5000→5010（`https://192.168.31.64:5010/pool0/data/家庭云盘` 与
`https://nas.tail47e5b0.ts.net:5010/pool0/data/家庭云盘`）。应用日志出现「[增量 …]」即生效；
预期每轮 ~93s→约 1s、每日请求 8.6 万→约 1500。回退：`pkill -f minas_dav_expand` + 端口改回 5000。

### T3 设置界面同风格重设计（未开始）
用 `skin.py` 同一套材质/字阶（参考 `design-demos/设置对比.html`），要求「清晰、方便」，静态无动效。

### T4 按钮去留（等用户拍板）
验收图卡片下方空区是空的；现保留「立即同步/暂停」两枚按钮（功能必需）。用户可能要求去掉/换位置/改轻量样式。

### T5 小项
- 明细卡 l2 长串截断宽度按目标图复核（现 ≤56 字截断）。
- 说明牌文案现用验收图原文（「玻璃内的柔光＝背景光晕的模糊副本…」），如需产品化文案等用户定。
- 公网 IPv6 直连方案（当时给过）：日常同步仍建议走 Tailscale（加密不暴露端口）；IPv6 留作部署/应急通道，
  WebDAV :5000 直接暴露公网有被扫号风险。

## 6. 关键技术知识（继续 UI/调试必读，都是踩过的坑）

**验收图坐标校准**：目标图含页面暗底，窗口在图内 x 偏移 −12.5px（`css_x=(img_x+12.5)/2`）、y 无偏移；
图内假标题栏 42px；**画布 = 目标图 css_y − 43**（原生标题栏 32px 在画布之上）。窗口实测 920×589=32+557。

**macOS Tk**：`overrideredirect(True)` 是空操作（窗口始终带 32px 原生标题栏）；Canvas 无 `cursor` 选项；
CTk 6 控件必画底色（真透明只能用 Canvas 图层）。

**Pillow 13 陷阱**：
- `ImageDraw` 对 RGBA **不做 alpha 混合**（fill 直接替换像素）→ 半透明圆角块必须画独立层再
  `alpha_composite`（见 `skin._blit`）；`ImageDraw.Draw(im,"RGBA")` 在 13 上同理无效。
- **letter-spacing 是绝对 px**：`tr = tracking * S`，不是 `tracking * fontpx`（曾把字距放大成字号倍数）。
- RGBA 整体高斯模糊会让透明区黑边渗色（灰泥）→ 只模糊 alpha 遮罩、RGB 纯色层再 `putalpha`。
- `Image.alpha_composite(layer, (x,y))` 支持负偏移（自动裁剪）；`paste(rgba, mask=)` 不处理 alpha。

**字形**：Hiragino Sans GB.ttc（index 0=W3 / 2=W6）；缺字级联 Hiragino → SFNS.ttf → Apple Symbols.ttf
（`↔` 在 SFNS、`⚙` 只有 Apple Symbols 有）。**缺字判定必须比对 .notdef（U+FDD0）的实际像素**——
只比 bbox 会把「中/内/的」等常用汉字误判为缺字（bbox 与豆腐块巧合相同）。
文字图要**裁到墨迹 bbox**，`anchor="w"` 才等于「墨迹左端/垂直居中」，可与实测行对齐。

**玻璃合成顺序**：卡片底＝该处真实背景（含光晕）+ 白纱 16% + 磨砂克隆光晕（blur 26px saturate 1.5）+
veil 渐变 + sheen 描边；**外影在元素背后**——先裁干净底再合成阴影再盖卡，否则影子渗进卡内；
玻璃卡 z-index 6 的外影会盖住右列卡片左缘（目标图左缘晕染就是这么来的）。

**无头整界面验收法**（无需截屏权限）：`tests/ui_composite.py` monkeypatch
`ImageTk.PhotoImage.__init__` 存 `_pil` + `Canvas.create_image/itemconfigure` 记录，
把 `home.py` 的全部图层离线合成到 `render_home_chrome()` 上存 PNG；
`tests/ui_diff.py` 按上面的校准公式对目标图逐点/逐行比对（12 色点 + 墨迹行）。
改 UI 后跑这两个脚本自查，**不要拿中间稿去烦用户**（用户明确要求）。

**设计源**：布局/字号/颜色以 `design-demos/第二季-静态真玻璃.html`（B 变体 CSS）为准，
像素以验收图为准（HTML 与截图有 1-3px 出入时信截图）。方向门禁记录在 `design-demos/direction-approved.md`。

## 7. 验收标准

1. UI：与验收图并排无明显差异（色点 Δ<24、文字行对齐）；无动效；按钮差异见 T4。
2. 同步：`tests/test_engine_rules.py`、`tests/test_dav_integration.py`、`tests/test_changefeed.py` 全绿
   （运行：`.venv/bin/python tests/test_engine_rules.py` 等，脚本内部自带断言打印）。
3. 适配器：T1 的验证清单全过，应用日志出现「[增量 …]」。

## 8. 安全注意

- 配置文件含 NAS 密码与 Tailscale authkey（不入 git）；新机器用设置界面重新填，勿写进仓库。
- GitHub 推送凭据新机器自备；NAS SSH 建议密钥登录（`nas_deploy` 公钥）。
- 公网 IPv6 暴露面：SSH 用密钥没事；WebDAV 端口勿长期直暴露公网，日常走 Tailscale。
