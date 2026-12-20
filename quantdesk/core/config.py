"""User settings stored in ~/.quantdesk/config.json (override with QUANTDESK_HOME)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def app_dir() -> Path:
    d = Path(os.environ.get("QUANTDESK_HOME", Path.home() / ".quantdesk"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def plugins_dir() -> Path:
    d = app_dir() / "plugins"
    if not d.exists():
        d.mkdir(parents=True, exist_ok=True)
        (d / "README.txt").write_text(
            "Drop QuantDesk plugin files (*.py) or packages here.\n"
            "They are loaded at start-up and with Plugins > Reload plugins.\n"
            "See examples/plugins in the QuantDesk source for templates.\n"
        )
    return d


def cache_dir() -> Path:
    d = app_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _config_path() -> Path:
    return app_dir() / "config.json"


def load_config() -> dict[str, Any]:
    p = _config_path()
    if p.exists():
        try:
            return json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_config(cfg: dict[str, Any]) -> None:
    p = _config_path()
    p.write_text(json.dumps(cfg, indent=2, default=str))
    try:
        os.chmod(p, 0o600)  # API keys live here
    except OSError:
        pass


def get(key: str, default: Any = None) -> Any:
    return load_config().get(key, default)


def set_many(values: dict[str, Any]) -> None:
    cfg = load_config()
    cfg.update(values)
    save_config(cfg)
