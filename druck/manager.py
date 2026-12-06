"""Drucker- und Auftragsverwaltung: Zustand aus CUPS lesen, Aktionen ausführen.

Dieses Modul kennt keine Oberfläche. Es liefert Datenobjekte (Printer, Job, Snapshot) und kurze
Aktionsfunktionen. Die GUI zeigt sie in den Reitern „Drucker“ und „Aufträge“ an.

Gelesen wird mit `lpstat -l -t` (eine einzige Abfrage für Drucker, Anschluss, Standarddrucker und
Aufträge). Dokumentnamen und genaue Auftragszustände holt `ipptool` (falls vorhanden) dazu.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from dataclasses import dataclass, field

from . import distro, testpdf, ui
from .context import Context
from .sh import Result
from .i18n import tr, trc

# ---------------------------------------------------------------- Datenobjekte


@dataclass
class Printer:
    name: str
    state: str = "unknown"          # idle | printing | paused | unknown
    reason: str = ""                # Grund der Pause, falls CUPS einen nennt
    accepting: bool = True          # nimmt neue Aufträge an?
    uri: str = ""                   # Geräteadresse (usb://…, ipp://…)
    description: str = ""
    location: str = ""
    alerts: str = ""
    is_default: bool = False
    jobs: int = 0


@dataclass
class Job:
    ref: str                        # z. B. "Envy7640-12" (so spricht CUPS den Auftrag an)
    printer: str
    number: int
    user: str = ""
    size: int = 0                   # Bytes (wie von lpstat gemeldet)
    when: str = ""                  # Rohtext von lpstat
    title: str = ""                 # Dokumentname (nur wenn sichtbar)
    state: str = "queued"           # queued | held | printing | stopped
    alerts: str = ""


@dataclass
class Marker:
    """Ein Verbrauchsmaterial: Tintenpatrone, Toner, Resttintenbehälter …"""
    name: str
    level: int                      # 0–100; negativ = unbekannt
    color: str = ""                 # „#rrggbb“ oder leer
    kind: str = ""                  # z. B. ink-cartridge, toner, waste-ink


@dataclass
class Details:
    """Füllstände und Hinweise des Druckers (per IPP gelesen)."""
    markers: list[Marker] = field(default_factory=list)
    reasons: list[tuple[str, str]] = field(default_factory=list)   # (info|warn|err, Klartext)
    model: str = ""
    error: str = ""
    levels_hidden: bool = False      # Füllstände/Papierhinweise für diesen Drucker bewusst ausgeblendet


@dataclass
class Option:
    key: str                        # z. B. „Duplex“
    label: str                      # Klartext, z. B. „Beidseitig drucken“
    choices: list[tuple[str, str]]  # (Wert für CUPS, Anzeigetext)
    current: str = ""               # aktueller Wert (leer = unbekannt)


@dataclass
class Snapshot:
    printers: list[Printer] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)
    default: str = ""
    error: str = ""                 # nicht leer: CUPS nicht erreichbar o. ä.
    stamp: float = 0.0
    autostart: str = ""             # enabled | disabled | "" (unbekannt) – startet CUPS beim Systemstart?


# ---------------------------------------------------------------- lpstat lesen

_PRINTER_KEYS = {
    "Form mounted", "Content types", "Printer types", "Description", "Alerts", "Location",
    "Connection", "Interface", "On fault", "After fault", "Users allowed", "Forms allowed",
    "Banner required", "Charset sets", "Default pitch", "Default page size",
    "Default port settings",
}
_RE_PRINTER = re.compile(r"^printer (\S+) (.*)$")
_RE_ACCEPT = re.compile(r"^(\S+) (not )?accepting requests since (.*?)\s*-?\s*$")
_RE_DEVICE = re.compile(r"^device for ([^:]+):\s*(.*)$")
_RE_DEFAULT = re.compile(r"^system default destination:\s*(\S+)")
_RE_JOB = re.compile(r"^(?P<printer>\S+)-(?P<num>\d+)\s+(?P<user>\S+)\s+(?P<size>\d+)\s+(?P<when>.+?)\s*$")
_RE_ATTR = re.compile(r"^\t([A-Za-z][A-Za-z ]*):\s*(.*)$")


def parse_status(text: str) -> Snapshot:
    """Ausgabe von `lpstat -l -t` (mit LC_ALL=C) in einen Snapshot umwandeln."""
    printers: dict[str, Printer] = {}
    jobs: list[Job] = []
    default = ""
    cur: Printer | Job | None = None
    first_tab_line = False

    def printer(name: str) -> Printer:
        return printers.setdefault(name, Printer(name))

    for raw in text.splitlines():
        if not raw.strip():
            continue
        if raw.startswith("\t"):
            if cur is None:
                continue
            m = _RE_ATTR.match(raw)
            key = m[1] if m else ""
            if isinstance(cur, Printer):
                if first_tab_line and cur.state == "paused" and key not in _PRINTER_KEYS:
                    cur.reason = raw.strip()          # Pausengrund steht in der ersten Zeile
                elif m:
                    val = m[2].strip()
                    if key == "Description":
                        cur.description = val
                    elif key == "Location":
                        cur.location = val
                    elif key == "Alerts":
                        cur.alerts = "" if val in ("none", "") else val
            elif isinstance(cur, Job) and m:
                if key == "Alerts":
                    cur.alerts = "" if m[2].strip() in ("none", "") else m[2].strip()
                    if "hold" in cur.alerts:
                        cur.state = "held"
            first_tab_line = False
            continue
        first_tab_line = False
        cur = None
        if (m := _RE_DEFAULT.match(raw)):
            default = m[1]
        elif (m := _RE_DEVICE.match(raw)):
            printer(m[1]).uri = m[2].strip()
        elif (m := _RE_ACCEPT.match(raw)):
            printer(m[1]).accepting = m[2] is None
        elif (m := _RE_PRINTER.match(raw)):
            p = printer(m[1])
            rest = m[2]
            if rest.startswith("is idle"):
                p.state = "idle"
            elif rest.startswith("now printing"):
                p.state = "printing"
            elif rest.startswith("disabled"):
                p.state = "paused"
            else:
                p.state = "unknown"
            cur, first_tab_line = p, True
        elif (m := _RE_JOB.match(raw)):
            j = Job(ref=f"{m['printer']}-{m['num']}", printer=m["printer"], number=int(m["num"]),
                    user=m["user"], size=int(m["size"]), when=m["when"])
            jobs.append(j)
            cur = j
    for p in printers.values():
        p.is_default = p.name == default
        p.jobs = sum(1 for j in jobs if j.printer == p.name)
    return Snapshot(printers=sorted(printers.values(), key=lambda p: p.name.lower()),
                    jobs=jobs, default=default)


_IPP_JOB_STATE = {"pending": "queued", "pending-held": "held", "processing": "printing",
                  "processing-stopped": "stopped", "stopped": "stopped"}
_RE_IPP = re.compile(r"^\s*([a-z0-9-]+) \([^)]*\) = (.*)$")

_GET_JOBS_TEST = """{
\tNAME "Get-Jobs"
\tOPERATION Get-Jobs
\tGROUP operation-attributes-tag
\tATTR charset attributes-charset utf-8
\tATTR language attributes-natural-language en
\tATTR uri printer-uri $uri
\tATTR name requesting-user-name %(user)s
\tATTR keyword which-jobs not-completed
\tATTR keyword requested-attributes job-id,job-name,job-state,job-printer-uri
}
"""


def parse_ipp_jobs(text: str) -> dict[tuple[str, int], tuple[str, str]]:
    """ipptool-Ausgabe -> {(Druckername, Nr): (Dokumentname, Zustand)}."""
    out: dict[tuple[str, int], tuple[str, str]] = {}
    for block in text.split("-- separator --"):
        a: dict[str, str] = {}
        for line in block.splitlines():
            m = _RE_IPP.match(line)
            if m:
                a[m[1]] = m[2].strip()
        uri, num = a.get("job-printer-uri", ""), a.get("job-id", "")
        if uri and num.isdigit():
            out[(uri.rstrip("/").rsplit("/", 1)[-1], int(num))] = (
                a.get("job-name", ""), _IPP_JOB_STATE.get(a.get("job-state", ""), ""))
    return out


def _enrich_jobs(ctx: Context, snap: Snapshot) -> None:
    """Dokumentnamen und genaue Zustände über IPP ergänzen (best effort)."""
    if not snap.jobs or not ctx.sh.have("ipptool"):
        return
    try:
        test = ctx.workdir("manager") / "get-jobs.test"
        test.write_text(_GET_JOBS_TEST % {"user": ctx.user})
    except OSError:
        return
    r = ctx.sh.run(["ipptool", "-tv", "ipp://localhost/", test], timeout=10)
    if not r.ok:
        return
    info = parse_ipp_jobs(r.out)
    for j in snap.jobs:
        hit = info.get((j.printer, j.number))
        if hit:
            j.title = hit[0] or j.title
            j.state = hit[1] or j.state


def snapshot(ctx: Context) -> Snapshot:
    """Aktuellen Zustand von Druckern und Aufträgen lesen. Kein Wurf bei Fehlern."""
    r = ctx.sh.run(["lpstat", "-l", "-t"], timeout=10)
    if r.rc == 127:
        return Snapshot(error="Das Programm „lpstat“ fehlt. Bitte das Paket „cups“ installieren.",
                        stamp=time.time())
    if not r.ok and not r.out.strip():
        why = (r.err or "").strip().splitlines()
        return Snapshot(error="Der Druckdienst CUPS ist nicht erreichbar"
                              + (f" ({why[0]})" if why else "") + ".", stamp=time.time())
    if re.search(r"^scheduler is not running", r.out, re.M):     # lpstat meldet das mit Rückgabewert 0
        return Snapshot(error="Der Druckdienst CUPS läuft nicht.", stamp=time.time())
    snap = parse_status(r.out)
    _enrich_jobs(ctx, snap)
    snap.stamp = time.time()
    return snap


# ---------------------------------------------------------------- Anzeigetexte


def printer_status_text(p: Printer) -> str:
    base = tr({"idle": "Bereit", "printing": "Druckt gerade", "paused": "Pausiert"}.get(p.state, "Unbekannt"))
    if p.state == "paused" and p.reason and p.reason.lower() != "paused":
        base += f" ({p.reason})"
    if not p.accepting:
        base += tr(" · nimmt keine Aufträge an")
    return base


def connection_text(uri: str) -> str:
    u = uri.strip().lower()
    if not u:
        return "–"
    if u.startswith("usb:"):
        return "USB"
    if re.match(r"^(ipp|ipps|http|https)://(localhost|127\.0\.0\.1|\[::1\]):60\d{3}(/|$)", u):
        return "USB (ipp-usb)"
    if u.startswith("cups-pdf:") or "pdf" in u.split("://")[0]:
        return "PDF-Datei"
    if u.startswith("file:"):
        return "Datei"
    if re.match(r"^(ipp|ipps|http|https|dnssd|socket|lpd|smb|mdns)", u):
        return "Netzwerk"
    return u.split(":")[0]


def printer_info_text(p: Printer) -> str:
    parts = [x for x in (p.description if p.description != p.name else "", p.location) if x]
    return " · ".join(parts)


def format_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB".replace(".", ",")
    return f"{n / 1024 / 1024:.1f} MB".replace(".", ",")


def format_when(raw: str) -> str:
    """„Sat Nov 28 09:46:17 2026“ -> „28.11. 09:46“ (Rohtext, wenn nicht lesbar)."""
    try:
        t = time.strptime(raw.strip(), "%a %b %d %H:%M:%S %Y")
        return time.strftime("%d.%m. %H:%M", t)
    except ValueError:
        return raw


def job_status_text(j: Job, printers: list[Printer]) -> str:
    base = tr({"queued": "Wartet", "printing": "Druckt", "held": "Angehalten",
               "stopped": "Gestoppt"}.get(j.state, "Wartet"))
    if j.state == "queued":
        p = next((x for x in printers if x.name == j.printer), None)
        if p is not None and p.state == "paused":
            return tr("Wartet (Drucker pausiert)")
    return base


# ---------------------------------------------------------------- Aktionen

_NEEDS_ADMIN = re.compile(r"forbidden|unauthori[sz]ed|not authori[sz]ed|permission|denied|"
                          r"operation not permitted|authentication", re.I)


def _admin(ctx: Context, cmd: list[str]) -> Result:
    """Erst ohne, bei fehlenden Rechten mit sudo. Im Trockenlauf wird nur angezeigt."""
    r = ctx.sh.run(cmd, mutating=True, timeout=30)
    if r.ok or ctx.sh.dry_run or ctx.sh.is_root:
        return r
    if _NEEDS_ADMIN.search(r.err + r.out):
        ui.info("Dafür sind Administratorrechte nötig – frage sudo …")
        if ctx.sh.ensure_sudo(required=False):
            return ctx.sh.run(cmd, sudo=True, mutating=True, timeout=30)
        return Result(1, r.out, "Administratorrechte (sudo) nicht verfügbar oder abgelehnt.")
    return r


def _report(ctx: Context, r: Result, done: str) -> bool:
    if ctx.sh.dry_run:
        ui.ok(tr('Trockenlauf: {done} (nichts wurde wirklich geändert)', done=done))
        return True
    if r.ok:
        ui.ok(done)
        return True
    msg = (r.err or r.out).strip().splitlines()
    ui.err(tr("Fehlgeschlagen: {msg}", msg=msg[-1]) if msg else tr("Fehlgeschlagen."))
    return False


def set_default(ctx: Context, name: str) -> bool:
    r = ctx.sh.run(["lpoptions", "-d", name], mutating=True, timeout=15)
    return _report(ctx, r, tr('„{name}“ ist jetzt Ihr Standarddrucker', name=name))


def set_enabled(ctx: Context, name: str, enabled: bool) -> bool:
    cmd = ["cupsenable" if enabled else "cupsdisable", name]
    r = _admin(ctx, cmd)
    return _report(ctx, r, tr('„{name}“ wurde fortgesetzt', name=name) if enabled else tr('„{name}“ wurde pausiert', name=name))


def delete_printer(ctx: Context, name: str) -> bool:
    r = _admin(ctx, ["lpadmin", "-x", name])
    return _report(ctx, r, tr('Drucker „{name}“ wurde gelöscht', name=name))


def print_testpage(ctx: Context, name: str) -> bool:
    quer, hoch = testpdf.make_test_pdfs(ctx.workdir("manager"))
    r = ctx.sh.run(["lp", "-d", name, "-t", "Druck-Werkzeug Testseite", hoch],
                   mutating=True, timeout=30)
    return _report(ctx, r, f"Testseite an „{name}“ gesendet")


def cancel_job(ctx: Context, ref: str) -> bool:
    r = _admin(ctx, ["cancel", ref])
    return _report(ctx, r, tr('Auftrag {ref} abgebrochen', ref=ref))


def cancel_all(ctx: Context, printers: list[str]) -> bool:
    ok = True
    for name in printers:
        r = _admin(ctx, ["cancel", "-a", name])
        ok &= _report(ctx, r, tr('Alle Aufträge von „{name}“ abgebrochen', name=name))
    return ok


def hold_job(ctx: Context, ref: str, hold: bool) -> bool:
    r = _admin(ctx, ["lp", "-i", ref, "-H", "hold" if hold else "resume"])
    return _report(ctx, r, tr('Auftrag {ref} angehalten', ref=ref) if hold else tr('Auftrag {ref} fortgesetzt', ref=ref))


# ---------------------------------------------------------------- Füllstände & Hinweise (IPP)

_GET_PRINTER_TEST = """{
\tNAME "Get-Printer-Attributes"
\tOPERATION Get-Printer-Attributes
\tGROUP operation-attributes-tag
\tATTR charset attributes-charset utf-8
\tATTR language attributes-natural-language en
\tATTR uri printer-uri $uri
\tATTR name requesting-user-name %(user)s
\tATTR keyword requested-attributes marker-colors,marker-levels,marker-names,marker-types,printer-state,printer-state-reasons,printer-make-and-model
}
"""

_REASONS = {
    "media-empty": "Papier ist leer – bitte Papier nachlegen",
    "media-needed": "Papier wird benötigt – bitte nachlegen",
    "media-low": "Papier geht zur Neige",
    "media-jam": "Papierstau – bitte Stau beseitigen",
    "media-empty-warning": "Papier ist (fast) leer – bitte nachlegen",
    "toner-empty": "Toner ist leer",
    "toner-low": "Toner geht zur Neige",
    "marker-supply-empty": "Tinte oder Toner ist leer",
    "marker-supply-low": "Tinte oder Toner geht zur Neige",
    "marker-waste-full": "Resttintenbehälter ist voll",
    "marker-waste-almost-full": "Resttintenbehälter ist fast voll",
    "cover-open": "Abdeckung ist offen",
    "door-open": "Klappe ist offen",
    "offline": "Drucker ist offline oder nicht erreichbar",
    "paused": "Drucker ist pausiert",
    "connecting-to-device": "Verbindung zum Drucker wird aufgebaut",
    "input-tray-missing": "Papierfach fehlt",
    "output-area-full": "Ausgabefach ist voll",
    "output-full": "Ausgabefach ist voll",
    "spool-area-full": "Zwischenspeicher des Druckers ist voll",
    "cups-missing-filter": "Ein CUPS-Druckfilter fehlt (Druckdaten können nicht umgewandelt werden)",
    "cups-insecure-filter": "Ein CUPS-Druckfilter gilt als unsicher",
    "cups-waiting-for-job-completed": "Wartet darauf, dass der Auftrag fertig wird",
    "cups-ipp-conformance-failure": "Der Drucker hält sich nicht ganz an den Druckstandard (meist harmlos)",
    "shutdown": "Drucker fährt herunter",
    "other": "Sonstiger Hinweis des Druckers",
}


def reason_text(reason: str) -> tuple[str, str] | None:
    """IPP-Grund (z. B. „media-empty-error“) -> (Schwere, Klartext); None bei „none“."""
    r = reason.strip()
    if not r or r == "none":
        return None
    sev, base, is_report = "info", r, False
    for suffix, level in (("-error", "err"), ("-warning", "warn"), ("-report", "info")):
        if r.endswith(suffix):
            sev, base, is_report = level, r[: -len(suffix)], suffix == "-report"
            break
    # „media-empty-report“ ist nur eine Information des Druckers (der Papiersensor meldet das bei
    # manchen Geräten fälschlich) und bleibt „info“; ohne Zusatz oder bei -warning/-error gilt es weiter.
    if base in ("offline", "media-jam", "media-empty", "toner-empty", "marker-supply-empty",
                "cover-open", "door-open", "cups-missing-filter") and sev == "info" \
            and not (is_report and base == "media-empty"):
        sev = "err" if base in ("media-jam", "cups-missing-filter") else "warn"
    if base == "paused" or base == "connecting-to-device":
        sev = "warn" if base == "paused" else "info"
    text = _REASONS.get(base) or _REASONS.get(r) or f"Hinweis des Druckers: {r}"
    if is_report and base == "media-empty":
        text = "Der Papiersensor des Druckers meldet „leer“ – nur ein Hinweis, kein Fehler (der Sensor kann sich irren)"
    return sev, text


def _split(v: str) -> list[str]:
    return [x.strip() for x in v.split(",")] if v else []


_SUPPLY_PREFIXES = ("media-empty", "media-low", "media-needed", "marker-supply", "marker-waste",
                    "toner-", "input-tray")


def _is_supply_reason(reason: str) -> bool:
    """Papier-/Tinten-Hinweise (nicht aber Papierstau, Deckel offen usw.)."""
    return reason.strip().startswith(_SUPPLY_PREFIXES)


def parse_printer_attrs(text: str, hide_levels: bool = False) -> Details:
    """ipptool-Ausgabe (Get-Printer-Attributes) -> Details. hide_levels: Tinte/Papier weglassen."""
    a: dict[str, str] = {}
    for line in text.splitlines():
        m = _RE_IPP.match(line)
        if m:
            a[m[1]] = m[2].strip()
    d = Details(model=a.get("printer-make-and-model", ""))
    names, levels = _split(a.get("marker-names", "")), _split(a.get("marker-levels", ""))
    colors, types = _split(a.get("marker-colors", "")), _split(a.get("marker-types", ""))
    if hide_levels:
        names = []
        d.levels_hidden = True
    for i, name in enumerate(names):
        try:
            level = int(levels[i])
        except (IndexError, ValueError):
            level = -1
        color = colors[i] if i < len(colors) and re.fullmatch(r"#[0-9a-fA-F]{6}", colors[i]) else ""
        d.markers.append(Marker(name, level, color, types[i] if i < len(types) else ""))
    for r in _split(a.get("printer-state-reasons", "")):
        if hide_levels and _is_supply_reason(r):
            continue
        t = reason_text(r)
        if t:
            d.reasons.append(t)
    if "printer-state" not in a and "printer-state-reasons" not in a:
        d.error = "Der Drucker hat keine Angaben geliefert."
    return d


def levels_hidden(ctx: Context, name: str) -> bool:
    """Ist die Anzeige von Tinte/Papier für diese Queue ausgeschaltet (Einstellung „hide_levels“)?"""
    from . import settings
    v = settings.get(ctx, "hide_levels")
    return isinstance(v, list) and name in v


def toggle_levels_hidden(ctx: Context, name: str) -> bool:
    """Anzeige von Tinte/Papier für eine Queue umschalten. Rückgabe: True = jetzt ausgeblendet."""
    from . import settings
    v = settings.get(ctx, "hide_levels")
    cur = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
    if name in cur:
        cur.remove(name)
        hidden = False
    else:
        cur.append(name)
        hidden = True
    settings.set_value(ctx, "hide_levels", cur)
    return hidden


def fetch_details(ctx: Context, name: str) -> Details:
    """Füllstände/Hinweise eines Druckers lesen. Kein Wurf bei Fehlern."""
    if not ctx.sh.have("ipptool"):
        return Details(error="Das Programm „ipptool“ fehlt (Paket „cups“).")
    try:
        test = ctx.workdir("manager") / "get-printer.test"
        test.write_text(_GET_PRINTER_TEST % {"user": ctx.user})
    except OSError as e:
        return Details(error=tr('Temporäre Datei nicht schreibbar: {e}', e=e))
    r = ctx.sh.run(["ipptool", "-tv", f"ipp://localhost/printers/{name}", test], timeout=12)
    d = parse_printer_attrs(r.out, hide_levels=levels_hidden(ctx, name))   # auch bei rc != 0: CUPS meldet „ignorierte Attribute“ als FAIL
    if d.error and (r.err or "").strip():
        d.error = f"Abfrage fehlgeschlagen: {(r.err or '').strip().splitlines()[0]}"
    return d


def marker_text(mk: Marker) -> str:
    """Füllstand als Text: „45 %“, „noch vorhanden“ (-3) oder „unbekannt“."""
    if mk.level == -3:
        return tr("noch vorhanden")
    return tr("unbekannt") if mk.level < 0 else f"{min(mk.level, 100)} %"


def marker_note(mk: Marker) -> str:
    """Kurzer Zusatz, z. B. bei Resttintenbehältern, wo ein hoher Wert „voll“ bedeutet."""
    return tr("Auffangbehälter: 100 % = voll") if "waste" in mk.kind else ""


# ---------------------------------------------------------------- Voreinstellungen

_OPT_LABELS = {
    "PageSize": "Papierformat",
    "Duplex": "Beidseitig drucken",
    "sides": "Beidseitig drucken",
    "ColorModel": "Farbe oder Graustufen",
    "print-color-mode": "Farbe oder Graustufen",
    "Resolution": "Auflösung",
    "print-quality": "Druckqualität",
    "MediaType": "Papiersorte",
    "InputSlot": "Papierzufuhr",
}
_CHOICE_LABELS = {
    "Duplex": {"None": "Nein (einseitig)", "DuplexNoTumble": "Ja – an der langen Kante wenden",
               "DuplexTumble": "Ja – an der kurzen Kante wenden"},
    "sides": {"one-sided": "Nein (einseitig)", "two-sided-long-edge": "Ja – an der langen Kante wenden",
              "two-sided-short-edge": "Ja – an der kurzen Kante wenden"},
    "ColorModel": {"Gray": "Graustufen", "KGray": "Schwarzweiß", "Black": "Schwarzweiß",
                   "RGB": "Farbe", "CMYK": "Farbe", "Color": "Farbe"},
    "print-color-mode": {"auto": "Automatisch", "color": "Farbe", "monochrome": "Graustufen",
                         "bi-level": "Nur Schwarz und Weiß"},
    "print-quality": {"3": "Entwurf (schnell, spart Tinte)", "4": "Normal", "5": "Hoch (langsamer)"},
    "InputSlot": {"Default": "Automatisch", "Upper": "Oberes Fach", "Lower": "Unteres Fach",
                  "Manual": "Manuell einlegen", "Auto": "Automatisch", "Tray1": "Fach 1", "Tray2": "Fach 2"},
}


def parse_options(text: str) -> list[Option]:
    """Ausgabe von `lpoptions -p NAME -l` -> bekannte, einstellbare Optionen (mit Klartext)."""
    out: list[Option] = []
    for line in text.splitlines():
        head, sep, tail = line.partition(":")
        if not sep:
            continue
        key = head.split("/", 1)[0].strip()
        if key not in _OPT_LABELS:
            continue
        current, choices = "", []
        for tok in tail.split():
            star = tok.startswith("*")
            val = tok.lstrip("*")
            if val.startswith("Custom"):
                continue
            if star:
                current = val
            label = _CHOICE_LABELS.get(key, {}).get(val)
            if label is None:
                label = re.sub(r"(\d)dpi$", r"\1 dpi", val) if key == "Resolution" else val
            choices.append((val, label))
        if len(choices) >= 2:
            out.append(Option(key, _OPT_LABELS[key], choices, current))
    return out


def get_options(ctx: Context, name: str) -> list[Option]:
    r = ctx.sh.run(["lpoptions", "-p", name, "-l"], timeout=20)
    return parse_options(r.out) if r.ok else []


def set_options(ctx: Context, name: str, changes: dict[str, str], system_wide: bool = False) -> bool:
    """Voreinstellungen setzen: für das eigene Konto (lpoptions) oder für alle (lpadmin, sudo)."""
    if not changes:
        ui.info("Nichts geändert.")
        return True
    opts = [f"{k}={v}" for k, v in changes.items()]
    if system_wide:
        cmd = ["lpadmin", "-p", name]
        for o in opts:
            cmd += ["-o", o]
        r = _admin(ctx, cmd)
    else:
        cmd = ["lpoptions", "-p", name]
        for o in opts:
            cmd += ["-o", o]
        r = ctx.sh.run(cmd, mutating=True, timeout=20)
    where = "für alle Benutzer" if system_wide else "für Ihr Benutzerkonto"
    return _report(ctx, r, tr('Voreinstellungen von „{name}“ gespeichert ({where}): ', name=name, where=where) + ", ".join(opts))


# ---------------------------------------------------------------- Netzwerkdrucker hinzufügen

_NAME_OK = re.compile(r"[A-Za-z0-9_-]{1,127}")
_HOST_OK = re.compile(r"[A-Za-z0-9._:\[\]-]+(/\S*)?")
_SCHEMES = ("ipp", "ipps", "socket", "lpd", "http", "https")


def normalize_uri(addr: str) -> str | None:
    """„192.168.1.50“ -> ipp://192.168.1.50/ipp/print; fertige Adressen (ipp://…, socket://…) bleiben."""
    a = addr.strip()
    if not a or " " in a:
        return None
    if "://" in a:
        scheme, _, rest = a.partition("://")
        return a if scheme.lower() in _SCHEMES and rest else None
    if not _HOST_OK.fullmatch(a):
        return None
    return f"ipp://{a}" if "/" in a else f"ipp://{a}/ipp/print"


