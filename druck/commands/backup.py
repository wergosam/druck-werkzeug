"""Sicherungen der CUPS-Einstellungen: auflisten, neu anlegen, zurückspielen.

Die Sicherungen entstehen als Ordner ~/druck-backup-JJJJMMTT-HHMMSS (z. B. beim „Queue neu aufbauen“)
mit etc-cups.tar.gz (= /etc/cups), lpoptions, lpstat-t.txt und pakete.txt.
"""
from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .. import ui
from ..context import Context
from .repair import Repair
from ..i18n import tr

PREFIX = "druck-backup-"
_RE_NAME = re.compile(r"^druck-backup-(\d{8})-(\d{6})$")


@dataclass
class Backup:
    path: Path
    when: str                       # „28.11.2026 10:15“ (Rohname, wenn nicht lesbar)
    has_tar: bool                   # enthält /etc/cups?
    has_lpoptions: bool
    size: int                       # Bytes des /etc/cups-Archivs (0 = keins)

    @property
    def name(self) -> str:
        return self.path.name


def format_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB".replace(".", ",")


def label(b: Backup) -> str:
    """Eine Zeile für die Auswahlliste."""
    parts = [b.when]
    if b.has_tar:
        parts.append(f"Druckeinstellungen ({format_size(b.size)})")
    else:
        parts.append("UNVOLLSTÄNDIG: ohne Druckeinstellungen")
    if b.has_lpoptions:
        parts.append("eigene Voreinstellungen")
    return "  ·  ".join(parts)


def list_backups(ctx: Context) -> list[Backup]:
    """Alle Sicherungen im Home-Ordner, neueste zuerst."""
    out: list[Backup] = []
    try:
        entries = [p for p in ctx.home.iterdir() if p.is_dir() and _RE_NAME.match(p.name)]
    except OSError:
        return []
    for p in entries:
        m = _RE_NAME.match(p.name)
        try:
            t = time.strptime(m[1] + m[2], "%Y%m%d%H%M%S")
            when = time.strftime("%d.%m.%Y %H:%M", t)
        except ValueError:
            when = p.name
        tar = p / "etc-cups.tar.gz"
        out.append(Backup(p, when, tar.is_file(), (p / "lpoptions").is_file(),
                          tar.stat().st_size if tar.is_file() else 0))
    return sorted(out, key=lambda b: b.name, reverse=True)


def create(ctx: Context) -> bool:
    """Neue Sicherung anlegen (gleiche Logik wie beim „Queue neu aufbauen“)."""
    return Repair(ctx, "", "", "", False).step_backup()


def restore(ctx: Context, folder: Path) -> bool:
    """Sicherung zurückspielen: Druckdienst stoppen, /etc/cups entpacken, Dienst wieder starten.

    Vorher wird automatisch eine Sicherung des aktuellen Zustands angelegt, damit sich das
    Zurückspielen selbst wieder rückgängig machen lässt.
    """
    sh = ctx.sh
    folder = Path(folder)
    try:
        inside = folder.resolve().parent == ctx.home.resolve()
    except OSError:
        inside = False
    if not inside or not _RE_NAME.match(folder.name):
        ui.err("Das ist keine gültige Sicherung (erwartet: ~/druck-backup-JJJJMMTT-HHMMSS).")
        return False
    tar = folder / "etc-cups.tar.gz"
    if not tar.is_file():
        ui.err(tr('In dieser Sicherung fehlt etc-cups.tar.gz – sie kann nicht zurückgespielt '
            'werden: {folder}', folder=folder))
        return False
    if not sh.have("systemctl") or not sh.have("tar"):
        ui.err("„systemctl“ oder „tar“ fehlt – Zurückspielen ist hier nicht möglich.")
        return False
    if not sh.is_root and not ctx.dry_run and not sh.ensure_sudo(required=False):
        ui.err("Administratorrechte (sudo) sind nicht verfügbar oder wurden abgelehnt.")
        return False

    ui.sec("1. Aktuellen Zustand sichern (damit sich alles rückgängig machen lässt)")
    create(ctx)

    ui.sec("2. Druckdienst anhalten")
    sh.run(["systemctl", "stop", "cups.service", "cups.socket"], sudo=True, mutating=True, timeout=60)

    ok = False
    try:
        ui.sec("3. Einstellungen zurückspielen")
        r = sh.run(["tar", "xzf", tar, "-C", "/"], sudo=True, mutating=True, timeout=120)
        if r.ok:
            ui.ok("/etc/cups wurde zurückgespielt")
            ok = True
        else:
            msg = (r.err or r.out).strip().splitlines()
            ui.err(tr("Entpacken fehlgeschlagen: {msg}", msg=msg[-1]) if msg else tr("Entpacken fehlgeschlagen."))
        lpo = folder / "lpoptions"
        if ok and lpo.is_file() and not ctx.dry_run:
            dest = ctx.home / ".cups" / "lpoptions"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(lpo, dest)
            ui.ok("~/.cups/lpoptions (eigene Voreinstellungen) wurde zurückgespielt")
    finally:                                # der Druckdienst muss in jedem Fall wieder laufen
        ui.sec("4. Druckdienst wieder starten")
        sh.run(["systemctl", "start", "cups.socket", "cups.service"], sudo=True, mutating=True, timeout=60)
        if not ctx.dry_run:
            for _ in range(8):
                if sh.run(["lpstat", "-r"], timeout=5).ok:
                    ui.ok("Der Druckdienst läuft wieder")
                    break
                time.sleep(0.75)
            else:
                ui.warn("Der Druckdienst antwortet noch nicht. Bitte kurz warten und ↻ klicken.")
    if ok:
        ui.info("Dateien, die erst nach dieser Sicherung entstanden sind, bleiben bestehen; "
                "eingerichtete Drucker entsprechen aber wieder dem Stand der Sicherung.")
    return ok
