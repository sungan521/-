# nas-sync 工作交接（2026-12-12/13，UI=v4 深空薄荷定稿 + 适配器已上线）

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

> **决策与修复（2026-12-13，mac 侧会话）**：
> - **UI 验收标准定为 v4 深空薄荷横排布局**（用户拍板「UI 就按最新的来」）；
>   旧的流霞粉紫验收图与逐像素校准脚本作废（含 `tests/ui_composite.py`、`tests/ui_diff.py`，已删除）。
>   视觉验收用 `tests/shot_v4.py`（需屏幕录制权限）；无头骨架验收用 `tests/ui_smoke.py`。
> - **冲突仲裁语义定稿**：两边都改、内容不同、mtime 差在 2.5s 容差内分不出先后 → **倾向上传（本地赢）**，
>   防止下载覆盖吞掉本地刚做的改动（`engine.py` 冲突分支，与 `test_engine_rules` 期望一致）。
>   **用户已确认（2026-12-13）：分不出先后时本地赢、覆盖不留档**；Windows 端 exe 已按此重建部署。
> - **回归修复**：补足上述仲裁分支（原零传输修复只修了跳过判定）；changefeed 测试随机端口 +
>   atexit 兜底清理（固定端口会被崩溃残留的适配器占用→假红）；`tests/test_changefeed.py`
>   脚手架补齐合并后新增的统计字段；`GradientButton` 保留 `text` 引用供测试读取。
> - **清理**：删除无引用的 `nassync/skin.py`（旧 Canvas 渲染器）、`assets/mascot.png`、
>   `assets/icon_src.png`（均在 git 历史 4d078ad 可找回）；新增 `requirements-dev.txt`
>   （pytest / wsgidav / cheroot，测试专用）。

## 0. 一句话现状

桌面端（macOS/Windows）NAS 双向同步助手完整可用（秒级增量 + 块级 delta 已上线）；
适配器已部署运行于 5010；**UI 以 v4 深空薄荷横排布局为准**（四页原地切换）。
待办：T3 设置页视觉精修、T4 按钮文案/位置按 v4 复核，以及 mac 真机视觉复核（截屏权限）。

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

## 5. 任务状态与待办

### ✅ T1 适配器加固 + 部署（已完成，线上验收 5/5）
根因：PROPFIND 请求体**双读死锁**（读 Content-Length 后代理再读一次）+ MOVE 的 Destination 未重写。
已加：并发展开、深度/条目上限、防环、上游超时；watch 路径用 `/nas/pool0/u625306858/data/家庭云盘`。
若需重部署/回退：`pkill -f minas_dav_expand`，`scp deploy/minas_dav_expand.py` 后
`nohup python3 minas_dav_expand.py --listen 0.0.0.0:5010 --upstream https://127.0.0.1:5000 \
  --watch /nas/pool0/u625306858/data/家庭云盘 >/tmp/expand.log 2>&1 &`（参数以脚本 --help 为准）。

### ✅ T2 切端口启用增量（已完成）
配置已指 5010，`/__changes` 与块级 delta（`/__blocks`/`/__patch`/Range）均在用。
回退：`pkill -f minas_dav_expand` + 地址端口改回 5000。

### T3 设置页视觉精修（待做）
v4 已把设置改为**页内面板**（`show_pane("settings")`，不再弹窗）；按深空薄荷设计语言核对
间距/层级/文案是否已收敛（参考 `v4_settings.png` 与 `design-demos/设置对比.html` 的诉求：清晰、方便）。

### T4 按钮复核（待确认）
v4 主按钮为 `GradientButton("立即同步")` + `CTkButton("暂停")`（状态区下方，见 `v4_status.png`）。
旧验收图里该处为空的问题随新设计自然消失——如对文案/位置/尺寸仍有意见，在此迭代。

### T5 小项
- mac 真机视觉复核：`tests/shot_v4.py` 需先给宿主开屏幕录制权限；无权限时跑 `tests/ui_smoke.py` 做骨架校验。
- 明细行长串截断宽度按 v4 真机观感复核。
- 公网 IPv6：日常同步仍走 Tailscale（加密不暴露端口）；IPv6 留作部署/应急通道。

## 6. 关键技术知识（继续 UI/调试必读，都是踩过的坑）

**截图坐标校准（方法论通用，数值属旧设计史料）**：对任意目标截图，先量三件事——裁切偏移、
标题栏高度、内容区映射；旧流霞粉紫验收图的实测值是 x 偏移 −12.5px（`css_x=(img_x+12.5)/2`）、y 无偏移；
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

**UI 验收（v4 架构 = 原生 CTk 控件）**：无头跑 `tests/ui_smoke.py`（构造真实 HomeWindow、
校验四页骨架/文案/切页，专抓合并后属性缺失类崩溃）；视觉用 `tests/shot_v4.py` 截四页图
（macOS 需屏幕录制权限）。旧 Canvas+PIL 合成验收法已随旧架构退役（脚本已删）。
改 UI 后自查，**不要拿中间稿去烦用户**（用户明确要求）。