def probe_ipp(ctx: Context, uri: str) -> tuple[bool, str]:
    """Antwortet unter dieser Adresse ein IPP-Drucker? -> (ja/nein, Modellname)."""
    if not uri.startswith(("ipp:", "ipps:", "http:", "https:")) or not ctx.sh.have("ipptool"):
        return True, ""                      # nicht prüfbar: nicht im Weg stehen
    try:
        test = ctx.workdir("manager") / "probe-printer.test"
        test.write_text(_GET_PRINTER_TEST % {"user": ctx.user})
    except OSError:
        return True, ""
    r = ctx.sh.run(["ipptool", "-tv", uri, test], timeout=12)
    d = parse_printer_attrs(r.out)
    return (not d.error), d.model


def add_network_printer(ctx: Context, name: str, addr: str, make_default: bool = False) -> bool:
    """Netzwerkdrucker per IP-Adresse/Hostname einrichten (treiberlos, „everywhere“)."""
    name = name.strip()
    if not _NAME_OK.fullmatch(name):
        ui.err("Ungültiger Name: erlaubt sind nur Buchstaben, Ziffern, „-“ und „_“ (keine Leerzeichen).")
        return False
    uri = normalize_uri(addr)
    if uri is None:
        ui.err("Die Adresse ist nicht verständlich. Beispiele: 192.168.1.50, drucker.local "
               "oder ipp://192.168.1.50/ipp/print")
        return False
    if ctx.sh.run(["lpstat", "-p", name], timeout=10).ok:
        ui.err(tr('Es gibt bereits einen Drucker namens „{name}“. Bitte wählen Sie einen anderen '
            'Namen.', name=name))
        return False
    ok, model = probe_ipp(ctx, uri)
    if not ok:
        ui.err(tr('Unter {uri} antwortet kein Drucker. Ist er eingeschaltet und im selben '
            'Netzwerk? Stimmt die Adresse?', uri=uri))
        return False
    if model:
        ui.info(tr('Drucker gefunden: {model}', model=model))
    r = _admin(ctx, ["lpadmin", "-p", name, "-E", "-v", uri, "-m", "everywhere", "-o", "media=A4"])
    if not _report(ctx, r, tr('Drucker „{name}“ eingerichtet ({uri})', name=name, uri=uri)):
        return False
    return set_default(ctx, name) if make_default else True


