"""T1 验收：适配器功能/性能/变更通道 全项检查（本地或部署后均可跑）。

用法：python tests/probe_adapter.py [适配器地址]
  不带参数 → 本地起临时实例（5022）自测；
  带参数（如 http://192.168.31.64:5010）→ 对已部署实例执行同一套验收。
"""
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "deploy" / "minas_dav_expand.py"

UPSTREAM = "https://192.168.31.64:5000"
AUTH = ("u625306858", "1~3Wx11g0425@o9D#XFRSV6BZfuSm@RnOT69U6o$9q(_P4AE!2iFXn4JDyoZm29+")
PREFIX = "/pool0/data/家庭云盘"

results = []


def check(name, ok, extra=""):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {extra}")


def req(base, method, path, headers=None, timeout=25, data=None):
    from urllib.parse import quote

    url = base + quote(path, safe="/?=&")
    r = urllib.request.Request(url, method=method, data=data, headers=headers or {})
    import base64
    token = base64.b64encode(f"{AUTH[0]}:{AUTH[1]}".encode()).decode()
    r.add_header("Authorization", "Basic " + token)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main() -> int:
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else None
    proc = None
    if base is None:
        watch = tempfile.mkdtemp()
        proc = subprocess.Popen(
            [sys.executable, str(ADAPTER), "--listen", "127.0.0.1:5022",
             "--upstream", UPSTREAM, "--watch", watch],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = "http://127.0.0.1:5022"
        time.sleep(1.2)
    print(f"验收目标: {base}")

    t0 = time.time()
    s, _ = req(base, "GET", f"{PREFIX}/")
    check("GET 根目录", s == 200, f"{time.time()-t0:.2f}s")

    t0 = time.time()
    s, body = req(base, "PROPFIND", f"{PREFIX}/小窝数据",
                  headers={"Depth": "1"}, data=b"<?xml version='1.0'?><d:propfind xmlns:d='DAV:'/>")
    check("PROPFIND Depth:1（带body）", s == 207 and b"multistatus" in body,
          f"{time.time()-t0:.2f}s")

    t0 = time.time()
    s, body = req(base, "PROPFIND", f"{PREFIX}/小窝数据",
                  headers={"Depth": "infinity"}, timeout=60,
                  data=b"<?xml version='1.0'?><d:propfind xmlns:d='DAV:'/>")
    n = body.count(b"<D:response") + body.count(b"<d:response") + body.count(b":response")
    check("Depth:infinity 小目录", s == 207 and n >= 5, f"{n} 条目 {time.time()-t0:.2f}s")

    t0 = time.time()
    s, body = req(base, "PROPFIND", f"{PREFIX}/B-高中物理题",
                  headers={"Depth": "infinity"}, timeout=120,
                  data=b"<?xml version='1.0'?><d:propfind xmlns:d='DAV:'/>")
    n = body.count(b":response")
    check("Depth:infinity 大目录(12705)", s == 207 and n > 5000,
          f"{n} 条目 {time.time()-t0:.1f}s（目标几十秒内）")

    t0 = time.time()
    s, body = req(base, "GET", "/__changes?since=0", timeout=10)
    ok_json = False
    try:
        d = json.loads(body)
        ok_json = isinstance(d.get("seq"), int) and "paths" in d and "ok" in d
    except Exception:
        pass
    check("变更通道 /__changes", s == 200 and ok_json,
          f"seq={d.get('seq') if ok_json else '?'} {time.time()-t0:.2f}s")

    if proc:
        proc.terminate()
    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} 通过")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
