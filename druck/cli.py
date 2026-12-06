"""Kommandozeile und Menü."""
from __future__ import annotations

import argparse
import os
import pwd
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path

from . import __version__, i18n, ui
from . import deps, settings, startup
from .commands import auto, detect, diagnose, downgrade, filtertest, hold, matrix, repair
from .context import Context
from .sh import Shell
from .i18n import tr


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="druck", description="Druck-Diagnose und -Reparatur (CUPS; Arch, Debian, Fedora, openSUSE und Ableger)")
    p.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--lang", choices=sorted(i18n.LANGUAGES), help="Sprache für diesen Start (sonst: Einstellung bzw. Systemsprache)")
    p.add_argument("-p", "--queue", help="Warteschlange (Standard: Standarddrucker)")
    p.add_argument("-y", "--yes", action="store_true", help="Rückfragen mit Ja beantworten")
    p.add_argument("--dry-run", action="store_true", help="System-ändernde Befehle nur anzeigen")
    p.add_argument("--no-startup", action="store_true", help="keine Startprüfungen (avahi-Dienst) beim Öffnen")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("menu", help="interaktives Menü (Standard)")
    sub.add_parser("auto", help="Schnellcheck")
    g = sub.add_parser("diagnose", help="Vollständige Diagnose")
    g.add_argument("-t", "--tests", action="store_true", help="Testdrucke ohne Rückfrage")
    g.add_argument("-n", "--no-tests", action="store_true", help="keine Testdrucke")
    g.add_argument("-d", "--debug", action="store_true", help="CUPS-Debug-Log während der Testdrucke")
    f = sub.add_parser("filtertest", help="Filterkette ohne Papier testen")
    f.add_argument("-n", "--no-swap", action="store_true", help="keine Paketwechsel anbieten")
    m = sub.add_parser("matrix", help="A/B-Test mit älterer libcupsfilters (nur Arch/Manjaro)")
    m.add_argument("-l", "--lib", type=Path, help="bereits geladenes libcupsfilters-Paket")
    r = sub.add_parser("repair", help="Queue neu aufbauen (ipp-usb oder HPLIP)")
    r.add_argument("-m", "--mode", choices=["ippusb", "hplip"], default="ippusb")
    r.add_argument("-q", "--queue-name", default="Envy7640")
    r.add_argument("--model", default=repair.MODEL_RE, help="Regex für das Druckermodell (HPLIP-Suche)")
    r.add_argument("-n", "--no-test", action="store_true", help="keine Testdrucke")
    h = sub.add_parser("hold", help="Paket festhalten/freigeben (Arch: IgnorePkg; sonst apt-mark / versionlock / zypper addlock)")
    h.add_argument("-k", "--pkg", default="libcupsfilters")
    d = sub.add_parser("downgrade", help="ältere Paketversion wählen (Arch: Arch-Archiv; sonst Paketquellen)")
    d.add_argument("-k", "--pkg", default="libcupsfilters")
    st = sub.add_parser("settings", help="Einstellungen (avahi: Sitzung / dauerhaft)")
    st.add_argument("--avahi-session", choices=["on", "off"], help="avahi beim Start für die Sitzung starten")
    st.add_argument("--avahi-permanent", choices=["on", "off"], help="avahi dauerhaft (beim Systemstart) aktivieren")
    st.add_argument("--avahi-stop-on-exit", choices=["on", "off"],
                    help="avahi beim Beenden stoppen, wenn das Tool es gestartet hat")
    gu = sub.add_parser("gui", help="grafische Oberfläche (braucht tkinter; wird bei Bedarf installiert)")
    gu.add_argument("--install-launcher", action="store_true",
                    help="Eintrag im Anwendungsmenü anlegen (~/.local/share/applications)")
    sub.add_parser("deps", help="Abhängigkeiten prüfen und fehlende Pakete installieren (pacman, apt, dnf, zypper)")
    e = sub.add_parser("detect", help="Drucker erkennen und einrichten")
    e.add_argument("--list", action="store_true", help="nur auflisten")
    e.add_argument("--no-network", action="store_true", help="keine Netzwerksuche (avahi) durchführen")
    return p


def make_context(args: argparse.Namespace, tmp: Path) -> Context:
    shell = Shell(dry_run=args.dry_run)
    user = os.environ.get("SUDO_USER") or pwd.getpwuid(os.getuid()).pw_name
    home = Path(pwd.getpwnam(user).pw_dir)
    return Context(sh=shell, home=home, tmp=tmp, user=user, yes=args.yes,
                   dry_run=args.dry_run, queue=args.queue, startup=not args.no_startup)


def install_launcher(home: Path) -> Path:
    pkg_parent = Path(__file__).resolve().parent.parent
    target = home / ".local/share/applications/druck-werkzeug.desktop"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "[Desktop Entry]\nType=Application\nName=Druck-Werkzeug\n"
        "Comment=Druckprobleme diagnostizieren und beheben\n"
        f'Exec=env PYTHONPATH="{pkg_parent}" python3 -m druck gui\n'
        "Icon=printer\nTerminal=false\nCategories=System;Settings;HardwareSettings;\n")
    return target