# ---------------------------------------------------------------- Ampel (Gesamtbewertung)


@dataclass
class Assessment:
    level: str                      # ok | warn | err
    headline: str
    items: list[str] = field(default_factory=list)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {trc('sg', one) if n == 1 else trc('pl', many)}"


def assess(snap: Snapshot, details: dict[str, Details] | None = None) -> Assessment:
    """Gesamtzustand in einfacher Sprache: Ampelfarbe, Überschrift und Hinweise mit Lösungstipp."""
    if snap.error:
        return Assessment("err", "Der Druckdienst ist nicht erreichbar",
                          [snap.error, "Tipp: Klicken Sie auf „CUPS neu starten“."])
    if not snap.printers:
        return Assessment("warn", "Es ist noch kein Drucker eingerichtet",
                          ["Nutzen Sie „Hinzufügen …“ oder links „Drucker erkennen & einrichten“."])
    items: list[tuple[str, str]] = []                  # (Schwere, Text)
    waiting: dict[str, int] = {}
    for j in snap.jobs:
        waiting[j.printer] = waiting.get(j.printer, 0) + 1
    for p in snap.printers:
        if p.state == "paused":
            why = f" ({p.reason})" if p.reason and p.reason.lower() != "paused" else ""
            n = waiting.get(p.name, 0)
            wait = f"; {_plural(n, 'Auftrag wartet', 'Aufträge warten')}" if n else ""
            items.append(("warn", tr('„{v1}“ ist pausiert{why}{wait}. Mit „Fortsetzen“ geht es weiter.', v1=p.name, why=why, wait=wait)))
        elif p.state == "unknown":
            items.append(("err", f"„{p.name}“ hat einen unbekannten Zustand. Ein Neustart des Druckdienstes kann helfen."))
        if not p.accepting:
            items.append(("warn", tr('„{v1}“ nimmt keine neuen Aufträge an.', v1=p.name)))
    held = sum(1 for j in snap.jobs if j.state in ("held", "stopped"))
    if held:
        items.append(("warn", tr('{v1} angehalten. Im Reiter „Aufträge“ mit „Fortsetzen“ freigeben oder '
            'abbrechen.', v1=_plural(held, 'Auftrag ist', 'Aufträge sind'))))
    paused_names = {p.name for p in snap.printers if p.state == "paused"}
    for name, d in (details or {}).items():
        if name not in {p.name for p in snap.printers}:
            continue
        for sev, text in d.reasons:
            if sev == "info" or (name in paused_names and text == "Drucker ist pausiert"):
                continue
            items.append((sev, f"„{name}“: {text}."))
        for mk in d.markers:
            if mk.level < 0:
                continue
            if "waste" in mk.kind:
                if mk.level >= 90:
                    items.append(("warn", tr('„{name}“: {v1} ist fast voll ({v2} %).', name=name, v1=mk.name, v2=mk.level)))
            elif mk.level <= 10:
                state = "ist leer" if mk.level == 0 else tr('ist fast leer ({v1} %)', v1=mk.level)
                items.append(("warn", f"„{name}“: {mk.name} {state}."))
    if snap.autostart == "disabled":
        items.append(("warn", "Der Druckdienst startet nicht automatisch mit dem Computer – nach einem Neustart "
                              "wäre Drucken nicht möglich. Klicken Sie auf „Beim Start aktivieren“."))
    if not items:
        stats = f"{_plural(len(snap.printers), 'Drucker', 'Drucker')}, " + (
            "keine offenen Aufträge" if not snap.jobs else _plural(len(snap.jobs), "offener Auftrag", "offene Aufträge"))
        return Assessment("ok", "Alles in Ordnung", [stats])
    level = "err" if any(sev == "err" for sev, _ in items) else "warn"
    items.sort(key=lambda x: 0 if x[0] == "err" else 1)
    texts = [t for _, t in items]
    return Assessment(level, "Es gibt ein Problem" if level == "err" else "Es gibt Hinweise", texts)


