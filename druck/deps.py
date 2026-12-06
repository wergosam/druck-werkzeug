"""Abhängigkeiten: prüfen, ob die benötigten Programme da sind, und fehlende nach Rückfrage installieren.

- Beim Start (GUI und Menü) werden fehlende Programme gemeldet; auf Arch-, Debian-, Fedora- und openSUSE-Systemen
  wird die Installation mit dem jeweiligen Paketmanager angeboten (pacman, apt, dnf, zypper) – nie ungefragt.
- Paketnamen unterscheiden sich je Distribution (distro.PKGMAP); installiert wird nur, was die Paketquellen kennen.
- Pflichtpakete werden bei jedem Start erneut angeboten, optionale nur einmal (Ablehnung wird gemerkt;
  über „Pakete → Abhängigkeiten prüfen …“ bzw. `druck deps` lässt sich alles jederzeit nachholen).
- Sonderfall tkinter: ohne tkinter startet keine Oberfläche, deshalb kümmert sich `ensure_tkinter`
  schon vor dem Fenster darum (Konsole).
- Unter Arch bewusst kein `pacman -Sy` (Teil-Update); unter Debian wird bei Bedarf `apt-get update` ausgeführt.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass

from . import distro, settings, ui
from .context import Context
from .i18n import tr


@dataclass(frozen=True)
class Dep:
    package: str                        # Arch-Paketname
    purpose: str                        # wofür (in Alltagssprache)
    required: bool = False
    commands: tuple[str, ...] = ()      # alle müssen im PATH liegen …
    python_module: str = ""             # … oder dieses Python-Modul muss importierbar sein …
    # … oder (wenn beides leer) das Paket muss laut `pacman -Q` installiert sein


DEPS: tuple[Dep, ...] = (
    Dep("tk", "grafische Oberfläche (Python-tkinter)", required=True, python_module="tkinter"),
    Dep("cups", "Druckdienst und Druckbefehle (lpstat, lpadmin, ipptool …)", required=True,
        commands=("lpstat", "lpadmin", "ipptool")),
    Dep("cups-filters", "Filtertest (cupsfilter)", commands=("cupsfilter",)),
    Dep("poppler", "Auswertung des Filtertests (pdftoppm, pdfinfo)", commands=("pdftoppm", "pdfinfo")),
    Dep("avahi", "Netzwerksuche nach Druckern (avahi-browse)", commands=("avahi-browse",)),
    Dep("nss-mdns", "Netzwerknamen wie „drucker.local“ auflösen"),
    Dep("ipp-usb", "USB-Drucker treiberlos nutzen", commands=("ipp-usb",)),
    Dep("usbutils", "USB-Drucker erkennen (lsusb)", commands=("lsusb",)),
)


def _has_module(name: str) -> bool:
    try:
        importlib.import_module(name)
        return True
    except ImportError:                 # z. B. „libtk8.6.so nicht gefunden“
        return False


def pm_of(ctx: Context) -> distro.PackageManager:
    return distro.get_pm(ctx)


def can_install(ctx: Context) -> bool:
    """Kennen wir den Paketmanager, und ist das System nicht „unveränderlich“?"""
    return distro.can_install(ctx)


def names_for(ctx: Context, d: Dep) -> list[str]:
    """Paketnamen dieser Abhängigkeit auf der erkannten Distribution."""
    return distro.pkgs_for(pm_of(ctx).family, d.package)


def present(ctx: Context, d: Dep) -> bool:
    if d.python_module:
        return _has_module(d.python_module)
    if d.commands:
        return all(ctx.sh.have(c) for c in d.commands)
    pm = pm_of(ctx)
    if pm.family == distro.UNKNOWN:
        return True                                                           # ohne Paketmanager nicht prüfbar
    return bool(pm.installed_any(names_for(ctx, d)))


def missing(ctx: Context) -> list[Dep]:
    return [d for d in DEPS if not present(ctx, d)]


def describe(deps: list[Dep], ctx: Context | None = None) -> str:
    """Aufzählung mit Zweck; mit `ctx` stehen die Paketnamen der erkannten Distribution da (sonst die Kurznamen)."""
    def label(d: Dep) -> str:
        if ctx is None:
            return d.package
        names = names_for(ctx, d)
        return d.package if names == [d.package] else f"{d.package} ({', '.join(names)})"
    return "\n".join(f"• {label(d)} – {d.purpose}" + (" (nötig)" if d.required else "") for d in deps)


def _declined(ctx: Context) -> set[str]:
    v = settings.get(ctx, "deps_declined")
    return set(v) if isinstance(v, list) else set()


def plan_install(ctx: Context, deps: list[Dep]) -> tuple[list[str], list[str]]:
    """(zu installierende Pakete, nicht in den Paketquellen gefundene) für die erkannte Distribution."""
    pm = pm_of(ctx)
    todo: list[str] = []
    unknown: list[str] = []
    for d in deps:
        names = names_for(ctx, d)
        if pm.installed_any(names) and not d.python_module and not d.commands:
            continue                                                          # Paket schon da
        for n in names:
            if pm.installed(n):
                continue
            (todo if pm.available(n) else unknown).append(n)
    return list(dict.fromkeys(todo)), list(dict.fromkeys(unknown))


def install(ctx: Context, deps: list[Dep]) -> bool:
    """Fehlende Pakete installieren (mit sudo) und danach prüfen."""
    if not deps:
        return True
    if not can_install(ctx):
        ui.err(tr("Auf diesem System kann das Programm keine Pakete installieren: unveränderliches System (bitte mit dem System-eigenen Werkzeug, z. B. rpm-ostree, installieren).")
               if pm_of(ctx).distro.immutable
               else tr("Auf diesem System kann das Programm keine Pakete installieren: Paketmanager unbekannt."))
        return False
    pm = pm_of(ctx)
    pkgs, unknown = plan_install(ctx, deps)
    if unknown:
        ui.warn(tr("In den Paketquellen nicht gefunden (übersprungen): {names}", names=", ".join(unknown)))
    if not pkgs:
        ui.err(tr("Es gibt nichts Installierbares für: {names}. Bitte Paketquellen prüfen (z. B. Paketlisten aktualisieren).",
                  names=", ".join(d.package for d in deps)))
        return False
    ui.info(tr("Installiere: {names}", names=", ".join(pkgs)))
    if not pm.install(pkgs):
        ui.err(tr("Installation fehlgeschlagen. Falls Pakete nicht gefunden wurden, sind die Paketlisten vermutlich veraltet: bitte das System aktualisieren (sudo pacman -Syu) und es erneut versuchen.")
               if pm.family == distro.ARCH
               else tr("Installation fehlgeschlagen. Falls Pakete nicht gefunden wurden, sind die Paketlisten vermutlich veraltet: bitte die Paketlisten aktualisieren."))
        return False
    if ctx.dry_run:
        ui.ok("Trockenlauf: nichts wurde wirklich installiert")
        return True
    importlib.invalidate_caches()
    still = [d for d in deps if not present(ctx, d)]
    if still:
        ui.warn(tr("Noch nicht verfügbar: {names} (evtl. Programm neu starten).", names=", ".join(d.package for d in still)))
        return False
    ui.ok(tr("Installiert: {names}", names=", ".join(pkgs)))
    return True


def _question(ctx: Context, deps: list[Dep]) -> str:
    pm = pm_of(ctx)
    names = [n for d in deps for n in names_for(ctx, d)]
    todo = [n for n in names if not pm.installed(n)] or names          # Bereits Installiertes nicht mit aufführen
    names = todo
    return ("Für alle Funktionen fehlen Programme:\n\n" + describe(deps, ctx) + "\n\n"
            "Jetzt installieren? (" + pm_of(ctx).install_hint(list(dict.fromkeys(names))) + ")")


def _no_install_hint(ctx: Context) -> str:
    pm = pm_of(ctx)
    if pm.family != distro.UNKNOWN and pm.distro.immutable:
        return ("Dies ist ein unveränderliches System: Das Programm installiert hier nichts selbst. "
                "Bitte die Pakete mit dem System-eigenen Werkzeug nachinstallieren (z. B. rpm-ostree, "
                "transactional-update oder in einem Container).")
    return ("Diese Distribution kennt das Programm nicht (unterstützt: Arch, Debian, Fedora, openSUSE und "
            "Ableger). Bitte die Programme mit dem Paketmanager Ihrer Distribution nachinstallieren.")


def startup_check(ctx: Context) -> None:
    """Beim Start: Fehlendes melden und Installation anbieten (optionale Pakete nur einmal)."""
    miss = missing(ctx)
    if not miss:
        return
    ask = [d for d in miss if d.required or d.package not in _declined(ctx)]
    if not ask:
        return
    ui.warn(tr("Es fehlen Programme:\n{liste}", liste=describe(ask, ctx)))
    if not can_install(ctx):
        ui.info(_no_install_hint(ctx))
        return
    if ctx.confirm(_question(ctx, ask)):
        install(ctx, ask)
        return
    optional = {d.package for d in ask if not d.required}
    if optional:                                       # nicht bei jedem Start erneut fragen
        settings.set_value(ctx, "deps_declined", sorted(_declined(ctx) | optional))
        ui.info("Verstanden. Nachholen: „Pakete → Abhängigkeiten prüfen …“ bzw. `druck deps`.")


def manual_check(ctx: Context) -> bool:
    """Alle Abhängigkeiten anzeigen (✓/✗) und fehlende auf Wunsch installieren. True = alles vorhanden."""
    ui.sec("Abhängigkeiten")
    pm = pm_of(ctx)
    ui.info(tr("System: {label}", label=pm.distro.label)
            + (tr(" – Paketmanager: {tool}", tool=pm.tool) if pm.family != distro.UNKNOWN else ""))
    for d in DEPS:
        if not (d.python_module or d.commands) and pm.family == distro.UNKNOWN:
            ui.info(tr('{v1:<13} {v2}  – nicht prüfbar (kein Paketmanager erkannt)', v1=d.package, v2=d.purpose))
            continue
        ok = present(ctx, d)
        (ui.ok if ok else ui.warn)(f"{d.package:<13} {tr(d.purpose)}" + ("" if ok else tr("  – FEHLT")))
    miss = missing(ctx)
    if not miss:
        ui.ok("Alles vorhanden.")
        return True
    if not can_install(ctx):
        ui.info(_no_install_hint(ctx))
        return False
    if not ctx.confirm(_question(ctx, miss)):
        return False
    ok = install(ctx, miss)
    if ok and not ctx.dry_run:                        # früher Abgelehntes ist damit erledigt
        settings.set_value(ctx, "deps_declined", sorted(_declined(ctx) - {d.package for d in miss}))
    return ok


def ensure_tkinter(ctx: Context) -> bool:
    """Vor dem Öffnen der Oberfläche (Konsole): tkinter vorhanden? Sonst Installation anbieten."""
    if _has_module("tkinter"):
        return True
    tk = next(d for d in DEPS if d.package == "tk")
    ui.warn(tr('Die grafische Oberfläche braucht tkinter (Paket „{v1}“) – das fehlt.', v1=', '.join(names_for(ctx, tk))))
    if not can_install(ctx):
        ui.err(_no_install_hint(ctx))
        return False
    pm = pm_of(ctx)
    if not ctx.confirm(tr('Paket jetzt installieren ({v1})?', v1=pm.install_hint(names_for(ctx, tk)))):
        return False
    pkgs, unknown = plan_install(ctx, [tk])
    if not pkgs:
        ui.err(tr("Das Paket wurde in den Paketquellen nicht gefunden: {names}", names=", ".join(unknown or names_for(ctx, tk))))
        return False
    if not pm.install(pkgs):
        ui.err("Installation fehlgeschlagen (veraltete Paketlisten? Bitte Paketlisten aktualisieren).")
        return False
    if ctx.dry_run:
        return False
    importlib.invalidate_caches()
    if _has_module("tkinter"):
        return True
    ui.warn("Das Paket ist installiert, tkinter lässt sich aber in diesem Lauf noch nicht laden. "
            "Bitte das Programm einmal neu starten.")
    return False
