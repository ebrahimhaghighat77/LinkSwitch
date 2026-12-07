import hashlib
import json
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO = "ebrahimhaghighat77/LinkSwitch"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
INSTALLER = re.compile(r"LinkSwitch-Setup-[\d.]+\.exe")
HEADERS = {"User-Agent": "LinkSwitch", "Accept": "application/vnd.github+json"}


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def latest(current):
    try:
        with urllib.request.urlopen(urllib.request.Request(API, headers=HEADERS), timeout=15) as r:
            rel = json.load(r)
    except urllib.error.HTTPError as e:
        return {"ok": False, "reason": "no_release" if e.code == 404 else "rate_limited" if e.code in (403, 429) else "failed"}
    except (OSError, ValueError):
        return {"ok": False, "reason": "offline"}
    version = (rel.get("tag_name") or "").lstrip("v")
    asset = next((a for a in rel.get("assets", []) if INSTALLER.fullmatch(a.get("name", ""))), None)
    if asset and not asset.get("browser_download_url", "").startswith(DOWNLOADS):
        asset = None
    return {
        "ok": True, "current": current, "latest": version,
        "newer": version_tuple(version) > version_tuple(current),
        "notes": rel.get("body") or "", "page": rel.get("html_url"), "asset": asset,
    }


def install(current):
    info = latest(current)
    if not info["ok"]:
        return info
    asset = info["asset"]
    if not info["newer"]:
        return {"ok": False, "reason": "up_to_date"}
    if not asset:
        return {"ok": False, "reason": "no_installer"}
    path = Path(tempfile.gettempdir(), "LinkSwitch-update", asset["name"])
    path.parent.mkdir(exist_ok=True)
    digest = hashlib.sha256()
    try:
        req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "LinkSwitch"})
        with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
                digest.update(chunk)
    except OSError:
        return {"ok": False, "reason": "download"}
    expected = (asset.get("digest") or "").removeprefix("sha256:").lower()
    if path.stat().st_size != asset.get("size") or (expected and digest.hexdigest() != expected):
        path.unlink(missing_ok=True)
        return {"ok": False, "reason": "corrupt"}
    subprocess.Popen([str(path), "/S"], close_fds=True)
    return {"ok": True, "version": info["latest"]}
