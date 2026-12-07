import base64
import ctypes
import sys
import threading
import winreg
from pathlib import Path

import webview

import engine
import updater

VERSION = "1.2.3"
TITLE = "LinkSwitch"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ASSETS = HERE / "assets" if hasattr(sys, "_MEIPASS") else HERE.parent / "assets"
window = {"w": None}


class Api:
    def __init__(self, monitor):
        self._monitor = monitor

    def state(self):
        return self._monitor.state()

    def use(self, alias):
        return self._monitor.use(alias)

    def join(self, ssid):
        return self._monitor.join(ssid)

    def rescan(self):
        return self._monitor.rescan()

    def downloads(self, alias):
        return self._monitor.downloads(alias)

    def info(self):
        return {"version": VERSION}

    def check_update(self):
        r = updater.latest(VERSION)
        if r["ok"]:
            asset = r.pop("asset")
            r["size"] = asset and asset["size"]
        return r

    def install_update(self):
        r = updater.install(VERSION)
        if r["ok"] and window["w"]:
            engine.log.info("installing update %s", r["version"])
            threading.Timer(1.5, window["w"].destroy).start()
        return r


def dark_mode():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def page():
    html = (HERE / "ui.html").read_text(encoding="utf-8")
    logo = base64.b64encode((ASSETS / "scidev.png").read_bytes()).decode()
    return html.replace("{{SCIDEV_PNG}}", f"data:image/png;base64,{logo}").replace("{{VERSION}}", VERSION)


def main():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\LinkSwitch")
    if ctypes.windll.kernel32.GetLastError() == 183:
        hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        return
    engine.setup_log()
    engine.log.info("LinkSwitch %s starting, admin=%s", VERSION, bool(ctypes.windll.shell32.IsUserAnAdmin()))
    monitor = engine.Monitor()
    window["w"] = webview.create_window(
        TITLE, html=page(), js_api=Api(monitor),
        width=1120, height=820, min_size=(760, 560), background_color="#15171C" if dark_mode() else "#F3F4F7",
    )
    webview.start(gui="edgechromium", private_mode=True)
    ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
