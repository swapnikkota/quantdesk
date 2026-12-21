import hashlib
import json
import os
import pkgutil
import stat
import sys
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from quantdesk import updater

ROOT = Path(__file__).resolve().parents[1]


def test_version_compare():
    assert updater.is_newer("v0.2.0", "0.1.0")
    assert updater.is_newer("0.10.0", "0.9.9")
    assert not updater.is_newer("v0.1.0", "0.1.0")
    assert not updater.is_newer("0.0.9", "0.1.0")


def test_builtin_module_fallback_matches_package():
    from quantdesk.core.registry import BUILTIN_MODULES
    import importlib

    found = []
    for pkg in ("quantdesk.datasources", "quantdesk.strategies", "quantdesk.panels"):
        m = importlib.import_module(pkg)
        found += [x.name for x in pkgutil.walk_packages(m.__path__, pkg + ".") if not x.ispkg]
    assert sorted(found) == sorted(BUILTIN_MODULES)


def test_changelog_section():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from changelog_section import section

    assert "First release" in section("0.1.0")


@pytest.fixture
def fake_github(tmp_path, monkeypatch):
    """Serves a releases/latest JSON plus assets from a temp folder."""
    payload = b"pretend this is QuantDesk.app"
    name = updater.asset_name_for_platform() or "QuantDesk-macOS-arm64.zip"
    monkeypatch.setattr(updater, "asset_name_for_platform", lambda: name)
    (tmp_path / name).write_bytes(payload)
    (tmp_path / f"{name}.sha256").write_text(hashlib.sha256(payload).hexdigest() + f"  {name}\n")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    base = f"http://127.0.0.1:{srv.server_port}"
    release = {"tag_name": "v9.9.9", "body": "## New\n- things", "html_url": base,
               "draft": False, "prerelease": False,
               "assets": [{"name": name, "browser_download_url": f"{base}/{name}", "size": len(payload)},
                          {"name": f"{name}.sha256", "browser_download_url": f"{base}/{name}.sha256"}]}
    (tmp_path / "latest.json").write_text(json.dumps(release))
    monkeypatch.setattr(updater, "API_URL", f"{base}/latest.json")
    monkeypatch.setattr(updater, "updates_dir", lambda: tmp_path / "dl")
    (tmp_path / "dl").mkdir()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield tmp_path, name, payload
    srv.shutdown()


def test_check_and_download(fake_github):
    folder, name, payload = fake_github
    info = updater.check("0.1.0")
    assert info.version == "9.9.9" and info.asset_name == name
    assert updater.check("9.9.9") is None
    seen = []
    path = updater.download(info, seen.append)
    assert path.read_bytes() == payload and seen and seen[-1] == pytest.approx(1.0)


def test_download_rejects_bad_checksum(fake_github):
    folder, name, _ = fake_github
    (folder / f"{name}.sha256").write_text("0" * 64)
    info = updater.check("0.1.0")
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.download(info)
    assert not (folder / "dl" / name).exists()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="bash script for macOS")
def test_mac_swap_script(tmp_path):
    """Runs the macOS swap script with stubbed `open`/`xattr` against a fake bundle."""
    app = tmp_path / "Applications" / "QuantDesk.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "version").write_text("old")
    new = tmp_path / "stage" / "QuantDesk.app"
    (new / "Contents").mkdir(parents=True)
    (new / "Contents" / "version").write_text("new")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for tool in ("open", "xattr"):
        f = stubs / tool
        f.write_text(f"#!/bin/bash\necho {tool} \"$@\" >> {tmp_path}/calls\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    dead = subprocess.Popen(["true"])
    dead.wait()
    script = tmp_path / "apply.sh"
    script.write_text(updater.MAC_SCRIPT.format(pid=dead.pid, app=app, new=new, log=tmp_path / "log"))
    env = dict(os.environ, PATH=f"{stubs}:{os.environ['PATH']}")
    subprocess.run(["/bin/bash", str(script)], env=env, check=True, timeout=30)
    assert (app / "Contents" / "version").read_text() == "new"
    assert not (app.parent / "QuantDesk.app.old").exists()
    assert f"open {app}" in (tmp_path / "calls").read_text()


def test_install_kind_from_source():
    assert updater.install_kind() in ("source", "pip")


def test_tls_context_has_trusted_certificates(monkeypatch):
    """A packaged app has no system CA list; the context must carry its own (the 0.2.0 bug)."""
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    ctx = updater._ssl_context()
    assert len(ctx.get_ca_certs()) > 50
    assert ctx.verify_mode.name == "CERT_REQUIRED" and ctx.check_hostname


def test_ssl_cert_file_override(monkeypatch, tmp_path):
    import certifi

    bundle = tmp_path / "corp.pem"
    bundle.write_text(open(certifi.where()).read())
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    assert updater._ssl_context().get_ca_certs()
