"""极简 WebDAV 客户端，只实现同步需要的几个动词。

PROPFIND Depth:1 逐层列目录（比 Depth:infinity 兼容性好，
群晖/威联通/nginx-dav 都稳）。
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse

import requests

from .util import rel_key

_NS = {"d": "DAV:"}
_PROPFIND_BODY = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:"><d:prop>
<d:resourcetype/><d:getcontentlength/><d:getlastmodified/><d:getetag/>
</d:prop></d:propfind>"""


class WebDavError(RuntimeError):
    pass


class UplUnavailable(WebDavError):
    """/__upl 分片上传端点不可用（旧适配器/非适配器）→ 调用方回退整传。"""


def friendly_error(err: Exception | str) -> str:
    """把底层网络异常翻译成人话。"""
    s = str(err)
    low = s.lower()
    if "10060" in s or "timed out" in low or "timeout" in low:
        return "连接 NAS 超时，请检查网络"
    if "unexpected_eof" in low or "eof occurred" in low:
        return "连接被中断（组网隧道刚建好时偶发，会自动重试）"
    if "certificate" in low or "ssl" in low:
        return "证书校验失败（自签证书请在高级设置中关闭校验）"
    if "connection" in low or "failed to establish" in low or "10061" in s:
        return "连不上 NAS，请检查网络或地址"
    if "401" in s:
        return "账号或密码错误"
    return s[:80]


def _is_ip_host(url: str) -> bool:
    host = urlparse(url).hostname or ""
    parts = host.split(".")
    if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return True
    return ":" in host  # IPv6 字面量


def _auto_socks() -> str:
    """内置组网（userspace tailscaled）在跑时，tailnet 域名必须经其 SOCKS5 远程解析；
    调用方没显式传 socks 时自动探测本地 SOCKS 端口，避免各 UI 连接点漏传。"""
    try:
        from .tailscale_embedded import SOCKS_PORT
        import socket

        s = socket.socket()
        s.settimeout(0.2)
        try:
            s.connect(("127.0.0.1", SOCKS_PORT))
        finally:
            s.close()
        return f"socks5h://127.0.0.1:{SOCKS_PORT}"
    except OSError:
        return ""


def connect_with_fallback(urls: list[str], username: str, password: str,
                          verify_ssl: bool = True, prefer_url: str = "",
                          meta_timeout: float = 10.0, socks: str = "",
                          ) -> tuple["WebDavClient", str]:
    """按顺序尝试地址，返回第一个 ping 通的客户端和它使用的 URL。

    prefer_url 是上次成功的地址（粘性优先），避免每次先撞死地址。
    IP 直连地址（内网/100.x）自动跳过证书校验（自签）；域名地址按 verify_ssl 严格校验。
    """
    candidates = [u for u in urls if u]
    if prefer_url in candidates:
        candidates.remove(prefer_url)
        candidates.insert(0, prefer_url)
    socks = socks or _auto_socks()   # UI 连接点常漏传：内置组网在跑时自动补上
    errs: list[str] = []
    for url in candidates:
        verify = verify_ssl and not _is_ip_host(url)
        client = WebDavClient(url, username, password,
                              verify_ssl=verify, meta_timeout=meta_timeout)
        if socks and not _is_ip_host(url):
            # 内置组网模式：域名地址（ts.net）走本地 SOCKS5 进 tailnet；IP 直连不走
            client.session.proxies = {"http": socks, "https": socks}
        try:
            if client.ping():
                return client, url
        except WebDavError as e:
            errs.append(f"{url}: {e}")
    raise WebDavError("；".join(errs) if errs else "没有可用的 NAS 地址")


@dataclass
class RemoteEntry:
    path: str          # 相对 WebDAV 根，正斜杠、无首尾斜杠；目录同规则
    is_dir: bool
    size: int
    mtime: float       # 0 表示服务器没给
    etag: str


def _parse_last_modified(value: str) -> float:
    if not value:
        return 0.0
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        return 0.0


