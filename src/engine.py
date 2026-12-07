import ctypes
import http.client
import json
import logging
import os
import random
import re
import socket
import statistics
import struct
import subprocess
import threading
import time
import winreg
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

NO_WINDOW = 0x08000000
TARGET = ("217.218.127.127", 53)
QUESTION = b"\x06google\x03com\x00\x00\x01\x00\x01"
INTERVAL = 0.25
SAMPLES = 120
MIN_SAMPLES = 8
SKIP = re.compile(r"Wintun|TAP|WireSock|Virtual|Hyper-V|Loopback|Kernel Debug|Bluetooth|WAN Miniport|MultiPath|Teredo", re.I)
PROXY_PORT = 1080
STATE_DIR = Path(os.environ.get("LOCALAPPDATA", ""), "LinkSwitch")
LOG_PATH = STATE_DIR / "linkswitch.log"
CONFIG_PATH = STATE_DIR / "config.json"
log = logging.getLogger("linkswitch")

PS_ADAPTERS = r"""
$ips = @{}; Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '169.254.*' } | ForEach-Object { $ips[[int]$_.InterfaceIndex] = $_.IPAddress }
$ifm = @{}; Get-NetIPInterface -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object { $ifm[[int]$_.InterfaceIndex] = $_.InterfaceMetric }
$routes = @{}; Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Sort-Object RouteMetric -Descending | ForEach-Object { $routes[[int]$_.ifIndex] = $_ }
ConvertTo-Json -Compress -InputObject @(Get-NetAdapter | ForEach-Object {
  $i = [int]$_.ifIndex; $r = $routes[$i]; $m = $ifm[$i]
  [pscustomobject]@{
    alias = $_.Name; desc = $_.InterfaceDescription; status = [string]$_.Status
    ip = $ips[$i]
    gw = if ($r) { $r.NextHop } else { $null }
    metric = if ($r -and $null -ne $m) { $m + $r.RouteMetric } else { $null }
  }
})
"""

PS_USE = r"""
$target = '{target}'
foreach ($n in @({names})) {{
  $a = Get-NetAdapter -Name $n -ErrorAction SilentlyContinue
  if (-not $a) {{ continue }}
  $m = if ($n -eq $target) {{ 1 }} else {{ 100 }}
  Set-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\$($a.InterfaceGuid)" -Name InterfaceMetric -Value $m -Type DWord
  Set-NetIPInterface -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -AutomaticMetric Disabled -InterfaceMetric $m -ErrorAction SilentlyContinue
  Get-NetRoute -InterfaceIndex $a.ifIndex -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Set-NetRoute -RouteMetric $(if ($n -eq $target) {{ 0 }} else {{ 100 }}) -ErrorAction SilentlyContinue
}}
if ((Get-NetAdapter -Name $target).Status -eq 'Disabled') {{ Enable-NetAdapter -Name $target -Confirm:$false }}
'ok'
"""


def setup_log():
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def run(cmd, timeout=30):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        return ""


def powershell(script, timeout=30):
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout)


def ps_quote(text):
    return "'" + text.replace("'", "''") + "'"


def list_adapters():
    out = powershell(PS_ADAPTERS).strip()
    data = json.loads(out) if out else []
    data = data if isinstance(data, list) else [data]
    return [a for a in data if not SKIP.search(a.get("desc") or "")]


def kind_of(adapter):
    text = f"{adapter['alias']} {adapter.get('desc') or ''}"
    if re.search(r"Wi-?Fi|Wireless|802\.11|WLAN", text, re.I):
        return "wifi"
    return "usb" if re.search(r"NDIS|USB", text, re.I) else "cable"


def wifi_status():
    out = run(["netsh", "wlan", "show", "interfaces"])
    status, current = {}, None
    for line in out.splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if key == "Name":
            current = status.setdefault(value, {"ssid": None, "signal": None})
        elif current is not None and key == "SSID":
            current["ssid"] = value
        elif current is not None and key == "Signal":
            current["signal"] = int(value.rstrip("%") or 0)
        elif current is not None and key == "State" and value != "connected":
            current["ssid"] = None
    return status


def wifi_scan():
    wlan = ctypes.windll.wlanapi
    handle, ver = ctypes.c_void_p(), ctypes.c_ulong()
    if wlan.WlanOpenHandle(2, None, ctypes.byref(ver), ctypes.byref(handle)):
        return
    try:
        info = ctypes.c_void_p()
        if wlan.WlanEnumInterfaces(handle, None, ctypes.byref(info)) == 0:
            count = ctypes.cast(info, ctypes.POINTER(ctypes.c_ulong))[0]
            base = info.value + 8
            for i in range(count):
                guid = (ctypes.c_byte * 16).from_address(base + i * 532)
                wlan.WlanScan(handle, ctypes.byref(guid), None, None, None)
            wlan.WlanFreeMemory(info)
    finally:
        wlan.WlanCloseHandle(handle, None)