**设计源**：当前为 **v4 深空薄荷横排布局**（令牌在 `nassync/theme.py`，组件在 `nassync/widgets.py`，
参考图 `v4_*.png`）。旧流霞粉紫时代的设计源 `design-demos/第二季-静态真玻璃.html` 与
`design-demos/direction-approved.md` 仅作历史参考。

**内置 Tailscale（windows-mode=dev）生命周期坑**（2026-12-13 卸载系统版后实测）：
非管理员跑 tailscaled 必须 `--windows-mode=dev`（管道前缀限制，日志原话：socket must be under
`\\.\pipe\ProtectedPrefix\Administrators\` or pass `--windows-mode=dev`）；而 dev 模式把守护
生命周期挂在客户端连接上——**最后一个 LocalAPI 客户端断开即掉线**，`tailscale up` 一次性命令
退出就会触发（"client disconnected … disconnecting Tailscale"），登录/路由被拆、SOCKS 永远不通。
修法＝常驻一个客户端（`tailscale debug daemon-logs` 流式命令），见 `tailscale_embedded.py`
`_start_keepalive()`。另两个配套事实：①裸命名管道手写 HTTP 会被 401（"Unable to impersonate
… until data has been read from that pipe"），鉴权别绕过 CLI；②`url_backup` 必须 `http://`——
适配器 :5010 是明文 HTTP，`https://` 打过去 TLS 握手直接失败（LAN 未认证 451 是正常应答，
带认证 PROPFIND 207 即通）。诊断脚手架：`tests/probe_ts_ports.py`（起套件打端口矩阵）、
`tests/probe_auth_cmp.py`（LAN vs 隧道带认证对照）。

**大文件传输坑（2026-12-20，4.2GB 专辑 zip 实测）**：
- `http.client` 的**请求行只吃 ASCII**——dav_path 单次解包后含明文中文，原样发给
  上游会 `UnicodeEncodeError`（适配器返回 502，表象是「连不上 NAS」）。修法＝
  适配器 `_upath()`（折重复斜杠 + `quote(safe="/%")`）统一处理上游路径；
  `/__blocks`/`__patch`/`__upl` 三端点共用。此坑曾让 `/__patch` 在生产静默失效
  （客户端 delta 失败自动回退整传，测试用的 wsgidav 太宽容没暴露）。
- 新文件无远端清单 → 走**分片上传 `/__upl`**（暂存+断点续传+安全落盘，协议见
  `deploy/minas_dav_expand.md` 方案节）；单片 4MiB 永不超时。整传/落盘的超时按
  文件大小放宽（`max(120, MB)+60`），上游大写入用独享连接（`Upstream.request(timeout=)`）。

## 7. 验收标准

1. UI：与验收图并排无明显差异（色点 Δ<24、文字行对齐）；无动效；按钮差异见 T4。
2. 同步：`tests/test_engine_rules.py`、`tests/test_dav_integration.py`、`tests/test_changefeed.py` 全绿
   （运行：`.venv/bin/python tests/test_engine_rules.py` 等，脚本内部自带断言打印）。
3. 适配器：T1 的验证清单全过，应用日志出现「[增量 …]」。

## 8. 安全注意

- 配置文件含 NAS 密码与 Tailscale authkey（不入 git）；新机器用设置界面重新填，勿写进仓库。
- GitHub 推送凭据新机器自备；NAS SSH 建议密钥登录（`nas_deploy` 公钥）。
- 公网 IPv6 暴露面：SSH 用密钥没事；WebDAV 端口勿长期直暴露公网，日常走 Tailscale。

## 9. 备注：本轮修复的判断点（供另一台电脑复核「是否有必要」）

> 背景：UI 已由用户确认收官（「界面没问题了」）；mac 侧对同步下来的树做了回归修复与清理后推送。
> 下列每条都是**我做的判断**，理由与复核点写在旁边——在另一台电脑上看时，觉得不必要的可以直接撤
> （除标注外均可 `git checkout <file>` 找回）。

> **Windows 侧复核结论（2026-12-13，用户拍板）**：
> - 冲突仲裁语义**定稿确认**：容差内分不出先后 → **本地赢（上传）、覆盖不留档**（不改为
>   「远端赢」或「改名留档」）；exe 已按含此修复的代码重建，Windows 端完成部署。
> - 清理类删除（skin.py / ui_composite / ui_diff / 旧资产）**确认保留删除**，不再找回；
>   旧版无用代码就此出库。其余测试健壮性与工具改动一并采纳。
> - **系统版 Tailscale 已卸载**（用户要求），应用自动切内置模式。排查出 dev 守护掉线与
>   url_backup scheme 两个问题并修复（详见 §6 组网坑）；设置已补组网 Auth Key（deploy/.env
>   同源），配置 url_backup 已改 http。tailnet 链路实测 PROPFIND 207 畅通。
> - **2026-12-20 部署 `e54096b`**（方向引擎生效、SOCKS 自动探测、建对确认页）：27 项测试 +
>   ui_smoke 全绿，exe 重建并真机验证（内置组网三进程正常、同步运行）。