# ---------------------------------------------------------------- Druckdienst neu starten


def restart_cups(ctx: Context) -> bool:
    """Den Druckdienst CUPS neu starten (braucht Administratorrechte)."""
    if not ctx.sh.have("systemctl"):
        ui.err("„systemctl“ wurde nicht gefunden – dieses System nutzt wohl kein systemd. "
               "Bitte den Druckdienst von Hand neu starten.")
        return False
    cmd = ["systemctl", "restart", "cups.service"]
    if ctx.sh.dry_run:
        ctx.sh.run(cmd, sudo=True, mutating=True)
        return _report(ctx, Result(0), "Der Druckdienst würde neu gestartet")
    if not ctx.sh.is_root and not ctx.sh.ensure_sudo(required=False):
        ui.err("Administratorrechte (sudo) sind nicht verfügbar oder wurden abgelehnt.")
        return False
    r = ctx.sh.run(cmd, sudo=True, mutating=True, timeout=60)
    if not r.ok:
        return _report(ctx, r, "")
    for _ in range(8):                      # kurz warten, bis der Dienst antwortet
        if ctx.sh.run(["lpstat", "-r"], timeout=5).ok:
            ui.ok("Der Druckdienst wurde neu gestartet und läuft wieder.")
            return True
        time.sleep(0.75)
    ui.warn("Der Druckdienst wurde neu gestartet, antwortet aber noch nicht. Bitte kurz warten und ↻ klicken.")
    return True


