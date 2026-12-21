"""Plugin registry and discovery.

Three kinds of extension are supported out of the box:

* strategies   - subclasses of ``quantdesk.core.strategy.Strategy``
* data sources - subclasses of ``quantdesk.core.data.DataSource``
* panels       - subclasses of ``quantdesk.ui.panel.ResultPanel`` (extra result tabs)

Plugins are discovered from
1. the built-in packages,
2. ``~/.quantdesk/plugins`` (single ``.py`` files or packages),
3. installed Python packages exposing the ``quantdesk.plugins`` entry-point group.

A plugin module just decorates its classes with ``@register_strategy`` etc.
"""
from __future__ import annotations

import importlib
import importlib.util
import pkgutil
import sys
import traceback
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Callable


# Fallback for frozen builds; tests check this list matches the package contents.
BUILTIN_MODULES = [
    "quantdesk.datasources.alpaca",
    "quantdesk.datasources.local",
    "quantdesk.datasources.yahoo",
    "quantdesk.strategies.equity.technical",
    "quantdesk.strategies.indicators",
    "quantdesk.strategies.options.income",
    "quantdesk.panels.monthly_returns",
    "quantdesk.panels.risk_report",
]


@dataclass
class PluginInfo:
    name: str
    origin: str
    ok: bool = True
    error: str = ""
    provides: list[str] = field(default_factory=list)


class Registry:
    def __init__(self) -> None:
        self.strategies: dict[str, type] = {}
        self.datasources: dict[str, type] = {}
        self.panels: dict[str, type] = {}
        self.plugins: list[PluginInfo] = []
        self._current: PluginInfo | None = None
        self._builtins_loaded = False

    # -- decorators -------------------------------------------------------
    def _add(self, table: dict, kind: str, cls: type) -> type:
        key = getattr(cls, "key", "") or cls.__name__
        cls.key = key
        table[key] = cls
        if self._current is not None:
            self._current.provides.append(f"{kind}:{key}")
        return cls

    def strategy(self, cls: type) -> type:
        return self._add(self.strategies, "strategy", cls)

    def datasource(self, cls: type) -> type:
        return self._add(self.datasources, "datasource", cls)

    def panel(self, cls: type) -> type:
        return self._add(self.panels, "panel", cls)

    # -- discovery ---------------------------------------------------------
    def _load(self, name: str, origin: str, loader: Callable[[], object]) -> None:
        info = PluginInfo(name=name, origin=origin)
        self._current = info
        try:
            obj = loader()
            register = getattr(obj, "register", None)
            if callable(register) and not isinstance(obj, type):
                register(self)
        except Exception as exc:  # a broken plugin must never take the app down
            info.ok = False
            info.error = f"{exc}\n{traceback.format_exc()}"
        finally:
            self._current = None
        self.plugins.append(info)

    def load_builtins(self) -> None:
        if self._builtins_loaded:
            return
        self._builtins_loaded = True
        names = []
        for pkg_name in ("quantdesk.datasources", "quantdesk.strategies", "quantdesk.panels"):
            pkg = importlib.import_module(pkg_name)
            names += [m.name for m in pkgutil.walk_packages(pkg.__path__, pkg_name + ".") if not m.ispkg]
        if not names:  # some frozen builds cannot list package contents
            names = BUILTIN_MODULES
        for name in names:
            self._load(name, "built-in", lambda n=name: importlib.import_module(n))

    def load_directory(self, directory: Path) -> None:
        directory = Path(directory)
        if not directory.is_dir():
            return
        for path in sorted(directory.iterdir()):
            if path.name.startswith(("_", ".")):
                continue
            if path.suffix == ".py":
                target = path
            elif path.is_dir() and (path / "__init__.py").exists():
                target = path / "__init__.py"
            else:
                continue
            mod_name = f"quantdesk_userplugin_{path.stem}"

            def loader(mod_name=mod_name, target=target, path=path):
                spec = importlib.util.spec_from_file_location(
                    mod_name, target,
                    submodule_search_locations=[str(path)] if path.is_dir() else None)
                module = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = module
                spec.loader.exec_module(module)
                return module

            self._load(path.name, str(directory), loader)

    def load_entry_points(self) -> None:
        try:
            eps = entry_points(group="quantdesk.plugins")
        except TypeError:  # very old importlib.metadata
            eps = entry_points().get("quantdesk.plugins", [])
        for ep in eps:
            self._load(ep.name, f"entry point ({ep.value})", ep.load)

    def discover(self, extra_dirs: list[Path] | None = None) -> None:
        from . import config

        self.load_builtins()
        self.load_directory(config.plugins_dir())
        for d in extra_dirs or []:
            self.load_directory(d)
        self.load_entry_points()

    def reload_user_plugins(self, extra_dirs: list[Path] | None = None) -> None:
        """Re-import user/entry-point plugins (built-ins stay loaded)."""
        builtin = [p for p in self.plugins if p.origin == "built-in"]
        keep = {s.split(":", 1)[1] for p in builtin for s in p.provides}
        for table in (self.strategies, self.datasources, self.panels):
            for k in list(table):
                if k not in keep:
                    del table[k]
        self.plugins = builtin
        from . import config

        self.load_directory(config.plugins_dir())
        for d in extra_dirs or []:
            self.load_directory(d)
        self.load_entry_points()


REGISTRY = Registry()
register_strategy = REGISTRY.strategy
register_datasource = REGISTRY.datasource
register_panel = REGISTRY.panel
