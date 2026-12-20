# minas_dav_expand —— 让小米智能存储支持 Depth:infinity

## 背景

设备的 WebDAV 是 nginx/1.24.0 + dav-ext 模块，PROPFIND 的 `Depth: infinity`
被 403 拒绝（模块没实现递归列目录，也没有配置开关）。同步助手只能逐目录扫描，
弱 CPU 上一轮要一分多钟。

## 方案

在 NAS 本机跑一个轻量适配器（本文件旁的 `minas_dav_expand.py`，纯标准库）：

- 对外提供 WebDAV（默认端口 5010）；
- `Depth: infinity` 的 PROPFIND 在**本机回环**递归展开后合并成一个 207 返回；
  几百次隧道往返 → 一次请求，扫描从 ~90 秒降到几秒；
- **变更通道**（`--watch /pool0/data`）：用 inotify 监听存储树（内核事件、
  零磁盘读），对外提供 `GET /__changes?since=N`（仿 RFC 6578 语义）。
  同步助手借此**只同步变化的文件**（秒级），全量扫描降为 24 小时一次的兜底；
  适配器重启/事件积压时自动通知客户端转全量，不丢变更；
- **块级传输协议**（同步助手专用）：
  - `GET /__blocks/<path>` 返回分块哈希清单；`POST /__patch/<path>` 收变化块
    与复用清单，适配器单趟合并后「临时名 PUT → MOVE」安全落盘（规避该设备
    覆盖写不截断的损坏坑）——**改大文件只传变化块**；
  - `GET/PUT/POST /__upl/<path>` 全新文件分片上传：状态查询（断点续传）、
    按序号写 4MiB 块、校验暂存后同样安全落盘。GB 级文件逐块小请求传输，
    单片永不超时，中断后从暂存边界续传。
- 其余请求原样透传（上传/下载/删除/MOVE 都走它，同步助手无感）。

## 对 NAS 的影响

| 维度 | 影响 |
|------|------|
| 磁盘 | 无写入、无磨损（只读列目录） |
| CPU/内存 | 每次全量扫描有一个几秒钟的递归+XML 合并尖峰（响应约 5-10MB），4GB 内存足够 |
| 系统 | 不改系统 nginx、不装任何包、不写系统目录；进程随停随删 |
| 风险 | 低。适配器崩了最多是 5010 端口不可用，同步助手会自动回退逐目录模式或改回 5000 |

建议保持 5 分钟以上的全量扫描间隔，不要把它当高频 API 用。

## 部署（SSH 登录 NAS 后）

```sh
# 1. 把脚本拷到 NAS（在电脑上执行；NAS_IP 换成实际地址）
scp minas_dav_expand.py user@NAS_IP:/tmp/

# 2. 在 NAS 上确认有 python3（小米智能存储一般是有的）
python3 -V

# 3. 后台启动（默认 5010 → 本机 5000；--watch 开变更通道）
nohup python3 /tmp/minas_dav_expand.py --port 5010 \
      --upstream https://127.0.0.1:5000 \
      --watch /pool0/data >/tmp/expand.log 2>&1 &

# 4. 回电脑上验证
curl -u 用户名:密码 -X PROPFIND -H 'Depth: infinity' \
     http://NAS_IP:5010/pool0/data/家庭云盘/B-高中物理题 | head -5
```

返回 207 且 XML 里包含深层子目录条目即成功。

## 同步助手配置

把 NAS 地址里的端口从 `5000` 改成 `5010`：

- 主地址：`http://192.168.31.64:5010/pool0/data/家庭云盘`
- 备用地址：`http://nas.tail47e5b0.ts.net:5010/pool0/data/家庭云盘`

同步助手的 `walk()` 会自动尝试 `Depth: infinity`，一旦适配器在线就走快路径；
适配器不在也没关系，自动回退逐目录扫描，行为与现在一致。

## 卸载 / 回退

```sh
pkill -f minas_dav_expand     # 停掉适配器
```

同步助手把地址端口改回 5000 即可，一切复原。