def wifi_networks():
    profiles = set()
    for line in run(["netsh", "wlan", "show", "profiles"]).splitlines():
        m = re.match(r"^\s+All User Profile\s+: (.+)$", line)
        if m:
            profiles.add(m.group(1).strip())
    seen, ssid = {}, None
    for line in run(["netsh", "wlan", "show", "networks", "mode=bssid"]).splitlines():
        m = re.match(r"^SSID \d+ : (.*)$", line)
        if m:
            ssid = m.group(1).strip()
            continue
        m = re.match(r"^\s+Signal\s+: (\d+)%", line)
        if m and ssid:
            seen[ssid] = max(seen.get(ssid, 0), int(m.group(1)))
    return sorted(({"ssid": s, "signal": v} for s, v in seen.items() if s in profiles), key=lambda n: -n["signal"])


DOWNLOAD_APPS = {
    "abdm": re.compile(r"^AB Download Manager", re.I),
    "idm": re.compile(r"^Internet Download Manager", re.I),
    "fdm": re.compile(r"^Free Download Manager", re.I),
}


def installed_download_apps():
    names = set()
    for hive, flags in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)):
        try:
            root = winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall", 0, winreg.KEY_READ | flags)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                        names.add(winreg.QueryValueEx(key, "DisplayName")[0])
                except OSError:
                    pass
    return [app for app, pattern in DOWNLOAD_APPS.items() if any(pattern.search(n) for n in names)]


def lookup_isp(ip):
    try:
        conn = http.client.HTTPConnection("ip-api.com", 80, timeout=6, source_address=(ip, 0))
        conn.request("GET", "/json/?fields=as,isp")
        data = json.loads(conn.getresponse().read())
        conn.close()
    except (OSError, ValueError):
        return None
    name = re.sub(r"^AS\d+\s+", "", data.get("as") or "") or data.get("isp") or ""
    return re.sub(r"\s+(PJSC|PLC|LLC|Ltd\.?|Co\.?)$", "", name, flags=re.I) or None


def grade(median, jitter, loss):
    if loss >= 4 or median > 200 or jitter > 80:
        return "poor"
    if loss >= 1.5 or median > 120 or jitter > 40:
        return "fair"
    if loss >= 0.5 or median > 70 or jitter > 20:
        return "good"
    return "excellent"


def summarize(samples):
    values = list(samples)
    ok = [v for v in values if v is not None]
    history = [None if v is None else round(v, 1) for v in values]
    if len(values) < MIN_SAMPLES:
        return {"ready": False, "history": history}
    loss = 100.0 * (len(values) - len(ok)) / len(values)
    if not ok:
        return {"ready": True, "history": history, "loss": 100.0, "ping": None, "jitter": None, "p95": None, "score": None, "grade": "poor"}
    ordered = sorted(ok)
    median = statistics.median(ok)
    jitter = statistics.mean(abs(a - b) for a, b in zip(ok, ok[1:])) if len(ok) > 1 else 0.0
    return {
        "ready": True, "history": history, "loss": round(loss, 1), "ping": round(median), "jitter": round(jitter, 1),
        "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]),
        "score": median + 2 * jitter + 25 * loss, "grade": grade(median, jitter, loss),
    }


class Probe(threading.Thread):
    def __init__(self, ip, gw):
        super().__init__(daemon=True)
        self.ip, self.gw = ip, gw
        self.samples = deque(maxlen=SAMPLES)
        self.halt = threading.Event()

    def run(self):
        sock, qid = None, 0
        while not self.halt.is_set():
            start = time.perf_counter()
            if sock is None:
                try:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    sock.bind((self.ip, 0))
                except OSError:
                    sock = None
                    self.halt.wait(1)
                    continue
            qid = (qid + 1) & 0xFFFF
            rtt = None
            try:
                sock.sendto(struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + QUESTION, TARGET)
                while (left := start + 1.0 - time.perf_counter()) > 0:
                    sock.settimeout(left)
                    if sock.recv(512)[:2] == qid.to_bytes(2, "big"):
                        rtt = (time.perf_counter() - start) * 1000
                        break
            except OSError:
                pass
            self.samples.append(rtt)
            self.halt.wait(max(0.0, INTERVAL - (time.perf_counter() - start)))
        if sock:
            sock.close()


def recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise OSError("closed")
        data += chunk
    return data


def socks_reply(code):
    return bytes([5, code, 0, 1, 0, 0, 0, 0, 0, 0])


HTTP_REASONS = {400: "Bad Request", 502: "Bad Gateway", 503: "Service Unavailable"}