# ---------------------------------------------------------------- Drucker umbenennen

PPD_DIR = Path("/etc/cups/ppd")


def rename_printer(ctx: Context, old: str, new: str, ppd_dir: Path = PPD_DIR) -> bool:
    """Drucker umbenennen. CUPS kann das nicht direkt: neue Queue mit gleicher Adresse/PPD anlegen,
    wartende Aufträge und Standard-Eigenschaft übernehmen, dann die alte Queue löschen."""
    sh = ctx.sh
    new = new.strip()
    if not _NAME_OK.fullmatch(new):
        ui.err("Ungültiger Name: erlaubt sind nur Buchstaben, Ziffern, „-“ und „_“ (keine Leerzeichen).")
        return False
    if new == old:
        ui.err("Der neue Name ist derselbe wie der alte.")
        return False
    if sh.run(["lpstat", "-p", new], timeout=10).ok:
        ui.err(tr('Es gibt bereits einen Drucker namens „{new}“. Bitte wählen Sie einen anderen '
            'Namen.', new=new))
        return False
    snap = snapshot(ctx)
    p = next((x for x in snap.printers if x.name == old), None)
    if p is None:
        ui.err(snap.error or tr("Der Drucker „{old}“ wurde nicht gefunden.", old=old))
        return False
    if not p.uri:
        ui.err(tr('Die Geräteadresse von „{old}“ ist unbekannt – Umbenennen ist nicht möglich.', old=old))
        return False
    ppd = ppd_dir / f"{old}.ppd"
    if ppd.is_file():
        driver = ["-P", str(ppd)]
    elif p.uri.startswith(("ipp:", "ipps:")):
        driver = ["-m", "everywhere"]
        ui.warn("Keine PPD-Datei gefunden – der neue Drucker wird treiberlos („everywhere“) eingerichtet.")
    else:
        ui.err(tr('Die Treiberdatei von „{old}“ ({ppd}) wurde nicht gefunden – Umbenennen ist '
            'nicht möglich.', old=old, ppd=ppd))
        return False
    if not sh.is_root and not ctx.dry_run and not sh.ensure_sudo(required=False):
        ui.err("Administratorrechte (sudo) sind nicht verfügbar oder wurden abgelehnt.")
        return False

    def adm(cmd: list[str]) -> Result:
        return sh.run(cmd, sudo=True, mutating=True, timeout=60)

    ui.sec(tr('1. Neuen Drucker „{new}“ anlegen', new=new))
    cmd = ["lpadmin", "-p", new, "-E", "-v", p.uri, *driver]
    if p.description and p.description != old:
        cmd += ["-D", p.description]
    if p.location:
        cmd += ["-L", p.location]
    if not _report(ctx, adm(cmd), tr('Drucker „{new}“ wurde angelegt', new=new)):
        ui.info("Es wurde nichts verändert.")
        return False

    if p.jobs:
        ui.sec("2. Wartende Aufträge übernehmen")
        if not _report(ctx, adm(["lpmove", old, new]), tr('{v1} nach „{new}“ verschoben', v1=_plural(p.jobs, 'Auftrag', 'Aufträge'), new=new)):
            ui.err(tr('Der alte Drucker „{old}“ bleibt bestehen, damit keine Aufträge verloren '
                'gehen. Der neue Drucker „{new}“ wurde bereits angelegt und kann bei Bedarf '
                'gelöscht werden.', old=old, new=new))
            return False
    if p.state == "paused":
        adm(["cupsdisable", new])
    if not p.accepting:
        adm(["cupsreject", new])
    if p.is_default:
        ui.sec("3. Standarddrucker übernehmen")
        adm(["lpadmin", "-d", new])
        sh.run(["lpoptions", "-d", new], mutating=True, timeout=15)

    ui.sec(tr('4. Alten Drucker „{old}“ entfernen', old=old))
    ok = _report(ctx, adm(["lpadmin", "-x", old]), tr('Alter Drucker „{old}“ wurde entfernt', old=old))
    sh.run(["lpoptions", "-x", old], mutating=True, timeout=15)       # eigene Einträge zum alten Namen entfernen
    if ok:
        ui.info("Programme, die den alten Namen gespeichert hatten, müssen den Drucker neu auswählen. "
                "Einzelne Voreinstellungen (z. B. beidseitig) bitte unter „Optionen …“ prüfen.")
    return ok


