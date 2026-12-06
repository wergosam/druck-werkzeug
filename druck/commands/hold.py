"""Paket festhalten oder freigeben: Arch per IgnorePkg in /etc/pacman.conf, sonst über den Paketmanager
(apt-mark hold, dnf versionlock, zypper addlock)."""
from __future__ import annotations

import difflib
import re
import time
from pathlib import Path

from .. import distro, pacman, ui
from ..context import Context
from ..i18n import tr

CONF = Path("/etc/pacman.conf")


def edit_ignorepkg(text: str, mode: str, pkg: str) -> str:
    """Reine Funktion: mode 'add' | 'remove'. Kommentierte Zeilen bleiben unberührt."""
    out: list[str] = []
    found = False
    for line in text.split("\n"):
        m = re.match(r"^(\s*IgnorePkg\s*=\s*)(.*)$", line)
        if not m:
            out.append(line)
            continue
        found = True
        pk = m[2].split()
        if mode == "add" and pkg not in pk:
            pk.append(pkg)
        if mode == "remove":
            pk = [p for p in pk if p != pkg]
        if pk:
            out.append(m[1] + " ".join(pk))
    if mode == "add" and not found:
        res, done = [], False
        for line in out:
            res.append(line)
            if not done and line.strip() == "[options]":
                res.append(f"IgnorePkg = {pkg}")
                done = True
        out = res
    return "\n".join(out)


def run_generic(ctx: Context, pm, key: str) -> None:
    """Festhalten/Freigeben über den Paketmanager der Distribution (Debian, Fedora, openSUSE)."""
    if pm.family == distro.UNKNOWN or not pm.supports_hold:
        ui.err("Für diese Distribution kann das Programm Pakete nicht festhalten.")
        return
    names = distro.pkgs_for(pm.family, key)
    name = next((n for n in names if pm.installed(n)), None)
    if name is None:
        ui.err(tr('{key} ist nicht installiert (gesucht: {v1})', key=key, v1=', '.join(names)))
        return
    if not ctx.sh.ensure_sudo(True):
        return
    print(f"{ui.BD}{tr('{name} festhalten / freigeben', name=name)}{ui.N}")
    held = pm.is_held(name)
    ui.info(tr('Installiert: {v1}', v1=pm.installed(name)))
    ui.info(tr("Zustand: festgehalten (wird bei Updates nicht geändert)") if held else tr("Zustand: nicht festgehalten"))
    i = ui.choose("Was soll geschehen?", [tr('{name} festhalten', name=name), f"{name} freigeben"])
    if i is None:
        print("Abgebrochen.")
        return
    if i == 0 and held or i == 1 and not held:
        ui.info("Keine Änderung nötig.")
        return
    if not ctx.confirm(f"{name} wirklich {'festhalten' if i == 0 else 'freigeben'}?"):
        print("Abgebrochen.")
        return
    ok = pm.hold(name) if i == 0 else pm.unhold(name)
    if ctx.dry_run:
        ui.ok("Trockenlauf: nichts wurde wirklich geändert")
    elif ok:
        ui.ok(tr('{name} {v1}', name=name, v1='festgehalten' if i == 0 else 'freigegeben'))
        if i == 0:
            ui.info("Gehaltene Pakete können bei späteren Updates Abhängigkeitsprobleme machen. "
                    "Nach größeren Updates kurz testen.")
    else:
        ui.err("Der Paketmanager hat die Änderung abgelehnt (Rechte? Plugin vorhanden?)")


def run(ctx: Context, pkg: str = "libcupsfilters") -> None:
    pm = distro.get_pm(ctx)
    if pm.family != distro.ARCH:
        return run_generic(ctx, pm, pkg)
    if not ctx.sh.ensure_sudo(True):
        return
    print(f"{ui.BD}{tr('{pkg} festhalten / freigeben', pkg=pkg)}{ui.N}")
    ui.info(tr('Installiert: {v1}', v1=pacman.installed(ctx, pkg) or 'nicht installiert'))
    text = CONF.read_text()
    cur = [l for l in text.splitlines() if re.match(r"^\s*IgnorePkg", l)]
    ui.info(tr('Aktuelle IgnorePkg-Zeile: {v1}', v1=cur[0] if cur else '(keine)'))
    i = ui.choose("Was soll geschehen?", [tr('{pkg} festhalten (IgnorePkg ergänzen)', pkg=pkg),
                                          f"{pkg} freigeben (aus IgnorePkg entfernen)"])
    if i is None:
        print("Abgebrochen.")
        return
    mode = ("add", "remove")[i]
    new = edit_ignorepkg(text, mode, pkg)
    if new == text:
        ui.info("Keine Änderung nötig.")
        return
    print(tr('  Änderung an {CONF}:', CONF=CONF))
    diff = difflib.unified_diff(text.split("\n"), new.split("\n"), str(CONF), "neu", lineterm="")
    ui.indent("\n".join(diff), 5)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = f"{CONF}.bak-druck-{stamp}"
    if not ctx.confirm(tr('Änderung übernehmen (Sicherung: {backup})?', backup=backup)):
        print("Abgebrochen.")
        return
    tmp = ctx.tmp / "pacman.conf.new"
    tmp.write_text(new)
    sh = ctx.sh
    if sh.run(["cp", "-a", CONF, backup], sudo=True, mutating=True).ok and \
       sh.run(["install", "-m", "644", tmp, CONF], sudo=True, mutating=True).ok:
        ui.ok(tr('{CONF} aktualisiert', CONF=CONF))
        if mode == "add":
            ui.info("Gehaltene Pakete können bei späteren Updates Abhängigkeitsprobleme machen "
                    "(neue poppler-/qpdf-Sonames). Nach größeren Updates kurz testen.")
    else:
        ui.err("Schreiben fehlgeschlagen")