class WebDavClient:
    def __init__(self, base_url: str, username: str = "", password: str = "",
                 timeout: float = 60.0, verify_ssl: bool = True,
                 meta_timeout: float = 15.0):
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout            # 大文件传输
        self.meta_timeout = meta_timeout  # 列目录/建目录等元操作，短超时快速失败
        self.session = requests.Session()
        self.session.verify = verify_ssl
        # 列目录并发高，连接池要跟上，否则线程互相等池子
        adapter = requests.adapters.HTTPAdapter(pool_maxsize=24)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        # 代理完全由本类显式接管：macOS 系统代理会经 trust_env 合并进来
        # 覆盖组网 SOCKS 设置（表现为目标地址 SSL 被掐断），必须关掉
        self.session.trust_env = False
        if not verify_ssl:
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        if username or password:
            self.session.auth = (username, password)
        # WebDAV 根可能挂在子路径下（如 /pool0/data/家庭云盘/），
        # href 解析时要把这段前缀剥掉，才能得到相对 key
        self._base_path = urlparse(self.base_url).path or "/"
        # Depth:infinity 失败负缓存（rel_root -> 上次失败时间）
        self._infinity_failures: dict[str, float] = {}
        # 请求 URL 必须是纯 ASCII（含 Destination 头）：中文路径整体百分号编码。
        # 只编码 rel 不编码 base 的话，MOVE 的 Destination 头会 UnicodeEncodeError。
        parsed = urlparse(self.base_url)
        self._origin = f"{parsed.scheme}://{parsed.netloc}"
        self._base_quoted = quote(parsed.path or "/", safe="/")

    # ---------- 基础 ----------

    def _url(self, rel: str) -> str:
        rel = rel.strip("/")
        tail = quote(rel, safe="/") if rel else ""
        return f"{self._origin}{self._base_quoted}{tail}"

    def _href_to_rel(self, href: str) -> str | None:
        """把服务器返回的 href 变成相对 WebDAV 根的 key。"""
        href = unquote(href or "")
        if not href:
            return None
        if "://" in href:
            path = urlparse(href).path
        elif href.startswith("/"):
            path = href
        else:
            path = urlparse(urljoin(self.base_url, href)).path
        base = self._base_path if self._base_path.endswith("/") else self._base_path + "/"
        if path.startswith(base):
            return rel_key(path[len(base):])
        if rel_key(path) == rel_key(base):
            return ""
        return None

    def _request(self, method: str, rel: str, meta: bool = True,
                 meta_timeout: float | None = None, **kw) -> requests.Response:
        # meta 操作短超时快速失败，传输操作用长超时
        read_timeout = meta_timeout or (self.meta_timeout if meta else self.timeout)
        timeout = (min(10.0, read_timeout), read_timeout)
        try:
            resp = self.session.request(method, self._url(rel), timeout=timeout, **kw)
        except requests.RequestException as e:
            raise WebDavError(friendly_error(e)) from e
        return resp

    def ping(self) -> bool:
        resp = self._request("PROPFIND", "", data=_PROPFIND_BODY,
                             headers={"Depth": "0"})
        return resp.status_code in (207, 200)

    # ---------- 列目录 ----------

    def list_dir(self, rel: str, timeout: float | None = None) -> list[RemoteEntry]:
        """列出 rel 目录下的直接子项（不含 rel 自身）。timeout 供扫描时放宽。"""
        resp = self._request(
            "PROPFIND", rel, data=_PROPFIND_BODY, headers={"Depth": "1"},
            meta_timeout=timeout,
        )
        if resp.status_code == 404:
            return []
        if resp.status_code != 207:
            raise WebDavError(f"PROPFIND {rel} 失败: HTTP {resp.status_code}")

        entries: list[RemoteEntry] = []
        root = ET.fromstring(resp.content)
        for resp_el in root.findall("d:response", _NS):
            href_el = resp_el.find("d:href", _NS)
            if href_el is None or not href_el.text:
                continue
            item_rel = self._href_to_rel(href_el.text)
            if item_rel is None:
                continue
            parent_rel = rel_key(rel)
            if item_rel == parent_rel:
                continue  # 自身
            if parent_rel and not item_rel.startswith(parent_rel + "/"):
                continue
            child = item_rel[len(parent_rel) + 1:] if parent_rel else item_rel
            if not child or "/" in child:
                continue  # 只要直接子项

            prop = resp_el.find("d:propstat/d:prop", _NS)
            if prop is None:
                continue
            is_dir = prop.find("d:resourcetype/d:collection", _NS) is not None
            size_el = prop.find("d:getcontentlength", _NS)
            lm_el = prop.find("d:getlastmodified", _NS)
            etag_el = prop.find("d:getetag", _NS)
            entries.append(RemoteEntry(
                path=item_rel,
                is_dir=is_dir,
                size=int(size_el.text) if size_el is not None and size_el.text else 0,
                mtime=_parse_last_modified(lm_el.text) if lm_el is not None and lm_el.text else 0.0,
                etag=(etag_el.text or "").strip('"') if etag_el is not None else "",
            ))
        return entries

    def _walk_infinity(self, rel: str) -> dict[str, RemoteEntry] | None:
        """Depth:infinity 一次拿全。服务器拒绝（403 等）或疑似只回一层时返回 None。"""
        resp = self._request(
            "PROPFIND", rel, data=_PROPFIND_BODY, headers={"Depth": "infinity"})
        if resp.status_code != 207:
            return None
        base = rel_key(rel)
        out: dict[str, RemoteEntry] = {}
        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError:
            return None
        for resp_el in root.findall("d:response", _NS):
            href_el = resp_el.find("d:href", _NS)
            if href_el is None or not href_el.text:
                continue
            item_rel = self._href_to_rel(href_el.text)
            if item_rel is None:
                continue
            name = item_rel.rsplit("/", 1)[-1]
            if name.endswith(".part") or name.endswith(".nas-sync.tmp"):
                continue
            if item_rel == base:
                continue
            if base and not item_rel.startswith(base + "/"):
                continue
            key = item_rel[len(base) + 1:] if base else item_rel
            prop = resp_el.find("d:propstat/d:prop", _NS)
            if prop is None:
                continue
            is_dir = prop.find("d:resourcetype/d:collection", _NS) is not None
            size_el = prop.find("d:getcontentlength", _NS)
            lm_el = prop.find("d:getlastmodified", _NS)
            etag_el = prop.find("d:getetag", _NS)
            out[key] = RemoteEntry(
                path=item_rel,
                is_dir=is_dir,
                size=int(size_el.text) if size_el is not None and size_el.text else 0,
                mtime=_parse_last_modified(lm_el.text) if lm_el is not None and lm_el.text else 0.0,
                etag=(etag_el.text or "").strip('"') if etag_el is not None else "",
            )
        if not out:
            return out
        dirs = [p for p, e in out.items() if e.is_dir]
        if dirs and not any("/" in p for p in out):
            # 有子目录却一条嵌套都没有：抽查子目录防「伪递归」（把 infinity 折叠成一层）
            for d in dirs[:3]:
                if self.list_dir(str(PathOf(rel) / d) if base else d):
                    return None
        # 目录条目只用于上面的防呆判断；返回值只含文件，
        # 与普通逐层路径的契约保持一致（否则引擎会把目录当文件处理）
        return {p: e for p, e in out.items() if not e.is_dir}

    def changes(self, since: int | None) -> tuple[list[tuple[str, int]], int, bool]:
        """适配器的变更通道（GET /__changes，仿 RFC 6578）。

        since=None 只取当前序号做基准；返回 ([(相对WebDAV根的路径, 是否目录)],
        新序号, 是否有效)。适配器重启/积压溢出时 ok=False，调用方应全量兜底。
        """
        token = -1 if since is None else int(since)
        resp = self.session.get(
            f"{self._origin}/__changes?since={token}",
            verify=self.session.verify, timeout=15)
        if resp.status_code != 200:
            raise WebDavError(f"变更通道不可用: HTTP {resp.status_code}")
        data = resp.json()
        paths = [(it["p"], int(it.get("d", 0))) for it in data.get("paths", [])]
        return paths, int(data.get("seq", 0)), bool(data.get("ok", False))

    # ---------- 块级 delta（适配器 /__blocks 与 /__patch） ----------

    def _delta_url(self, endpoint: str, rel: str) -> str:
        tail = quote(self._base_quoted + "/" + rel_key(rel), safe="/")
        return f"{self._origin}/{endpoint}/{tail}"

    def delta_blocks(self, rel: str) -> dict | None:
        """取远端文件的分块哈希清单；不适配/失败返回 None（调用方回退整传）。"""
        try:
            resp = self.session.get(self._delta_url("__blocks", rel),
                                    verify=self.session.verify, timeout=60)
            if resp.status_code != 200:
                return None
            data = resp.json()
            return data if data.get("ok") and data.get("hashes") is not None else None
        except Exception:
            return None

    def _chunked_upload(self, rel: str, local_path, progress=None) -> bool:
        """新文件分片上传（/__upl）：每块 4MiB 一请求，抗超时、支持断点续传。

        与块级 delta 互补：delta 只用于「改已有文件」（要远端清单做差），
        全新文件没有清单，走这里的暂存+落盘路径（单片请求永不超时，中断后
        下轮从暂存边界续传）。协议不可用抛 UplUnavailable（调用方回退整传）；
        传输中断抛 WebDavError（保留暂存，下轮续传）。
        """
        from . import delta as D

        path = Path(local_path)
        st = path.stat()
        new_size, mtime = st.st_size, int(st.st_mtime)
        url = self._delta_url("__upl", rel)
        try:
            r = self.session.get(url, params={"size": new_size, "mtime": mtime},
                                 verify=self.session.verify, timeout=15)
        except requests.RequestException as e:
            raise UplUnavailable(friendly_error(e)) from e
        if r.status_code != 200:
            raise UplUnavailable(f"upl status HTTP {r.status_code}")
        info = r.json()
        if not info.get("ok"):
            raise UplUnavailable(info.get("err") or "upl status 失败")
        bs = int(info.get("bs") or D.BLOCK)
        staged = int(info.get("staged") or 0)
        if staged > new_size:
            staged = 0
        try:
            with open(path, "rb") as f:
                f.seek(staged)
                idx = staged // bs
                while staged < new_size:
                    chunk = f.read(min(bs, new_size - staged))
                    r = self.session.put(
                        url, params={"i": idx}, data=chunk,
                        headers={"Content-Length": str(len(chunk))},
                        verify=self.session.verify, timeout=(15, 120))
                    if r.status_code != 200:
                        raise WebDavError(f"分片上传第 {idx} 块失败: HTTP {r.status_code}")
                    staged += len(chunk)
                    idx += 1
                    if progress:
                        progress(staged, new_size)
            r = self.session.post(
                url, params={"finish": "1"},
                headers={"X-New-Size": str(new_size)},
                verify=self.session.verify,
                timeout=(15, max(120, new_size // (1024 * 1024)) + 60))
            if r.status_code != 200:
                raise WebDavError(
                    f"分片上传落盘失败: HTTP {r.status_code} {r.text[:120]}")
        except requests.RequestException as e:
            raise WebDavError(friendly_error(e)) from e
        return True

    def _delta_upload(self, rel: str, local_path, manifest: dict,
                      progress=None) -> bool:
        """块级上传：只传变化块，适配器拼装。返回 True 表示已处理（含免传输）。"""
        from . import delta as D

        new_size, new_hashes = D.hash_blocks(Path(local_path))
        old_hashes = list(manifest.get("hashes") or [])
        bs = int(manifest.get("bs") or D.BLOCK)
        reuse, send = D.plan(new_hashes, old_hashes)
        if not send:
            if progress:
                progress(new_size or 1, new_size or 1)
            return True                      # 内容一致，零传输
        if len(reuse) == 0 or len(send) > len(new_hashes) * 0.8:
            return False                     # 大半都变了，整传更划算
        body_len = sum(min(bs, new_size - i * bs) for i in send)
        reader = _BlockReader(local_path, send, bs, new_size,
                              progress and (lambda d, _t: progress(d, body_len)))
        try:
            resp = self.session.post(
                self._delta_url("__patch", rel), data=reader,
                headers={
                    "X-Block-Size": str(bs),
                    "X-New-Size": str(new_size),
                    "X-Reuse": D.reuse_header(reuse),
                    "Content-Length": str(body_len),
                },
                verify=self.session.verify,
                timeout=(15, max(120, body_len // (1024 * 102)) + 60))
        finally:
            reader.close()
        return resp.status_code == 200

    def _delta_download(self, rel: str, dest_local_path, manifest: dict,
                        progress=None) -> bool:
        """块级下载：复用本地旧块，Range 只拉变化块。"""
        from . import delta as D

        new_size = int(manifest.get("size") or 0)
        new_hashes = list(manifest.get("hashes") or [])
        bs = int(manifest.get("bs") or D.BLOCK)
        if not new_hashes:
            return False
        old_hashes: list[str] = []
        if dest_local_path.exists():
            _sz, old_hashes = D.hash_blocks(dest_local_path)
        reuse, send = D.plan(new_hashes, old_hashes)
        if not send:
            return True                      # 一致，免传输
        if len(reuse) == 0 or len(send) > len(new_hashes) * 0.8:
            return False
        tmp = dest_local_path.with_suffix(dest_local_path.suffix + ".part")
        dest_local_path.parent.mkdir(parents=True, exist_ok=True)
        done = 0
        with tmp.open("wb") as out:
            for i in range(len(new_hashes)):
                need = min(bs, new_size - i * bs)
                if i in reuse:
                    with open(dest_local_path, "rb") as old:
                        old.seek(i * bs)
                        out.write(old.read(need))
                else:
                    resp = self.session.get(
                        self._url(rel),
                        headers={"Range": f"bytes={i * bs}-{i * bs + need - 1}"},
                        verify=self.session.verify, timeout=(15, 120))
                    if resp.status_code not in (200, 206):
                        tmp.unlink(missing_ok=True)
                        return False
                    out.write(resp.content)
                done += need
                if progress:
                    progress(done, new_size)
        tmp.replace(dest_local_path)
        return True


    def walk(self, rel: str, progress_cb=None) -> tuple[dict[str, RemoteEntry], bool]:
        """递归列出全部文件。

        优先 Depth:infinity 单请求（部署 deploy/minas_dav_expand.py 或其它支持
        infinity 的服务端后自动走快路径）；被拒绝则按目录层级 16 路并发 PROPFIND。
        infinity 超时/失败会记 30 分钟负缓存——大目录合并太慢时不反复干等。

        返回 (entries, 扫描是否完整)。任何子目录列取失败都标记不完整——
        调用方应据此禁止删除传播。
        progress_cb(已发现文件数) 每列完一个目录回调一次，供界面显示扫描进度。
        """
        from concurrent.futures import ThreadPoolExecutor

        base = rel.strip("/")
        now = time.time()
        last_fail = self._infinity_failures.get(base, 0.0)
        fast = None
        if now - last_fail > 1800:
            try:
                fast = self._walk_infinity(rel)
            except WebDavError:
                # 超时/失败 → 回退并行路径，负缓存防止每轮干等
                self._infinity_failures[base] = now
                fast = None
        if fast is not None:
            if progress_cb:
                try:
                    progress_cb(len(fast))
                except Exception:
                    pass
            return fast, True

        out: dict[str, RemoteEntry] = {}
        complete = True
        base = rel.strip("/")
        frontier = [base]
        retried: set[str] = set()   # 每目录抖动重试一次，减少假「扫描不完整」
        with ThreadPoolExecutor(max_workers=16) as pool:
            while frontier:
                futs = {pool.submit(self.list_dir, d, 25.0): d for d in frontier}
                frontier = []
                for fut in futs:
                    d = futs[fut]
                    try:
                        children = fut.result()
                    except WebDavError:
                        if d not in retried:
                            retried.add(d)
                            frontier.append(d)   # 抖动重试一次
                        else:
                            complete = False
                        continue
                    for e in children:
                        name = e.path.rsplit("/", 1)[-1]
                        if name.endswith(".part") or name.endswith(".nas-sync.tmp"):
                            continue  # 同步器自己的临时文件不参与同步
                        if e.is_dir:
                            frontier.append(e.path)
                        else:
                            key = e.path[len(base) + 1:] if base else e.path
                            out[key] = e
                    # 每列完一个目录就上报，进度数字持续在动（不是每层才动一次）
                    if progress_cb:
                        try:
                            progress_cb(len(out))
                        except Exception:
                            pass
        return out, complete

    # ---------- 文件读写 ----------

    def stat(self, rel: str) -> RemoteEntry | None:
        """查询单个资源元信息（PROPFIND Depth:0），用于上传后核对真实 mtime/etag。"""
        resp = self._request("PROPFIND", rel, data=_PROPFIND_BODY, headers={"Depth": "0"})
        if resp.status_code == 404:
            return None
        if resp.status_code != 207:
            raise WebDavError(f"查询失败 {rel}: HTTP {resp.status_code}")
        root = ET.fromstring(resp.content)
        for resp_el in root.findall("d:response", _NS):
            href_el = resp_el.find("d:href", _NS)
            if href_el is None or not href_el.text:
                continue
            item_rel = self._href_to_rel(href_el.text)
            if item_rel != rel_key(rel):
                continue
            prop = resp_el.find("d:propstat/d:prop", _NS)
            if prop is None:
                continue
            size_el = prop.find("d:getcontentlength", _NS)
            lm_el = prop.find("d:getlastmodified", _NS)
            etag_el = prop.find("d:getetag", _NS)
            return RemoteEntry(
                path=item_rel,
                is_dir=prop.find("d:resourcetype/d:collection", _NS) is not None,
                size=int(size_el.text) if size_el is not None and size_el.text else 0,
                mtime=_parse_last_modified(lm_el.text) if lm_el is not None and lm_el.text else 0.0,
                etag=(etag_el.text or "").strip('"') if etag_el is not None else "",
            )
        return None

    def download(self, rel: str, dest_local_path, progress=None) -> None:
        """下载文件；progress(done_bytes, total_bytes) 为字节级进度回调。

        本地已有旧版且文件较大时优先走块级 delta（适配器需在线）；
        任何失败回退整文件下载。
        """
        from . import delta as D

        if dest_local_path.exists() and dest_local_path.stat().st_size >= D.DELTA_MIN:
            man = self.delta_blocks(rel)
            if man and int(man.get("size") or 0) >= D.DELTA_MIN:
                try:
                    if self._delta_download(rel, dest_local_path, man, progress):
                        return
                except Exception:
                    pass  # 回退整传
        resp = self._request("GET", rel, stream=True, meta=False)
        if resp.status_code == 404:
            raise WebDavError(f"远端不存在: {rel}")
        if resp.status_code != 200:
            raise WebDavError(f"下载失败 {rel}: HTTP {resp.status_code}")
        dest_local_path.parent.mkdir(parents=True, exist_ok=True)
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        tmp = dest_local_path.with_suffix(dest_local_path.suffix + ".part")
        with tmp.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        tmp.replace(dest_local_path)

    def upload(self, rel: str, local_path, progress=None) -> str:
        """上传文件，返回 etag；progress(done_bytes, total_bytes) 为字节级进度回调。

        一律走「临时名 + MOVE」原子替换：小米智能存储的 WebDAV 覆盖已有文件时
        不截断（新内容+旧尾巴、仍返回 204、size 还是旧值），直接 PUT 覆盖会损坏文件。
        远端已有旧版且文件较大时优先走块级 delta（只传变化块），失败回退整传。
        """
        from . import delta as D

        self.ensure_dir(str(PathOf(rel).parent))
        total = local_path.stat().st_size if hasattr(local_path, "stat") else 0

        if total >= D.DELTA_MIN:
            man = self.delta_blocks(rel)
            if man is not None:
                try:
                    if self._delta_upload(rel, local_path, man, progress):
                        return ""      # 块级路径已在适配器侧安全落盘
                except Exception:
                    pass              # 回退整传
            else:
                # 新文件（远端无清单）→ 分片上传；协议不可用回退整传，
                # 传输中断则保留暂存、下轮续传（不浪费已传部分）
                try:
                    if self._chunked_upload(rel, local_path, progress):
                        return ""
                except UplUnavailable:
                    pass
                except WebDavError:
                    raise

        tmp_rel = rel + ".nas-sync.tmp"
        data = open(local_path, "rb")
        if progress:
            data = _ProgressReader(data, total, progress)
        try:
            # 整传读超时按文件大小放宽（meta_timeout 即显式 read 超时），防大文件被掐断
            resp = self._request("PUT", tmp_rel, data=data, meta=False,
                                 meta_timeout=max(60, total // (1024 * 1024)))
        finally:
            data.close()
        if resp.status_code not in (200, 201, 204):
            try:
                self.delete(tmp_rel)
            except Exception:
                pass
            raise WebDavError(f"上传失败 {rel}: HTTP {resp.status_code}")
        try:
            self.move(tmp_rel, rel)
        except WebDavError:
            # 挪正失败就地清掉临时文件，不让 NAS 上留垃圾
            try:
                self.delete(tmp_rel)
            except Exception:
                pass
            raise
        # 回读校验：返回 204 不代表写对了（见上），长度对不上就报错让下轮重试
        ent = self.stat(rel)
        if ent is not None and total and ent.size != total:
            raise WebDavError(
                f"上传校验失败 {rel}: 服务器 {ent.size} 字节 ≠ 本地 {total} 字节")
        return (ent.etag if ent is not None else "").strip('"')

    def delete(self, rel: str) -> None:
        resp = self._request("DELETE", rel)
        if resp.status_code not in (200, 204, 404):
            raise WebDavError(f"删除失败 {rel}: HTTP {resp.status_code}")

    def ensure_dir(self, rel: str) -> None:
        """逐级 MKCOL（已存在返回 405 也无所谓）。"""
        rel = rel.strip("/")
        if not rel or rel == ".":
            return
        parts = [p for p in rel.split("/") if p and p != "."]
        cur = ""
        for part in parts:
            cur = f"{cur}/{part}" if cur else part
            resp = self._request("MKCOL", cur)
            if resp.status_code not in (200, 201, 204, 405, 301):
                raise WebDavError(f"建目录失败 {cur}: HTTP {resp.status_code}")

    def move(self, src_rel: str, dst_rel: str) -> None:
        self.ensure_dir(str(PathOf(dst_rel).parent))
        resp = self._request(
            "MOVE", src_rel,
            headers={"Destination": self._url(dst_rel), "Overwrite": "T"},
        )
        if resp.status_code not in (201, 204):
            raise WebDavError(f"移动失败 {src_rel} -> {dst_rel}: HTTP {resp.status_code}")


class _ProgressReader:
    """包一层文件对象，读到哪儿就把字节进度报到哪儿。

    必须实现 __len__：requests 靠它推算 Content-Length。
    没有长度的话请求会变成畸形（服务端等不到请求体结束 → 挂死）。
    """

    def __init__(self, fp, total: int, callback):
        self._fp = fp
        self._total = total
        self._cb = callback
        self._done = 0

    def __len__(self) -> int:
        return self._total

    def read(self, n: int = -1) -> bytes:
        chunk = self._fp.read(n)
        self._done += len(chunk)
        if chunk:
            self._cb(self._done, self._total)
        return chunk

    def close(self) -> None:
        self._fp.close()


def PathOf(rel: str):
    from pathlib import PurePosixPath

    return PurePosixPath(rel.strip("/") or ".")


class _BlockReader:
    """按块序读取本地文件的读取器（自带 __len__ 供 requests 推算 Content-Length）。"""

    def __init__(self, path, indices: list[int], bs: int, total_size: int, cb=None):
        self._f = open(path, "rb")
        self._indices = list(indices)
        self._bs = bs
        self._total = total_size
        self._cb = cb
        self._sent = 0
        self._buf = b""
        self._pos = 0

    def __len__(self) -> int:
        return sum(min(self._bs, self._total - i * self._bs) for i in self._indices)

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            n = len(self) - self._sent
        out = bytearray()
        while len(out) < n:
            if not self._buf:
                if self._pos >= len(self._indices):
                    break
                idx = self._indices[self._pos]
                self._pos += 1
                self._f.seek(idx * self._bs)
                self._buf = self._f.read(min(self._bs, self._total - idx * self._bs))
                if not self._buf:
                    break
            take = min(len(self._buf), n - len(out))
            out += self._buf[:take]
            self._buf = self._buf[take:]
        self._sent += len(out)
        if self._cb and out:
            self._cb(self._sent, 0)
        return bytes(out)

    def close(self) -> None:
        self._f.close()
