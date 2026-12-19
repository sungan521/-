"""实验 G：经 SOCKS 打 NAS 各端口（5000/5010/22/80/443），拿 curl 真实报错，定位转发缺口。"""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "nassync" / "assets" / "tailscale"
CLI = ASSETS / "tailscale.exe"
DAEMON = ASSETS / "tailscaled.exe"
PIPE = "\\\\.\\pipe\\Tailscale-NasSync"
APPDATA = Path(os.environ["APPDATA"]) / "nas-sync"
NO_WINDOW = 0x08000000

authkey = json.loads((APPDATA / "config.json").read_text(encoding="utf-8")).get("ts_authkey") or ""


def cli(*args, timeout=60):
    r = subprocess.run([str(CLI), f"--socket={PIPE}", *args],
                       capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    return r.returncode, (r.stdout + r.stderr).strip()


def curl_socks(url):
    r = subprocess.run(["curl.exe", "--socks5-hostname", "127.0.0.1:18085",
                        "-k", "-m", "12", "-o", "NUL", "-sS", "-w",
                        "code=%{http_code} t=%{time_total}s", url],
                       capture_output=True, text=True, timeout=25,
                       creationflags=NO_WINDOW)
    err = (r.stderr or "").strip().replace("\n", " ")[:90]
    return f"{(r.stdout or '').strip()} | err: {err}"


def main():
    subprocess.run(["taskkill", "/F", "/IM", "tailscaled.exe", "/T"],
                   capture_output=True, creationflags=NO_WINDOW)
    subprocess.run(["taskkill", "/F", "/IM", "tailscale.exe", "/T"],
                   capture_output=True, creationflags=NO_WINDOW)
    time.sleep(2)

    dlog = (APPDATA / "ts-ports.log").open("ab")
    d = subprocess.Popen(
        [str(DAEMON), "--tun=userspace-networking",
         "--socks5-server=127.0.0.1:18085",
         f"--statedir={APPDATA / 'ts-state'}", f"--socket={PIPE}",
         "--port=0", "--windows-mode=dev"],
        stdout=dlog, stderr=dlog, creationflags=NO_WINDOW | 0x00000200)
    time.sleep(3)
    hold = subprocess.Popen([str(CLI), f"--socket={PIPE}", "debug", "daemon-logs"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=NO_WINDOW)
    time.sleep(2)
    cli("up", "--accept-dns=false", "--hostname=zelda",
        f"--authkey={authkey}", timeout=120)
    time.sleep(6)

    print("== NAS 端口矩阵（经 SOCKS）==")
    for url in ["http://100.77.68.41:5000/",
                "https://100.77.68.41:5000/",
                "http://100.77.68.41:5010/",
                "https://100.77.68.41:5010/",
                "http://100.77.68.41:80/",
                "https://100.77.68.41:443/",
                "http://100.77.68.41:22/"]:
        print(f"  {url} -> {curl_socks(url)}")
        time.sleep(1)

    print("== MagicDNS 名（经 SOCKS）==")
    for url in ["https://nas.tail47e5b0.ts.net:5010/",
                "https://nas.tail47e5b0.ts.net:5000/"]:
        print(f"  {url} -> {curl_socks(url)}")
        time.sleep(1)

    hold.terminate()
    d.terminate()
    print("done")


if __name__ == "__main__":
    main()