def http_reply(code):
    return f"HTTP/1.1 {code} {HTTP_REASONS[code]}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()


class LinkDown(Exception):
    pass


class DownloadProxy:
    def __init__(self, monitor):
        self.monitor = monitor
        cfg = load_config()
        self.alias, self.used = cfg.get("downloads"), bool(cfg.get("proxy_used"))
        self.lock = threading.Lock()
        self.error, self.active, self.total, self.rate = None, 0, 0, 0.0
        self.mark = (time.monotonic(), 0)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            server.bind(("127.0.0.1", PROXY_PORT))
            server.listen(128)
        except OSError:
            self.error = f"Port {PROXY_PORT} is already used by another program."
            log.warning(self.error)
            return
        while True:
            client, _ = server.accept()
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client):
        try:
            client.settimeout(15)
            first = client.recv(1, socket.MSG_PEEK)
            if first == b"\x05":
                self._socks(client)
            elif first:
                self._http(client)
        except (OSError, ValueError, UnicodeError):
            pass
        finally:
            client.close()

    def _connect(self, host, port):
        source = None
        if self.alias:
            source = self.monitor.ip_of(self.alias)
            if not source:
                raise LinkDown()
        # Spread connections over every server address: a fixed first pick keeps hitting the same broken mirror.
        addrs = [a[4] for a in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)]
        random.shuffle(addrs)
        error = None
        for addr in addrs[:4]:
            try:
                return socket.create_connection(addr, timeout=10, source_address=(source, 0) if source else None)
            except OSError as e:
                error = e
        raise error or OSError("no address")

    def _socks(self, client):
        _, methods = recv_exact(client, 2)
        recv_exact(client, methods)
        client.sendall(b"\x05\x00")
        _, cmd, _, atyp = recv_exact(client, 4)
        if atyp == 1:
            host = socket.inet_ntoa(recv_exact(client, 4))
        elif atyp == 3:
            host = recv_exact(client, recv_exact(client, 1)[0]).decode("idna")
        elif atyp == 4:
            recv_exact(client, 16)
            host = None
        else:
            return
        port = int.from_bytes(recv_exact(client, 2), "big")
        if cmd != 1 or host is None:
            client.sendall(socks_reply(7 if cmd != 1 else 8))
            return
        try:
            upstream = self._connect(host, port)
        except LinkDown:
            client.sendall(socks_reply(3))
            return
        except OSError:
            client.sendall(socks_reply(5))
            return
        bound_ip, bound_port = upstream.getsockname()[:2]
        client.sendall(b"\x05\x00\x00\x01" + socket.inet_aton(bound_ip) + bound_port.to_bytes(2, "big"))
        self._relay(client, upstream, b"")

    def _http(self, client):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = client.recv(65536)
            if not chunk or len(data) > 65536:
                return
            data += chunk
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        method, target, version = lines[0].split(" ", 2)
        tunnel = method.upper() == "CONNECT"
        if tunnel:
            host, _, port = target.rpartition(":")
            host, port, prefix = host.strip("[]"), int(port), rest
        else:
            url = urlsplit(target)
            if url.scheme != "http" or not url.hostname:
                client.sendall(http_reply(400))
                return
            host, port = url.hostname, url.port or 80
            path = (url.path or "/") + (f"?{url.query}" if url.query else "")
            headers = [h for h in lines[1:] if not h.lower().startswith(("proxy-connection:", "proxy-authorization:"))]
            prefix = "\r\n".join([f"{method} {path} {version}", *headers]).encode("latin-1") + b"\r\n\r\n" + rest
        try:
            upstream = self._connect(host, port)
        except LinkDown:
            client.sendall(http_reply(503))
            return
        except OSError:
            client.sendall(http_reply(502))
            return
        if tunnel:
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        self._relay(client, upstream, prefix)

    def _relay(self, client, upstream, prefix):
        with self.lock:
            self.active += 1
        try:
            if prefix:
                upstream.sendall(prefix)
            client.settimeout(None)
            upstream.settimeout(None)
            if not self.used:
                self.used = True
                cfg = load_config()
                cfg["proxy_used"] = True
                save_config(cfg)
            back = threading.Thread(target=self._pipe, args=(upstream, client, True), daemon=True)
            back.start()
            self._pipe(client, upstream, False)
            back.join()
        finally:
            with self.lock:
                self.active -= 1
            upstream.close()

    def _pipe(self, src, dst, count):
        try:
            while data := src.recv(65536):
                dst.sendall(data)
                if count:
                    with self.lock:
                        self.total += len(data)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def status(self):
        with self.lock:
            now = time.monotonic()
            since, base = self.mark
            if now - since >= 1:
                self.rate = (self.total - base) / (now - since)
                self.mark = (now, self.total)
            return {"port": PROXY_PORT, "alias": self.alias, "error": self.error, "active": self.active, "rate": self.rate, "used": self.used}

    def choose(self, alias):
        self.alias = alias or None
        cfg = load_config()
        cfg["downloads"] = self.alias
        save_config(cfg)
        log.info("downloads -> %s", self.alias or "internet in use")
        return {"ok": True, "error": None}


class Monitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.adapters, self.wifi, self.networks = [], {}, []
        self.probes, self.isp = {}, {}
        self.message = None
        self.ready = threading.Event()
        self.proxy = DownloadProxy(self)
        self.apps = installed_download_apps()
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self.rescan, daemon=True).start()

    def ip_of(self, alias):
        with self.lock:
            a = next((a for a in self.adapters if a["alias"] == alias), None)
        return a["ip"] if a and a["status"] == "Up" and a["ip"] and a["gw"] else None

    def _loop(self):
        while True:
            try:
                self._refresh()
            except Exception:
                log.exception("refresh failed")
            self.ready.set()
            time.sleep(3)

    def _refresh(self):
        adapters, wifi = list_adapters(), wifi_status()
        with self.lock:
            names = {a["alias"] for a in adapters}
            for alias in [a for a in self.probes if a not in names]:
                self.probes.pop(alias).halt.set()
            for a in adapters:
                probe = self.probes.get(a["alias"])
                live = a["status"] == "Up" and a["ip"] and a["gw"]
                if probe and (not live or (probe.ip, probe.gw) != (a["ip"], a["gw"])):
                    self.probes.pop(a["alias"]).halt.set()
                    probe = None
                if live and not probe:
                    probe = self.probes[a["alias"]] = Probe(a["ip"], a["gw"])
                    probe.start()
                    key = (a["ip"], a["gw"])
                    if key not in self.isp:
                        self.isp[key] = None
                        threading.Thread(target=self._isp, args=(key,), daemon=True).start()
            self.adapters, self.wifi = adapters, wifi

    def _isp(self, key):
        self.isp[key] = lookup_isp(key[0])

    def rescan(self):
        wifi_scan()
        time.sleep(4)
        networks = wifi_networks()
        with self.lock:
            self.networks = networks
        return True

    def state(self):
        with self.lock:
            links = []
            for a in self.adapters:
                kind = kind_of(a)
                wifi = self.wifi.get(a["alias"], {}) if kind == "wifi" else {}
                probe = self.probes.get(a["alias"])
                links.append({
                    "alias": a["alias"], "desc": a["desc"], "status": a["status"], "kind": kind,
                    "ssid": wifi.get("ssid"), "signal": wifi.get("signal"), "ip": a["ip"], "gw": a["gw"],
                    "metric": a["metric"], "isp": self.isp.get((a["ip"], a["gw"])),
                    "stats": summarize(probe.samples) if probe else None,
                })
            current = {l["ssid"] for l in links if l["ssid"]}
            networks = [n for n in self.networks if n["ssid"] not in current]
            message = self.message
        routed = [l for l in links if l["metric"] is not None]
        active = min(routed, key=lambda l: l["metric"])["alias"] if routed else None
        scored = [l for l in links if l["stats"] and l["stats"].get("score") is not None]
        best = min(scored, key=lambda l: l["stats"]["score"])["alias"] if scored else None
        return {
            "links": links, "active": active, "best": best, "networks": networks, "message": message,
            "loaded": self.ready.is_set(), "downloads": self.proxy.status(), "apps": self.apps,
        }

    def downloads(self, alias):
        return self.proxy.choose(alias)

    def use(self, alias):
        with self.lock:
            names = [a["alias"] for a in self.adapters]
        if alias not in names:
            return {"ok": False, "error": "That connection is gone."}
        out = powershell(PS_USE.format(target=alias.replace("'", "''"), names=",".join(ps_quote(n) for n in names)))
        ok = out.strip().endswith("ok")
        log.info("use %s -> %s", alias, "ok" if ok else out.strip()[-300:])
        self._refresh()
        return {"ok": ok, "error": None if ok else "Windows refused the change. Is LinkSwitch running as administrator?"}

    def join(self, ssid):
        with self.lock:
            alias = next((a["alias"] for a in self.adapters if kind_of(a) == "wifi"), None)
        if not alias:
            return {"ok": False, "error": "No Wi-Fi adapter found."}
        out = run(["netsh", "wlan", "connect", f"name={ssid}", f"ssid={ssid}", f"interface={alias}"])
        log.info("join %s -> %s", ssid, out.strip())
        for _ in range(20):
            time.sleep(1)
            if wifi_status().get(alias, {}).get("ssid") == ssid:
                self._refresh()
                return {"ok": True, "error": None}
        return {"ok": False, "error": f"Couldn't connect to {ssid}."}
