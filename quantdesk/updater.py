"""In-app updates from GitHub Releases.

Release assets (built by .github/workflows/release.yml):
    QuantDesk-macOS-arm64.zip     QuantDesk.app (zipped with ditto)
    QuantDesk-Windows-x64.zip     contents of the PyInstaller QuantDesk folder
    <asset>.sha256                hex digest of the asset

How an update is applied depends on how QuantDesk is running:
    bundle  packaged app: download, verify, swap the app on disk after we quit, relaunch
    source  git checkout (developers): tell the user to `git pull`
    pip     pip-installed package: `pip install --upgrade` the release wheel, relaunch
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from quantdesk import __version__

REPO = os.environ.get("QUANTDESK_UPDATE_REPO", "swapnikkota/quantdesk")
API_URL = os.environ.get("QUANTDESK_UPDATE_URL", f"https://api.github.com/repos/{REPO}/releases/latest")
TIMEOUT = 15


class UpdateError(RuntimeError):
    pass


@dataclass
class UpdateInfo:
    version: str
    notes: str
    page_url: str
    asset_name: str | None = None
    asset_url: str | None = None
    asset_size: int = 0
    sha256_url: str | None = None
    wheel_url: str | None = None


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v.split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def asset_name_for_platform() -> str | None:
    if sys.platform == "darwin":
        arch = "arm64" if platform.machine() in ("arm64", "aarch64") else "x86_64"
        return f"QuantDesk-macOS-{arch}.zip"
    if sys.platform.startswith("win"):
        return "QuantDesk-Windows-x64.zip"
    return None


def install_kind() -> str:
    if getattr(sys, "frozen", False):
        return "bundle"
    root = Path(__file__).resolve().parents[1]
    if (root / ".git").exists():
        return "source"
    return "pip"


def _ssl_context() -> ssl.SSLContext:
    """TLS context that trusts a known list of certificate authorities.

    A packaged app has no system CA list for Python to find (macOS especially), so downloads
    failed with CERTIFICATE_VERIFY_FAILED. We use the certifi bundle that ships inside the app.
    SSL_CERT_FILE still wins, for people behind a corporate proxy with its own certificate.
    """
    cafile = os.environ.get("SSL_CERT_FILE")
    if not cafile or not os.path.exists(cafile):
        try:
            import certifi

            cafile = certifi.where()
        except ImportError:
            cafile = None
    return ssl.create_default_context(cafile=cafile)


def _get(url: str, accept: str = "application/octet-stream"):
    req = urllib.request.Request(url, headers={"User-Agent": f"QuantDesk/{__version__}", "Accept": accept})
    return urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context())


def check(current: str = __version__) -> UpdateInfo | None:
    """Return info about a newer release, or None if this version is current."""
    try:
        with _get(API_URL, "application/vnd.github+json") as r:
            data = json.load(r)
    except Exception as exc:
        raise UpdateError(f"Could not check for updates: {exc}") from exc
    tag = data.get("tag_name") or ""
    if not tag or data.get("draft") or data.get("prerelease"):
        return None
    if not is_newer(tag, current):
        return None
    assets = {a["name"]: a for a in data.get("assets", [])}
    info = UpdateInfo(version=tag.lstrip("v"), notes=data.get("body") or "",
                      page_url=data.get("html_url") or f"https://github.com/{REPO}/releases")
    want = asset_name_for_platform()
    if want and want in assets:
        info.asset_name = want
        info.asset_url = assets[want]["browser_download_url"]
        info.asset_size = assets[want].get("size", 0)
        sha = assets.get(want + ".sha256")
        info.sha256_url = sha["browser_download_url"] if sha else None
    wheel = next((a for n, a in assets.items() if n.endswith(".whl")), None)
    info.wheel_url = wheel["browser_download_url"] if wheel else None
    return info


def updates_dir() -> Path:
    from quantdesk.core import config

    d = config.app_dir() / "updates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def download(info: UpdateInfo, progress: Callable[[float], None] | None = None) -> Path:
    """Download the platform asset and verify its SHA-256 checksum."""
    if not info.asset_url:
        raise UpdateError("This release has no download for your platform.")
    dest = updates_dir() / info.asset_name
    h = hashlib.sha256()
    try:
        with _get(info.asset_url) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.asset_size or 0)
            done = 0
            while chunk := r.read(1 << 16):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total)
        if info.sha256_url:
            with _get(info.sha256_url) as r:
                expected = r.read().decode().split()[0].strip().lower()
            if expected != h.hexdigest():
                dest.unlink(missing_ok=True)
                raise UpdateError("Downloaded file failed its checksum. Nothing was changed; try again.")
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"Download failed: {exc}") from exc
    return dest


# ------------------------------------------------------------------ applying
def current_app_path() -> Path:
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        for p in exe.parents:
            if p.suffix == ".app":
                return p
        raise UpdateError("Could not find the QuantDesk.app bundle.")
    return exe.parent


def _extract(zip_path: Path) -> Path:
    out = Path(tempfile.mkdtemp(prefix="quantdesk_update_", dir=updates_dir()))
    if sys.platform == "darwin":
        # ditto keeps the symlinks and permissions an .app bundle needs (zipfile does not)
        subprocess.run(["ditto", "-x", "-k", str(zip_path), str(out)], check=True)
        apps = list(out.glob("*.app"))
        if not apps:
            raise UpdateError("Update archive does not contain an app.")
        return apps[0]
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(out)
    inner = [p for p in out.iterdir()]
    return inner[0] if len(inner) == 1 and inner[0].is_dir() else out


MAC_SCRIPT = """#!/bin/bash
# QuantDesk updater: waits for the app to quit, swaps the bundle, relaunches.
PID={pid}; APP="{app}"; NEW="{new}"; LOG="{log}"
exec >>"$LOG" 2>&1
echo "$(date) updating $APP"
for i in $(seq 1 120); do kill -0 $PID 2>/dev/null || break; sleep 0.5; done
rm -rf "$APP.old"
if mv "$APP" "$APP.old" && mv "$NEW" "$APP"; then
  xattr -dr com.apple.quarantine "$APP" 2>/dev/null
  rm -rf "$APP.old"
  echo "update installed"
