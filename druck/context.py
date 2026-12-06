"""Gemeinsamer Zustand statt globaler Variablen."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import ui
from .sh import Shell


@dataclass
class Context:
    sh: Shell
    home: Path
    tmp: Path
    user: str
    yes: bool = False
    dry_run: bool = False
    queue: str | None = None
    avahi_started: bool = False   # dieses Tool hat avahi-daemon für die Sitzung gestartet
    startup: bool = True          # Startprüfungen (avahi) beim Öffnen von Menü/GUI
    distro: object | None = None  # erkannte Distribution (None = bei Bedarf aus /etc/os-release erkennen)

    @property
    def keep(self) -> Path:
        d = self.home / "druck-test"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def workdir(self, name: str) -> Path:
        d = self.tmp / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    def confirm(self, question: str, default: bool = True) -> bool:
        return ui.confirm(question, self.yes, default)
