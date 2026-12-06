"""Befunde sammeln (ersetzt FIND_BAD/FIND_WARN/FIND_HINT und die F_*-Flags)."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ui
from .i18n import tr


@dataclass
class Findings:
    bad: list[str] = field(default_factory=list)
    warns: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)

    def add_bad(self, msg: str, flag: str | None = None) -> None:
        msg = tr(msg)
        ui.err(msg)
        self.bad.append(msg)
        if flag:
            self.flags.add(flag)

    def add_warn(self, msg: str, flag: str | None = None) -> None:
        msg = tr(msg)
        ui.warn(msg)
        self.warns.append(msg)
        if flag:
            self.flags.add(flag)

    def hint(self, msg: str) -> None:
        self.hints.append(tr(msg))

    def has(self, *names: str) -> bool:
        return bool(self.flags & set(names))
