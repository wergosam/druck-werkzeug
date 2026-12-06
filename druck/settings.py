"""Einstellungen: kleine Konfigurationsdatei + dauerhafte avahi-Aktivierung.

Datei: ~/.config/druck/config.json
  avahi_session        true/false  avahi beim Start des Tools für die Sitzung starten (Standard: true)
  avahi_stop_on_exit   true/false  avahi beim Beenden stoppen, wenn das Tool es gestartet hat (Standard: true)
  hide_levels          [Namen]     Drucker, bei denen Tinten- und Papierstand nicht angezeigt werden (Standard: leer)

"Dauerhaft aktivieren" ist keine Datei-Einstellung, sondern der echte Systemzustand
(systemctl is-enabled) und wird beim Umschalten direkt am System geändert.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from . import ui
from .context import Context
from .i18n import tr

SERVICE = "avahi-daemon.service"
SOCKET = "avahi-daemon.socket"
DEFAULTS = {"avahi_session": True, "avahi_stop_on_exit": True, "deps_declined": [], "hide_levels": []}


# ---- Konfigurationsdatei -------------------------------------------------------------
def config_path(ctx: Context):
    return ctx.home / ".config/druck/config.json"


def load(ctx: Context) -> dict:
    try:
        cfg = json.loads(config_path(ctx).read_text())
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    if "avahi_session" not in cfg and cfg.get("avahi") == "never":   # Übernahme aus früherer Version
        cfg["avahi_session"] = False
    return cfg


def get(ctx: Context, key: str):
    return load(ctx).get(key, DEFAULTS.get(key))


def set_value(ctx: Context, key: str, value) -> None:
    cfg = load(ctx)
    cfg[key] = value
    cfg.pop("avahi", None)
    p = config_path(ctx)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cfg, indent=2) + "\n")
    except OSError as e:
        ui.warn(tr('Einstellung konnte nicht gespeichert werden ({p}): {e}', p=p, e=e))


# ---- avahi-Zustand ---------------------------------------------------------------------
@dataclass
class AvahiState:
    installed: bool
    active: bool
    socket_active: bool
    enabled: str              # Dienst: enabled | disabled | masked | static | …
    socket_enabled: str

    @property
    def usable(self) -> bool:
        # Bei aktivem Socket startet systemd den Daemon beim ersten Zugriff selbst.
        return self.active or self.socket_active

    @property
    def permanent(self) -> bool:
        return self.enabled == "enabled" or self.socket_enabled == "enabled"

    @property
    def masked(self) -> bool:
        return self.enabled == "masked"


def avahi_state(ctx: Context) -> AvahiState:
    sh = ctx.sh

    def val(*cmd: str) -> str:
        return sh.run(["systemctl", *cmd]).out.strip()

    return AvahiState(
        installed=SERVICE in sh.run(["systemctl", "list-unit-files", SERVICE]).out,
        active=val("is-active", SERVICE) == "active",
        socket_active=val("is-active", SOCKET) == "active",
        enabled=val("is-enabled", SERVICE) or "unbekannt",
        socket_enabled=val("is-enabled", SOCKET) or "unbekannt",
    )


def set_permanent(ctx: Context, enable: bool) -> bool:
    """avahi beim Systemstart aktivieren (und jetzt starten) bzw. die Autostart-Aktivierung entfernen."""
    st = avahi_state(ctx)
    if not st.installed:
        ui.err("avahi ist nicht installiert (Paket 'avahi').")
        return False
    if st.masked:
        ui.warn(tr('{SERVICE} ist maskiert. Zum Freigeben: sudo systemctl unmask {SERVICE}', SERVICE=SERVICE))
        return False
    if st.permanent == enable:
        ui.ok(tr("avahi ist bereits dauerhaft aktiviert.") if enable else tr("avahi ist bereits nicht dauerhaft aktiviert."))
        return True
    if not ctx.sh.ensure_sudo(True):
        return False
    if enable:
        cmd = ["systemctl", "enable", "--now", SERVICE]
    else:                                   # läuft in dieser Sitzung weiter, startet aber nicht mehr automatisch
        cmd = ["systemctl", "disable", SERVICE, SOCKET]
    r = ctx.sh.run(cmd, sudo=True, mutating=True)
    if not r.ok:
        ui.err(tr('{v1} fehlgeschlagen: {v2}', v1=' '.join(cmd), v2=r.err.strip()))
        return False
    if ctx.dry_run:
        return True
    after = avahi_state(ctx)
    if enable and not (after.permanent and after.usable):
        ui.err("avahi konnte nicht dauerhaft aktiviert werden. Details: journalctl -u avahi-daemon -n 30")
        return False
    if not enable and after.permanent:
        ui.err("avahi ist weiterhin dauerhaft aktiviert (Fehler beim Deaktivieren?).")
        return False
    ui.ok(tr("avahi startet künftig automatisch beim Systemstart.") if enable else
          tr("avahi startet nicht mehr automatisch (läuft in dieser Sitzung noch bis zum Neustart)."))
    return True


@dataclass
class Current:
    avahi_session: bool
    avahi_permanent: bool
    avahi_available: bool       # installiert und nicht maskiert
    avahi_stop_on_exit: bool = True


def current(ctx: Context) -> Current:
    st = avahi_state(ctx)
    return Current(bool(get(ctx, "avahi_session")), st.permanent, st.installed and not st.masked,
                   bool(get(ctx, "avahi_stop_on_exit")))


def apply(ctx: Context, avahi_session: bool, avahi_permanent: bool,
          avahi_stop_on_exit: bool | None = None) -> None:
    """Gewünschten Zustand herstellen (nur das ändern, was sich unterscheidet)."""
    cur = current(ctx)
    changed = False
    if avahi_stop_on_exit is not None and avahi_stop_on_exit != cur.avahi_stop_on_exit:
        set_value(ctx, "avahi_stop_on_exit", avahi_stop_on_exit)
        ui.ok(tr("Einstellung gespeichert: avahi beim Beenden stoppen (wenn vom Tool gestartet).") if avahi_stop_on_exit
              else tr("Einstellung gespeichert: avahi beim Beenden weiterlaufen lassen."))
        changed = True
    if avahi_session != cur.avahi_session:
        changed = True
        set_value(ctx, "avahi_session", avahi_session)
        ui.ok(tr("Einstellung gespeichert: avahi beim Start für die Sitzung starten.") if avahi_session
              else tr("Einstellung gespeichert: avahi beim Start nicht automatisch starten."))
    if avahi_permanent != cur.avahi_permanent:
        changed = True
        set_permanent(ctx, avahi_permanent)
    if not changed:
        ui.info("Keine Änderung.")


# ---- Konsole ------------------------------------------------------------------------------
def run_console(ctx: Context) -> None:
    while True:
        cur = current(ctx)
        onoff = lambda b: "AN" if b else "AUS"
        ui.sec("Einstellungen")
        opts = [tr('avahi beim Start des Tools für die Sitzung starten: {v1}  → umschalten', v1=onoff(cur.avahi_session)),
                f"avahi dauerhaft aktivieren (beim Systemstart): {onoff(cur.avahi_permanent)}  → umschalten"
                + ("" if cur.avahi_available else "   [avahi nicht installiert/maskiert]"),
                tr('avahi beim Beenden stoppen, wenn vom Tool gestartet: {v1}  → umschalten', v1=onoff(cur.avahi_stop_on_exit))]
        i = ui.choose("Was soll geändert werden?", opts)
        if i is None:
            return
        if i == 0:
            apply(ctx, not cur.avahi_session, cur.avahi_permanent)
        elif i == 1:
            apply(ctx, cur.avahi_session, not cur.avahi_permanent)
        else:
            apply(ctx, cur.avahi_session, cur.avahi_permanent, not cur.avahi_stop_on_exit)
