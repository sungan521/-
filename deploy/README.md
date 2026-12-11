# 内网穿透永久方案（告别前缀漂移假故障）

## 为什么 DDNS 直连会「时好时坏」

你的域名走 DDNS + IPv6 直连时，地址 = `域名 → AAAA 记录 → 运营商分配的 IPv6 前缀`。
家宽 IPv6 前缀漂移（重拨号/换前缀）后，DNS 还指着旧前缀 → 「域名突然连不上」。
清 DNS 缓存只是治标，下次漂移还会再来。

**永久解法 = 不再依赖「域名 → 家里 IP」这条路**，让家里主动连出去建隧道：

| 方案 | 适合 | 特点 |
|---|---|---|
| **A. Tailscale（推荐）** | 自己/家人的设备同步 | 设备直连，100.x 固定地址永不漂移；不暴露公网，最安全；免端口映射 |
| **B. Cloudflare Tunnel** | 需要公网网址、免装任何软件 | 固定域名 + 真证书；任何人打开 URL 就能访问；隧道常驻 NAS |

两者都把隧道客户端**跑在 NAS 的 Docker 里**（不再依赖「电脑开着」），装好后一劳永逸。

---

## 方案 A：Tailscale（推荐，5 分钟搞定）

**思路**：NAS 和你的电脑/手机都加入同一个私有网络（tailnet），各自拿到一个
固定的 `100.x.x.x` 地址，无论家里怎么换前缀、人在外面连什么网，都能直达 NAS。

### 1. 开通

1. 打开 https://login.tailscale.com/start 用 GitHub/Google/邮箱注册
2. 管理后台 → **Settings → Auth keys** → Generate auth key：
   - 勾选 **Reusable**（可重复使用）、**Ephemeral 关闭**（设备掉线不消失）
   - 生成后复制 `tskey-auth-...`

### 2. NAS 上部署（Docker）

```bash
cd /volume1/docker/nas-tailscale   # 换成你 NAS 上的任意目录
# 把 docker-compose.tailscale.yml 和 .env 放进来
# .env 里写一行：TS_AUTHKEY=tskey-auth-你刚生成的
docker compose up -d
```

### 3. 装客户端

- Windows/Mac：https://tailscale.com/download → 安装 → 登录同一账号
- iPhone/Android：应用商店搜 Tailscale → 同账号登录
- 打开管理后台 → **Machines**，能看到 `nas` 和你的设备，记下 NAS 的 `100.x.x.x`

### 4. 同步助手填什么

设置 → NAS 连接：

| 栏位 | 值 |
|---|---|
| 服务器地址 | `https://192.168.31.64:5000/pool0/data/家庭云盘/`（在家走内网，最快） |
| 备用地址 | `https://100.x.x.x:5000/pool0/data/家庭云盘/`（在外面走 Tailscale，永不漂移） |

主地址不通时自动切备用（已内建），在户外也会无感走 Tailscale。
自签证书关掉「校验 HTTPS 证书」即可。

---

## 方案 B：Cloudflare Tunnel（要公网网址时用）

**思路**：NAS 上跑 `cloudflared` 主动连到 Cloudflare，对外提供固定域名
（如 `nas.xyzs.ink`），带真证书。前缀怎么漂都不影响——DNS 只指向 Cloudflare 的
固定入口，你家只是「打电话出去」的一方。

### 1. 开通

1. 域名（xyzs.ink）的 DNS 托管到 Cloudflare（免费）
2. Cloudflare Zero Trust 控制台 → **Networks → Tunnels → Create a tunnel**
   - 选 **Cloudflared**，起名 `nas`，得到一个 `TUNNEL_TOKEN`
3. 隧道详情里加 **Public Hostname**：
   - Hostname: `nas.xyzs.ink`（或任意子域）
   - Service: `https://127.0.0.1:5000`
   - 勾选/设置 **TLS → No TLS Verify**（NAS 是自签证书）

### 2. NAS 上部署（Docker）

```bash
# .env 里写一行：CF_TUNNEL_TOKEN=eyJhIjoi...（第1步得到的）
docker compose -f docker-compose.cloudflare.yml up -d
```

### 3. 同步助手填什么

| 栏位 | 值 |
|---|---|
| 服务器地址 | `https://192.168.31.64:5000/pool0/data/家庭云盘/` |
| 备用地址 | `https://nas.xyzs.ink/pool0/data/家庭云盘/`（真证书，可勾选校验） |

⚠️ 公网可访问意味着暴露面变大：NAS 账号密码要够强（你的密码强度没问题），
建议只开 WebDAV 必要目录，或者在 Cloudflare 加一层 **Access**（邮箱验证才放行）。

---

## 免登录（一次配置，永久有效）

默认情况下设备密钥 180 天过期、换网络偶尔要重新授权——按下面两步就彻底免掉：

1. **用 Auth Key 注册设备**（不弹浏览器、不出现登录界面）：
   - Windows 一把梭：`setup_windows.ps1 -AuthKey tskey-auth-你的密钥`
   - NAS 就是 docker compose 里的 `TS_AUTHKEY`（已内建）
2. **关掉密钥过期**（一次性，网页上点一下）：
   - 打开 https://login.tailscale.com/admin/machines
   - 每台设备 → 右侧 `...` → **Disable key expiry**
   - 之后设备永远在线有效，重装系统前都不用再登录；重装后重跑一次脚本即可

Auth Key 生成时勾选 **Reusable**（可重复用），可给家里每台设备用同一把。

## 自己的组网面板（替代官方界面）

Tailscale 官方客户端闭源，界面改不了——但你不需要它的界面。
同步助手内置了**组网面板**（和主程序同一套设计语言）：

- 主界面底部「组网状态」条：一眼看到连接状态、本机 `100.x` 地址、在线设备数
- 点开是完整面板：连接状态徽章（动画）、设备列表（NAS 行高亮）、一键连接/断开、直达管理后台
- 托盘右键也有「组网状态」入口

官方程序退居后台当服务用，**平时完全不用打开它**。

---

## 怎么选

- **就自己和家人几台设备** → 方案 A（Tailscale）。更安全、更简单、免费额度完全够。
- **要给不装软件的人/设备访问**（比如临时给别人一个网址）→ 方案 B。
- 两个也可以同时跑：Tailscale 管自己的设备，Cloudflare 管对外分享。

装好后把「电脑通道」（home.xyzs.ink:18443）退役掉——它的活由 NAS 上的常驻隧道接管，
不再需要开着某台电脑。
