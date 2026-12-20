"""Declarative parameters.

Strategies, data sources and other plugins declare their settings as a list of
``Param`` objects. The desktop UI builds input forms from them automatically and
the CLI accepts them as ``key=value`` pairs, so a plugin never needs UI code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Sequence


@dataclass
class Param:
    name: str
    default: Any
    label: str = ""
    help: str = ""

    @property
    def display(self) -> str:
        return self.label or self.name.replace("_", " ").capitalize()

    def coerce(self, value: Any) -> Any:
        return value


@dataclass
class IntParam(Param):
    min: int = 0
    max: int = 1_000_000_000
    step: int = 1

    def coerce(self, value: Any) -> int:
        return max(self.min, min(self.max, int(float(value))))


@dataclass
class FloatParam(Param):
    min: float = -1e12
    max: float = 1e12
    step: float = 0.1
    decimals: int = 4

    def coerce(self, value: Any) -> float:
        return max(self.min, min(self.max, float(value)))


@dataclass
class BoolParam(Param):
    def coerce(self, value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "y", "on"}
        return bool(value)


@dataclass
class ChoiceParam(Param):
    choices: Sequence[str] = field(default_factory=list)

    def coerce(self, value: Any) -> str:
        value = str(value)
        if self.choices and value not in self.choices:
            raise ValueError(f"{self.name}: '{value}' not in {list(self.choices)}")
        return value


@dataclass
class StrParam(Param):
    def coerce(self, value: Any) -> str:
        return "" if value is None else str(value)


@dataclass
class SecretParam(StrParam):
    """A string shown as a password field and remembered in the user config."""


class Configurable:
    """Mixin: turns ``params`` into validated attributes on ``self.p``."""

    key: str = ""
    name: str = ""
    description: str = ""
    params: list[Param] = []

    def __init__(self, **kwargs: Any) -> None:
        known = {p.name: p for p in self.params}
        unknown = set(kwargs) - set(known)
        if unknown:
            raise ValueError(f"{type(self).__name__}: unknown parameter(s) {sorted(unknown)}")
        values = {n: p.coerce(kwargs.get(n, p.default)) for n, p in known.items()}
        self.p = SimpleNamespace(**values)

    @classmethod
    def param_defaults(cls) -> dict[str, Any]:
        return {p.name: p.default for p in cls.params}

    def param_values(self) -> dict[str, Any]:
        return dict(vars(self.p))