# ---------------------------------------------------------------- Autostart des Druckdienstes

_ENABLED = {"enabled", "enabled-runtime", "static", "alias", "indirect", "generated"}


def parse_enabled(out: str) -> str:
    """Ausgabe von `systemctl is-enabled <Units…>` -> enabled | disabled | "" (unbekannt)."""
    states = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if not states:
        return ""
    if any(st in _ENABLED for st in states):
        return "enabled"
    return "disabled" if any(st in ("disabled", "masked", "linked") for st in states) else ""


def autostart_state(ctx: Context) -> str:
    """Startet CUPS beim Systemstart? (cups.service oder cups.socket aktiviert). Leer = nicht feststellbar."""
    if not ctx.sh.have("systemctl"):
        return ""
    r = ctx.sh.run(["systemctl", "is-enabled", "cups.service", "cups.socket"], timeout=8)
    return parse_enabled(r.out)


def enable_autostart(ctx: Context) -> bool:
    """CUPS für den Systemstart aktivieren (`systemctl enable cups.service`, braucht sudo)."""
    if not ctx.sh.have("systemctl"):
        ui.err("„systemctl“ wurde nicht gefunden – dieses System nutzt wohl kein systemd.")
        return False
    if not ctx.sh.is_root and not ctx.sh.dry_run and not ctx.sh.ensure_sudo(required=False):
        ui.err("Administratorrechte (sudo) sind nicht verfügbar oder wurden abgelehnt.")
        return False
    r = ctx.sh.run(["systemctl", "enable", "cups.service"], sudo=True, mutating=True, timeout=30)
    return _report(ctx, r, "Der Druckdienst startet jetzt automatisch mit dem Computer")