else
  echo "update failed, restoring"
  [ -d "$APP.old" ] && [ ! -d "$APP" ] && mv "$APP.old" "$APP"
fi
open "$APP"
"""

WIN_SCRIPT = r"""@echo off
rem QuantDesk updater: waits for the app to quit, replaces its files, relaunches.
set PID={pid}
:wait
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul && (timeout /t 1 /nobreak >nul & goto wait)
robocopy "{new}" "{app}" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS >> "{log}"
start "" "{app}\QuantDesk.exe"
"""


def apply_bundle_update(zip_path: Path) -> None:
    """Start a helper that swaps the app once this process exits. Caller must quit next."""
    app = current_app_path()
    if not os.access(app.parent, os.W_OK):
        raise UpdateError(f"No permission to replace {app}. Move QuantDesk somewhere you can write "
                          f"to (e.g. your Applications folder) and try again.")
    new = _extract(zip_path)
    log = updates_dir() / "update.log"
    if sys.platform == "darwin":
        script = updates_dir() / "apply_update.sh"
        script.write_text(MAC_SCRIPT.format(pid=os.getpid(), app=app, new=new, log=log))
        script.chmod(0o755)
        subprocess.Popen(["/bin/bash", str(script)], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform.startswith("win"):
        script = updates_dir() / "apply_update.bat"
        script.write_text(WIN_SCRIPT.format(pid=os.getpid(), app=app, new=new, log=log))
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True)
    else:
        raise UpdateError("Automatic install is not supported on this platform.")


def apply_pip_update(info: UpdateInfo) -> None:
    """Upgrade a pip-installed QuantDesk from the release wheel, then relaunch."""
    if not info.wheel_url:
        raise UpdateError("This release has no wheel to install.")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", info.wheel_url],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise UpdateError("pip upgrade failed:\n" + (r.stderr or r.stdout)[-800:])
    subprocess.Popen([sys.executable, "-m", "quantdesk"], start_new_session=True)


def cleanup_old_downloads() -> None:
    """Remove leftovers from a previous update (called on start-up)."""
    try:
        for p in updates_dir().iterdir():
            if p.name == "update.log":
                continue
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    except OSError:
        pass
