"""Tailscale 状态解析单测（mock CLI 输出）。"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nassync import tailscale as ts

SAMPLE = {
    "BackendState": "Running",
    "Self": {
        "HostName": "MYPC", "OS": "windows",
        "TailscaleIPs": ["100.64.0.2"], "Online": True,
    },
    "Peer": {
        "n1": {"HostName": "nas", "OS": "linux",
               "TailscaleIPs": ["100.64.0.3"], "Online": True},
        "n2": {"HostName": "phone", "OS": "ios",
               "TailscaleIPs": ["100.64.0.5"], "Online": False},
    },
}


class FakeProc:
    returncode = 0
    stdout = json.dumps(SAMPLE)
    stderr = ""


def test_parse_status(monkeypatch):
    monkeypatch.setattr(ts, "find_cli", lambda: "tailscale")
    monkeypatch.setattr(ts, "_run", lambda *a, **k: FakeProc())
    st = ts.fetch_status()
    assert st.installed and st.connected
    assert st.self_device.hostname == "MYPC" and st.self_device.ip == "100.64.0.2"
    assert st.online_count() == 2          # 自己 + nas
    assert [p.hostname for p in st.peers] == ["nas", "phone"]  # 在线排前


def test_not_installed(monkeypatch):
    monkeypatch.setattr(ts, "find_cli", lambda: None)
    st = ts.fetch_status()
    assert not st.installed and st.state == "NotInstalled"


def test_needs_login(monkeypatch):
    data = dict(SAMPLE, BackendState="NeedsLogin")
    monkeypatch.setattr(ts, "find_cli", lambda: "tailscale")

    class P:
        returncode = 0
        stdout = json.dumps(data)
        stderr = ""
    monkeypatch.setattr(ts, "_run", lambda *a, **k: P())
    st = ts.fetch_status()
    assert st.installed and not st.connected and st.state == "NeedsLogin"