def _start_gui(ctx: Context, args: argparse.Namespace) -> int:
    if args.install_launcher:
        print(f"Starter angelegt: {install_launcher(ctx.home)}")
        return 0
    if not deps.ensure_tkinter(ctx):                 # ohne tkinter gibt es kein Fenster: zuerst nachinstallieren
        return 1
    try:
        from . import gui
    except ImportError as e:
        ui.err(tr('tkinter fehlt ({e}). Installieren: Arch „tk“, Debian/Ubuntu „python3-tk“, '
            'Fedora „python3-tkinter“, openSUSE „python3-tk“ (oder `python druck-start.py '
            'deps`).', e=e))
        return 1
    return gui.run(ctx)


def _menu(ctx: Context) -> None:
    items = [
        ("1", "Schnellcheck (empfohlen): Filterkette prüfen, bei Fehlern eingrenzen"),
        ("2", "Vollständige Diagnose (Bericht nach ~/druck-diagnose-*.txt)"),
        ("3", "Filtertest ohne Papier (Kopien + Querformat)"),
        ("4", "Matrix-Test: ältere libcupsfilters prüfen / zurücksetzen"),
        ("5", "Reparatur: Queue neu aufbauen (ipp-usb oder HPLIP)"),
        ("6", "Paket festhalten / freigeben (libcupsfilters)"),
        ("7", "Downgrade: ältere Paketversion wählen"),
        ("8", "Drucker erkennen und einrichten"),
        ("9", "Grafische Oberfläche starten"),
        ("d", "Abhängigkeiten prüfen und fehlende Programme installieren"),
        ("s", "Einstellungen (avahi: Sitzung / dauerhaft)"),
        ("0", "Beenden"),
    ]
    while True:
        c = ui.menu("Druck-Werkzeug", items)
        if c in ("0", "q", "Q"):
            return
        if c == "1": auto.run(ctx)
        elif c == "2": diagnose.run(ctx)
        elif c == "3": filtertest.run(ctx)
        elif c == "4": matrix.run(ctx)
        elif c == "5":
            mode = "hplip" if ui.ask(" Modus: 1) ipp-usb (treiberlos)  2) HPLIP [1/2]:") == "2" else "ippusb"
            repair.run(ctx, mode)
        elif c == "6": hold.run(ctx)
        elif c == "7": downgrade.run(ctx)
        elif c == "8": detect.run(ctx)
        elif c in ("d", "D"): deps.manual_check(ctx)
        elif c in ("s", "S"): settings.run_console(ctx)
        elif c == "9":
            ns = argparse.Namespace(install_launcher=False)
            _start_gui(ctx, ns)
        else: print(" Ungültige Auswahl.")


def _install_signal_handlers() -> None:
    """Terminal schließen (SIGHUP) / kill (SIGTERM): sauber beenden, damit das Aufräumen
    (avahi stoppen) im finally-Block läuft."""
    def handler(signum, frame):
        raise SystemExit(128 + signum)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):        # z. B. nicht im Hauptthread
            pass


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="druck-"))
    ctx = make_context(args, tmp)
    i18n.set_language(args.lang or settings.get(ctx, "language") or i18n.detect())
    _install_signal_handlers()
    if ctx.sh.is_root:
        ui.warn("Als root gestartet – besser als normaler Benutzer (sudo wird bei Bedarf abgefragt).")
    try:
        cmd = args.cmd or "menu"
        if cmd == "menu":
            if ctx.startup:
                startup.run(ctx)
            _menu(ctx)
        elif cmd == "auto": auto.run(ctx)
        elif cmd == "diagnose": return diagnose.run(ctx)
        elif cmd == "filtertest": filtertest.run(ctx, swap=not args.no_swap)
        elif cmd == "matrix": matrix.run(ctx, args.lib)
        elif cmd == "repair":
            return repair.run(ctx, args.mode, args.queue_name, args.model, not args.no_test)
        elif cmd == "hold": hold.run(ctx, args.pkg)
        elif cmd == "downgrade": downgrade.run(ctx, args.pkg)
        elif cmd == "detect": detect.run(ctx, list_only=args.list, network=not args.no_network)
        elif cmd == "deps": return 0 if deps.manual_check(ctx) else 1
        elif cmd == "gui": return _start_gui(ctx, args)
        elif cmd == "settings":
            if args.avahi_session or args.avahi_permanent or args.avahi_stop_on_exit:
                cur = settings.current(ctx)
                settings.apply(ctx,
                               cur.avahi_session if not args.avahi_session else args.avahi_session == "on",
                               cur.avahi_permanent if not args.avahi_permanent else args.avahi_permanent == "on",
                               None if not args.avahi_stop_on_exit else args.avahi_stop_on_exit == "on")
            else:
                settings.run_console(ctx)
        return 0
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
        return 130
    finally:
        try:
            startup.shutdown(ctx)            # avahi wieder stoppen, falls vom Tool gestartet
        except Exception as e:               # Aufräumen darf das Beenden nie verhindern
            ui.warn(tr('Aufräumen fehlgeschlagen: {e}', e=e))
        ctx.sh.close()
        shutil.rmtree(tmp, ignore_errors=True)