# ---------------------------------------------------------------- Füllstand-Kurztext für die Liste


def lowest_marker(d: Details | None) -> Marker | None:
    """Niedrigster bekannter Füllstand (Auffangbehälter zählen nicht – dort ist „voll“ schlecht)."""
    if d is None:
        return None
    known = [mk for mk in d.markers if mk.level >= 0 and "waste" not in mk.kind]
    return min(known, key=lambda mk: mk.level) if known else None


def fill_text(d: Details | None) -> str:
    """Spaltentext: „12 % Magenta“, „–“ (keine Angaben) oder „…“ (noch nicht gelesen)."""
    if d is None:
        return "…"
    if d.levels_hidden:
        return "ausgeblendet"
    mk = lowest_marker(d)
    if mk is None:
        return "–"
    return f"{min(mk.level, 100)} % {mk.name}"


# ---------------------------------------------------------------- Hilfe-Bericht


def _anon(text: str, ctx: Context) -> str:
    """Benutzernamen und Home-Pfad aus Texten entfernen."""
    out = text.replace(str(ctx.home), "~")
    if ctx.user and len(ctx.user) > 2:
        out = re.sub(rf"\b{re.escape(ctx.user)}\b", "<benutzer>", out)
    return out


def _os_name() -> str:
    try:
        for ln in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if ln.startswith("PRETTY_NAME="):
                return ln.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "unbekannt"


