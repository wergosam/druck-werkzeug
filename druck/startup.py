"""Startprüfungen: fehlende Programme anbieten (deps) und avahi-daemon (Netzwerksuche) für diese Sitzung starten.

Läuft beim Öffnen von Menü und GUI (abschaltbar: --no-startup oder Einstellung
'avahi_session' aus) und wird von `detect` genutzt. Gestartet wird nur per
`systemctl start` – ohne Autostart. Dauerhaft aktivieren geht in den Einstellungen.
"""
from __future__ import annotations

from . import deps, settings, ui
from .context import Context
from .settings import SERVICE, avahi_state
from .i18n import tr


def _start(ctx: Context) -> bool:
    if not ctx.sh.ensure_sudo(True):
        ui.warn("Ohne sudo kann avahi-daemon nicht gestartet werden – Netzwerksuche eingeschränkt.")
        return False
    r = ctx.sh.run(["systemctl", "start", SERVICE], sudo=True, mutating=True)
    if not r.ok:
        ui.err(tr('systemctl start {SERVICE} fehlgeschlagen: {v1}', SERVICE=SERVICE, v1=r.err.strip()))
        return False
    if ctx.dry_run:
        ctx.avahi_started = True
        return True
    if avahi_state(ctx).usable:
        ctx.avahi_started = True             # merken: beim Beenden wieder stoppen
        ui.ok(tr('{SERVICE} läuft (nur diese Sitzung; dauerhaft: Einstellungen).', SERVICE=SERVICE))
        return True
    ui.err(tr('{SERVICE} konnte nicht gestartet werden. Details: journalctl -u avahi-daemon '
        '-n 30', SERVICE=SERVICE))
    return False


def run(ctx: Context) -> None:
    """Startprüfung: fehlende Programme anbieten, dann avahi für die Sitzung starten, falls nicht aktiv."""
    deps.startup_check(ctx)
    if not settings.get(ctx, "avahi_session"):
        return
    st = avahi_state(ctx)
    if not st.installed or st.usable:
        return                               # nichts zu tun (Installation bietet `detect` an)
    if st.masked:
        ui.warn(tr('{SERVICE} ist maskiert. Zum Freigeben: sudo systemctl unmask {SERVICE}', SERVICE=SERVICE))
        return
    ui.info(tr('{SERVICE} ist nicht aktiv (autostart={v1}) – wird für diese Sitzung gestartet.', SERVICE=SERVICE, v1=st.enabled))
    _start(ctx)


def ensure_running(ctx: Context, ask: bool = True) -> bool:
    """Für `detect`: läuft avahi? Sonst (mit Rückfrage) für die Sitzung starten."""
    st = avahi_state(ctx)
    if not st.installed:
        return False
    if st.usable:
        return True
    if st.masked:
        ui.warn(tr('{SERVICE} ist maskiert. Zum Freigeben: sudo systemctl unmask {SERVICE}', SERVICE=SERVICE))
        return False
    ui.warn(tr('{SERVICE} ist nicht aktiv – ohne ihn findet die Netzwerksuche keine Drucker.', SERVICE=SERVICE))
    if not ask or not ctx.confirm("avahi-daemon für diese Sitzung starten (systemctl start)?"):
        return False
    return _start(ctx)


def shutdown(ctx: Context) -> None:
    """Beim Beenden: avahi stoppen – aber nur, wenn dieses Tool den Dienst selbst gestartet hat
    und er nicht dauerhaft aktiviert ist bzw. nicht über den Socket von anderen genutzt wird."""
    if not ctx.avahi_started:
        return
    ctx.avahi_started = False
    if not settings.get(ctx, "avahi_stop_on_exit"):
        return
    st = avahi_state(ctx)
    if not st.active:
        return                               # läuft nicht mehr (z. B. von Hand gestoppt)
    if st.permanent:
        ui.info(tr('{SERVICE} ist dauerhaft aktiviert – bleibt an.', SERVICE=SERVICE))
        return
    if st.socket_active:
        ui.info(tr('{SERVICE} wird über den Socket genutzt – bleibt an.', SERVICE=SERVICE))
        return
    ui.info(tr('{SERVICE} wird beendet (vom Tool für diese Sitzung gestartet) …', SERVICE=SERVICE))
    r = ctx.sh.run(["systemctl", "stop", SERVICE], sudo=True, mutating=True)
    if r.ok:
        ui.ok(tr('{SERVICE} gestoppt.', SERVICE=SERVICE))
    else:
        ui.warn(tr('{SERVICE} konnte nicht gestoppt werden ({v1}). Von Hand: sudo systemctl stop '
            '{SERVICE}', SERVICE=SERVICE, v1=r.err.strip()))