**判定「有必要」建议保留的（防御性修复，无行为风险）**

1. `engine.py` 冲突仲裁加容差（`l_sig[1] >= r.mtime - MTIME_TOL` → 上传）：
   原因＝合并的零传输修复只改了跳过判定，仲裁分支仍是裸时间比较，容差内分不出先后时会
   **下载覆盖本地刚改的文件**（丢改动）。**语义已由用户确认定稿：分不出先后时本地赢、不留档**；
   若将来要改「远端赢/两边留档」，改这一行即可。语义与 `tests/test_engine_rules` 的期望一致。
2. `tests/test_changefeed.py` 随机端口 + atexit 清理：固定 5021 会被崩溃残留的适配器占用 →
   下次跑出假红（我已误判过一轮）。纯测试健壮性，建议保留。
3. `tests/test_changefeed.py` 脚手架补齐 `last_files/tx_up/...` 字段：`__new__` 跳过 `__init__`
   的测试必须随新字段同步维护，否则整套跑不起来。建议保留。
4. `requirements-dev.txt`（pytest/wsgidav/cheroot）：测试专用依赖，此前靠手工 pip 装，
   新环境跑 `test_delta` 会莫名失败。若喜欢单文件依赖可并回 `requirements.txt`（不影响打包）。

**判定「有必要」但属清理类（可逆，觉得过度就找回）**

5. 删 `nassync/skin.py`：旧 Canvas+PIL 渲染器，v4 起全库无引用（widgets.py 有自己的跨平台字体链）。
   复核点＝若另一台机器在途工作还要用它的 `text_run_png`（Hiragino→SFNS→Apple Symbols 三级字形
   兜底、混排/字距/透明度），`git checkout 4d078ad -- nassync/skin.py` 取回；那套字形知识在 §6 有文字版。
6. 删 `tests/ui_composite.py`、`tests/ui_diff.py`：旧架构（Canvas 图层离线合成 + 旧验收图逐点比对）
   的产物，v4 用原生 CTk 控件后前者跑不通、后者的校准对象（流霞粉紫图）已废。
   复核点＝若未来又做 PIL 图层界面，合成思路可从 4d078ad 找回。
7. 删 `assets/mascot.png`、`assets/icon_src.png`：旧设计/中间产物，无引用。`icon_src2.png` 保留
   （现役 `icon.png` 的来源）。

**新添工具与小改动（无争议，说明用途）**

8. `tests/ui_smoke.py`（新）：无头构造真实 HomeWindow，校验四页骨架/文案/切页——专治合并后
   「新属性没人初始化」的启动崩，且不需要屏幕录制权限。复核点＝断言目前偏骨架级，要更细可加。
9. `nassync/widgets.py` `GradientButton.text`：文案是烘进图片的，留一份引用供测试/无障碍读取。
   纯增量字段，建议保留。
10. `tests/shot_v4.py` 文件头注明 macOS 屏幕录制权限要求（ImageGrab 无权限时的替代做法）。

**补记（2026-12-18，连接类修复）**

13. `webdav.connect_with_fallback` 自动探测内置组网代理（`_auto_socks`）：三个 UI 侧连接点
   （添加同步对、设置页两处测试连接）此前都没传 `socks`，tailnet 域名走本地 DNS 解析失败，
   表现为「同步正常但添加/测试连接报连不上 NAS」。现在未显式传 socks 时自动探测
   `127.0.0.1:18085`（socks5h，远程解析）——一处修复覆盖所有调用点。
   复核点＝若不想让 webdav 隐式依赖组网模块，可改回逐点显式传 `self.tsnet.socks_proxy`。
14. 配置地址改端口时注意协议：**适配器 5010 是纯 HTTP 监听**（上游 5000 才是 HTTPS）。
   曾把 `https://…:443` 直接改成 `https://…:5010` → TLS 握手报「证书校验失败」，连接全断。
   正确写法 `http://192.168.31.64:5010/…` 与 `http://nas.tail47e5b0.ts.net:5010/…`。

**顺带提醒（不是问题）**

11. 打包发生在推送之前，`/Applications/NasSync.app` 含上述全部改动；另一台机器重新打包即得一致版本。
12. T3（设置页视觉精修）、T4（主按钮细节）在 UI 收官后**很可能没必要做了**——是否关闭由你在
    另一台电脑看完 v4 真机效果后定；关掉的话把 §5 对应条目标记为「取消」即可。