def build_report(ctx: Context, snap: Snapshot, details: dict[str, Details] | None = None) -> str:
    """Textbericht für Foren oder den Support: Zustand, Drucker, Aufträge (ohne Dokumentnamen), Pakete, Log."""
    details = details or {}
    a = assess(snap, details)
    L: list[str] = []
    add = L.append
    add("Druck-Werkzeug – Bericht für Hilfe")
    add("=" * 40)
    add(f"Erstellt:  {time.strftime('%d.%m.%Y %H:%M')}")
    add(f"System:    {_os_name()}")
    kernel = ctx.sh.run(["uname", "-sr"], timeout=5)
    if kernel.ok:
        add(f"Kernel:    {kernel.out.strip()}")
    add("")
    add(f"Zustand:   {a.headline} ({ {'ok': 'grün', 'warn': 'gelb', 'err': 'rot'}[a.level] })")
    for it in a.items:
        add(f"  - {it}")
    if snap.autostart:
        add(f"Autostart: {'ja' if snap.autostart == 'enabled' else 'NEIN'} (CUPS startet beim Systemstart)")
    add("")
    add("Drucker")
    add("-" * 40)
    if not snap.printers:
        add("  (keine)")
    for p in snap.printers:
        add(f"  {p.name}{'  [Standard]' if p.is_default else ''}")
        add(f"    Status:     {printer_status_text(p)}")
        add(f"    Anschluss:  {connection_text(p.uri)}  ({p.uri or '–'})")
        if printer_info_text(p):
            add(f"    Info:       {printer_info_text(p)}")
        add(tr('    Aufträge:   {v1}', v1=p.jobs))
        d = details.get(p.name)
        if d is not None:
            if d.model:
                add(f"    Modell:     {d.model}")
            for mk in d.markers:
                add(tr('    Füllstand:  {v1}: {v2}', v1=mk.name, v2=marker_text(mk)))
            for sev, text in d.reasons:
                add(f"    Hinweis:    [{sev}] {text}")
    add("")
    add("Offene Aufträge (Dokumentnamen werden bewusst nicht aufgenommen)")
    add("-" * 40)
    if not snap.jobs:
        add("  (keine)")
    for j in snap.jobs:
        add(f"  {j.ref}: {job_status_text(j, snap.printers)}, {format_size(j.size)}, {format_when(j.when)}")
    add("")
    add("Pakete")
    add("-" * 40)
    pm = distro.get_pm(ctx)
    if pm.family != distro.UNKNOWN:
        add(f"  (Distribution: {pm.distro.label}, Paketmanager: {pm.tool})")
        keys = ["cups", "cups-filters", "libcupsfilters", "libppd", "cups-browsed", "ghostscript", "poppler",
                "hplip", "ipp-usb", "avahi"]
        names = list(dict.fromkeys(n for k in keys for n in distro.pkgs_for(pm.family, k)))
        lines = pm.list_installed("|".join(re.escape(n) for n in names))
        L.extend(f"  {ln}" for ln in lines) if lines else add("  (keine gefunden)")
    else:
        add("  (kein Paketmanager erkannt)")
    add("")
    add("Letzte CUPS-Meldungen (Warnungen und Fehler)")
    add("-" * 40)
    if ctx.sh.have("journalctl"):
        j = ctx.sh.run(["journalctl", "-u", "cups", "-p", "warning", "-n", "30", "--no-pager", "-o", "short"],
                       timeout=15)
        tail = [ln for ln in j.out.splitlines() if ln.strip() and not ln.startswith("-- ")]
        L.extend(f"  {ln}" for ln in tail[-30:]) if tail else add("  (keine oder nicht lesbar)")
    else:
        add("  (journalctl nicht verfügbar)")
    add("")
    add("Hinweis: Bitte vor dem Weitergeben prüfen. Der Bericht enthält Druckernamen und Geräteadressen "
        "(z. B. IP-Adressen im Heimnetz). Benutzername und Home-Pfad sind unkenntlich gemacht.")
    return _anon("\n".join(L) + "\n", ctx)
