"""Vollständige Diagnose (System, Queue, PPD, IPP, Logs, optional Testdrucke)."""
from __future__ import annotations

import re
import time
from datetime import date, timedelta
from pathlib import Path

from .. import cupsutil, distro, pacman, testpdf, ui
from ..context import Context
from ..findings import Findings
from ..sh import Result
from . import detect
from ..i18n import tr

PRINT_PKGS = ("cups cups-filters libcupsfilters libppd cups-browsed cups-pk-helper qpdf ghostscript "
              "poppler hplip ipp-usb manjaro-printer system-config-printer print-manager gutenprint "
              "foomatic-db-engine libreoffice-fresh libreoffice-still okular onlyoffice-desktopeditors "
              "qt6-base qt5-base gtk3 gtk4 avahi").split()
LOG_PKGS = ("cups|cups-filters|libcupsfilters|libppd|cups-browsed|qpdf|ghostscript|poppler|poppler-qt6|"
            "poppler-qt5|poppler-glib|hplip|ipp-usb|libreoffice-fresh|libreoffice-still|okular|qt6-base|"
            "qt5-base|gtk3|gtk4|system-config-printer|gutenprint|libusb|sane")
IPP_KEYS = ("printer-make-and-model printer-state printer-state-reasons printer-is-accepting-jobs "
            "copies-default copies-supported orientation-requested-default orientation-requested-supported "
            "print-scaling-default print-scaling-supported media-default sides-default number-up-default").split()
FORCED_OPTS = re.compile(r"orientation|landscape|copies|number-up|print-scaling|fit-to-page|page-set|"
                         r"pages-per-sheet|page-ranges", re.I)

# (Bedingung über Befunde, Empfehlung) – Reihenfolge = Priorität
RECOMMENDATIONS: list[tuple[callable, str]] = [
    (lambda f: f.has("filter"), "Fehlender CUPS-Filter: Die Pakete cups, cups-filters und ghostscript (ggf. hplip) installieren bzw. vervollständigen (z. B. über „Abhängigkeiten prüfen“), danach Queue neu anlegen (Befehl 'repair')."),
    (lambda f: f.has("maxcopies"), "cupsd.conf: MaxCopies auf 9999 setzen bzw. Zeile entfernen, dann: sudo systemctl restart cups"),
    (lambda f: f.has("copies"), "Kopien-Limit in Queue/PPD/Quota: copies-supported muss z. B. 1-9999 sein. Queue neu anlegen ('repair'); Quota ggf.: sudo lpadmin -p NAME -o job-quota-period=0 -o job-page-limit=0"),
    (lambda f: f.has("opts"), "Erzwungene Standardoptionen: ~/.cups/lpoptions sichern und entfernen (mv ~/.cups/lpoptions ~/.cups/lpoptions.bak), danach Test wiederholen."),
    (lambda f: f.has("orient"), "Queue-Standard 'Hochformat' fest vorgegeben: lpoptions -p NAME -r orientation-requested, oder Queue neu anlegen."),
    (lambda f: f.has("multi"), "Mehrere HP-Queues: Programme nutzen evtl. eine andere als du testest. Unnötige entfernen: sudo lpadmin -x QUEUENAME"),
    (lambda f: f.has("ippusb") and f.has("hplip", "usbbackend"), "ipp-usb UND USB-/HPLIP-Backend parallel: nur einen Weg nutzen (ipp-usb treiberlos ODER HPLIP)."),
    (lambda f: f.has("browsed"), "cups-browsed erzeugt evtl. zusätzliche Queues: sudo systemctl disable --now cups-browsed (wenn Netzwerkdrucker nicht benötigt)."),
    (lambda f: f.has("usblp"), "usblp blockiert evtl. den Drucker: echo 'blacklist usblp' | sudo tee /etc/modprobe.d/no-usblp.conf; sudo modprobe -r usblp; Drucker aus-/einschalten."),
    (lambda f: f.has("network"), "Queue nutzt Netzwerk-URI statt USB – andere Anbindung/Treiber als erwartet."),
    (lambda f: f.has("libcf") and bool(f.bad), "libcupsfilters ≥ 2.2: bekannter Verursacher von Kopien-/Querformat-Fehlern (Abschnitt 1). Prüfen mit 'matrix' (ändert nichts, bis du zustimmst)."),
    (lambda f: f.has("recent"), "Kürzliche Updates (Abschnitt 2): Problem begann vermutlich danach. Mit 'filtertest' bzw. 'matrix' die Filterkette prüfen und Pakete gezielt zurücksetzen."),
    (lambda f: f.has("logerr"), "Fehlermeldungen im CUPS-Log (Abschnitt 7) auswerten – sie benennen meist direkt den Filter-/Backend-Fehler."),
    (lambda f: f.has("state"), "Drucker meldet Warnungen (printer-state-reasons): Papier, Tinte, offline, Wartung am Gerät prüfen."),
]


def printers_conf_block(text: str, name: str) -> str:
    """Der <Printer name>…</Printer>-Block aus printers.conf (oder '')."""
    m = re.search(rf"^<(?:Default)?Printer {re.escape(name)}>\n(.*?)^</(?:Default)?Printer>", text, re.M | re.S)
    return m[0] if m else ""


def recommendations(f: Findings) -> list[str]:
    steps = [text for cond, text in RECOMMENDATIONS if cond(f)]
    if not steps:
        steps.append("Keine eindeutige Konfigurationsursache gefunden. Testdrucke (-t) trennen 'CUPS/Treiber' von 'Programm'; "
                     "'filtertest' prüft die Filterkette ohne Papier.")
    steps.append("Queue neu anlegen (zum Vergleich beide Varianten testen): Befehl 'repair' (-m ippusb oder -m hplip).")
    steps.append("Zusätzlich HPLIP-Eigendiagnose (falls hplip installiert): hp-check -t")
    return [tr(x) for x in steps]


class Diagnose:
    def __init__(self, ctx: Context, queue: str | None, tests: str, debug: bool):
        self.ctx, self.sh = ctx, ctx.sh
        self.prn, self.tests, self.debug = queue, tests, debug
        self.f = Findings()
        self.q = ""
        self.report = ""

    # ---- privilegierte Lesezugriffe (nur wenn sudo freigegeben) ---------
    def priv(self, cmd: list) -> Result:
        if self.sh.is_root or self.sh.sudo_ready:
            return self.sh.run(cmd, sudo=True)
        return Result(1)

    def rcat(self, path: str) -> str:
        try:
            return Path(path).read_text(errors="replace")
        except OSError:
            r = self.priv(["cat", path])
            return r.out if r.ok else ""

    def jc(self, *args: str) -> str:
        r = self.sh.run(["journalctl", *args])
        return r.out if r.out.strip() else self.priv(["journalctl", *args]).out

    # ---- 1 ---------------------------------------------------------------
    def sec_system(self) -> None:
        ui.sec("1. System & Pakete")
        ctx, f = self.ctx, self.f
        osr = dict(re.findall(r'^(\w+)="?(.*?)"?$', self.rcat("/etc/os-release"), re.M))
        import os
        ui.info(tr('{v1} – Kernel {v2}', v1=osr.get('PRETTY_NAME', 'Linux'), v2=self.sh.run(['uname', '-r']).out.strip()))
        ui.info(tr('Desktop: {v1} / Session: {v2}', v1=os.environ.get('XDG_CURRENT_DESKTOP', '?'), v2=os.environ.get('XDG_SESSION_TYPE', '?')))
        pm = distro.get_pm(ctx)
        ui.info(tr("Distribution: {label}", label=pm.distro.label)
                + (tr(" – Paketmanager: {tool}", tool=pm.tool) if pm.family != distro.UNKNOWN else ""))
        for key in PRINT_PKGS:
            for name in distro.pkgs_for(pm.family, key):
                v = pm.installed(name)
                if v:
                    ui.info(tr('{name} {v}', name=name, v=v))
        gs = self.sh.run(["gs", "--version"])
        if gs.ok:
            ui.info(tr('Ghostscript-Binary: {v1}', v1=gs.out.strip()))
        if not distro.have_pkg(ctx, "hplip"):
            ui.info("hplip nicht installiert → es wird treiberlos (IPP Everywhere) gedruckt")
        if not distro.have_pkg(ctx, "ipp-usb"):
            ui.info("ipp-usb nicht installiert → USB-Zugriff über das CUPS-USB-Backend bzw. HPLIP")
        lv = pm.installed_any(distro.pkgs_for(pm.family, "libcupsfilters"))
        if lv and pacman.vercmp(lv, "2.2.0") >= 0:
            f.flags.add("libcf")
            ui.info(tr('libcupsfilters {lv}: In einem bestätigten Fall (HP Envy 7640, Manjaro) hat '
                '2.2.1 Kopien und Querformat-Drehung verhindert; der Downgrade auf 2.1.1-4 hat '
                'es behoben.', lv=lv))
        d = cupsutil.filter_dir()
        names = "pdftopdf gstoraster pdftoraster rastertopdf pstops hpcups hpps".split()
        have = [n for n in names if d and (d / n).exists()]
        ui.info(tr("CUPS-Filter vorhanden: {names}", names=" ".join(have) or tr("keine")))
        miss = [n for n in names if n not in have]
        if miss:
            ui.info(tr("CUPS-Filter nicht vorhanden: {names} (nur relevant, wenn die PPD sie verlangt)", names=" ".join(miss)))

    # ---- 2 ---------------------------------------------------------------
    def sec_updates(self) -> None:
        ui.sec("2. Letzte Paket-Änderungen (druckrelevant)")
        pm = distro.get_pm(self.ctx)
        if pm.family != distro.ARCH:
            self._updates_generic(pm)
            return
        log = Path("/var/log/pacman.log")
        try:
            text = log.read_text(errors="replace")
        except OSError:
            ui.info("/var/log/pacman.log nicht lesbar")
            return
        pat = re.compile(rf"^\[(\d{{4}}-\d{{2}}-\d{{2}})[T ][^\]]*\] \[ALPM\] (upgraded|downgraded|installed|removed) ({LOG_PKGS}) .*$")
        rows = [(m[1], m[0]) for l in text.splitlines() if (m := pat.match(l))][-30:]
        if not rows:
            ui.info("Keine relevanten Änderungen im pacman.log gefunden")
            return
        for _, line in rows:
            print("        " + re.sub(r"^\[([^\]]*)\] \[ALPM\] ", r"\1 ", line))
        lim = (date.today() - timedelta(days=21)).isoformat()
        cnt = sum(1 for d, _ in rows if d >= lim)
        if cnt:
            self.f.add_warn(tr('{cnt} druckrelevante Paketänderungen in den letzten 21 Tagen (Problem könnte '
                'nach einem Update begonnen haben)', cnt=cnt), "recent")
        else:
            ui.ok("Keine druckrelevanten Paketänderungen in den letzten 21 Tagen")

    def _updates_generic(self, pm) -> None:
        """Paketänderungen aus dem Protokoll von dpkg / dnf / zypper (Arch: siehe sec_updates)."""
        log = pm.log_path()
        if log is None:
            ui.info("Für diese Distribution gibt es keine Auswertung der Paketänderungen.")
            return
        try:
            text = log.read_text(errors="replace")
        except OSError:
            ui.info(tr('{log} nicht lesbar', log=log))
            return
        names = [n for key in LOG_PKGS.split("|") for n in distro.pkgs_for(pm.family, key)]
        pat = pm.log_pattern(names)
        rows = []
        for line in text.splitlines():
            m = re.match(r"^\[?(\d{4}-\d{2}-\d{2})", line)
            if m and pat and pat.search(line):
                rows.append((m[1], line))
        rows = rows[-30:]
        if not rows:
            ui.info(tr('Keine relevanten Änderungen in {v1} gefunden (ältere, rotierte Protokolle '
                'werden nicht gelesen)', v1=log.name))
            return
        for _, line in rows:
            print("        " + line)
        lim = (date.today() - timedelta(days=21)).isoformat()
        cnt = sum(1 for d, _ in rows if d >= lim)
        if cnt:
            self.f.add_warn(tr('{cnt} druckrelevante Paketänderungen in den letzten 21 Tagen (Problem könnte '
                'nach einem Update begonnen haben)', cnt=cnt), "recent")
        else:
            ui.ok("Keine druckrelevanten Paketänderungen in den letzten 21 Tagen")

    # ---- 3 ---------------------------------------------------------------
    def sec_services(self) -> bool:
        ui.sec("3. Dienste")
        sh, f = self.sh, self.f
        for s in "cups.service cups.socket cups.path cups-browsed.service ipp-usb.service avahi-daemon.service".split():
            if not sh.run(["systemctl", "list-unit-files", s]).ok:
                continue
            a = sh.run(["systemctl", "is-active", s]).out.strip()
            e = sh.run(["systemctl", "is-enabled", s]).out.strip()
            ui.info(tr('{s}: aktiv={a}, autostart={e}', s=s, a=a, e=e))
        if sh.run(["systemctl", "is-active", "cups-browsed.service"]).out.strip() == "active":
            f.add_warn("cups-browsed läuft – kann zusätzliche/automatische Warteschlangen mit anderem Treiber erzeugen", "browsed")
        ippusb = sh.run(["systemctl", "is-active", "ipp-usb.service"]).out.strip() == "active"
        if ippusb:
            f.flags.add("ippusb")
        if "is running" in sh.run(["lpstat", "-r"]).out:
            ui.ok("CUPS-Scheduler läuft")
        else:
            f.add_bad("CUPS-Scheduler läuft nicht (sudo systemctl enable --now cups.socket cups.service)")
            return False
        if ippusb:
            ui.info("ipp-usb läuft: Drucker erscheint zusätzlich als ipp://localhost:600xx (parallel zum USB-Backend möglich → Doppelwege)")
        return True

    # ---- 4 ---------------------------------------------------------------
    def sec_usb(self) -> None:
        ui.sec("4. USB-Verbindung")
        sh, f = self.sh, self.f
        usb = detect.usb_printers()
        if usb:
            ui.ok("Drucker am USB-Bus gefunden:")
            for u in usb:
                print(f"        {u.vendor} {u.product} ({u.vid}:{u.pid})")
        elif sh.have("lsusb"):
            l = [x for x in sh.run(["lsusb"]).lines if re.search(r"03f0|hewlett|hp ", x, re.I)]
            if l:
                ui.ok("HP-Gerät am USB-Bus gefunden:")
                ui.indent("\n".join(l))
            else:
                f.add_bad("Kein HP-Gerät am USB – Kabel/Port/Drucker aus? (anderen Port bzw. Kabel testen)")
        else:
            ui.info("Kein USB-Drucker gefunden (lsusb nicht vorhanden: Paket usbutils)")
        if any(l.startswith("usblp ") for l in Path("/proc/modules").read_text().splitlines()):
            f.add_warn("Kernelmodul usblp ist geladen – kann das Gerät für libusb/ipp-usb/HPLIP blockieren", "usblp")
        else:
            ui.ok("Kernelmodul usblp nicht geladen")
        lps = sorted(Path("/dev/usb").glob("lp*")) if Path("/dev/usb").is_dir() else []
        if lps:
            ui.indent("\n".join(str(p) for p in lps))
        ui.info("Von CUPS erkannte Geräte (lpinfo -v, HP/USB/IPP-Einträge):")
        r = sh.run(["lpinfo", "-v"], timeout=30)
        ui.indent("\n".join(l for l in (r.out + r.err).splitlines() if re.search(r"hp|envy|usb|localhost:600|ipp", l, re.I)))
        k = [l for l in self.jc("-k", "--since", "-3 days", "--no-pager").splitlines()
             if re.search(r"usblp|usb [0-9.-]+:.*(error|reset|disconnect|timeout|cannot)|ipp-usb", l, re.I)][-12:]
        if k:
            f.add_warn("Kernel-Meldungen zu USB (letzte 3 Tage):")
            ui.indent("\n".join(k))
        else:
            ui.ok("Keine auffälligen USB-Kernelmeldungen (3 Tage)")

    # ---- IPP ---------------------------------------------------------------
    def show_ipp(self, attrs: dict[str, str], label: str) -> None:
        f = self.f
        if not attrs:
            ui.info(tr('{label}: keine IPP-Antwort (ipptool)', label=label))
            return
        for k in IPP_KEYS:
            if k in attrs:
                print(f"        {k} = {attrs[k]}")
        hi = cupsutil.copies_upper(attrs)
        if hi is None:
            ui.info(tr('{label}: copies-supported nicht gemeldet', label=label))
        elif hi <= 1:
            f.add_bad(tr('{label}: copies-supported = {v1} → Programme (Qt/GTK/LibreOffice) dürfen nur '
                '1 Kopie anfordern', label=label, v1=attrs['copies-supported']), "copies")
        else:
            ui.ok(tr('{label}: copies-supported = {v1}', label=label, v1=attrs['copies-supported']))
        od = attrs.get("orientation-requested-default", "")
        if od in ("portrait", "3"):
            f.add_warn(f"{label}: orientation-requested-default = {od} (Hochformat fest vorgegeben) – kann automatisches Drehen verhindern", "orient")
        elif od:
            ui.ok(tr('{label}: orientation-requested-default = {od}', label=label, od=od))
        st = attrs.get("printer-state-reasons", "")
        if st and st != "none":
            f.add_warn(f"{label}: printer-state-reasons = {st}", "state")

    # ---- 5 Queue -------------------------------------------------------------
    def analyze_queue(self, q: str) -> None:
        ctx, sh, f = self.ctx, self.sh, self.f
        ui.sec(tr('Warteschlange: {q}', q=q))
        uri = cupsutil.queue_uri(ctx, q)
        ui.info(tr('Geräte-URI: {uri}', uri=uri))
        if uri.startswith("hp:"): kind = "HPLIP-Backend (hp:)"; f.flags.add("hplip")
        elif uri.startswith("usb:"): kind = "CUPS-USB-Backend (usb:)"; f.flags.add("usbbackend")
        elif re.match(r"ipps?://(localhost|127\.0\.0\.1):600", uri): kind = "ipp-usb (IPP über USB, lokal)"
        elif uri.startswith("implicitclass:"): kind = "cups-browsed (automatisch erzeugte Queue)"; f.flags.add("browsed")
        elif re.match(r"(ipps?|dnssd|socket|lpd):", uri):
            kind = "Netzwerk – NICHT USB"
            f.add_warn(f"{q} nutzt Netzwerk-URI ({uri}) statt USB", "network")
        else: kind = "unbekannt"
        ui.info(tr('Anbindung: {kind}', kind=kind))
        st = sh.run(["lpstat", "-p", q]).out
        ui.indent(st)
        if "disabled" in st.lower():
            f.add_bad(tr('{q} ist deaktiviert (cupsenable {q})', q=q))
        if "not accepting" in sh.run(["lpstat", "-a", q]).out.lower():
            f.add_bad(tr('{q} nimmt keine Aufträge an (cupsaccept {q})', q=q))
        if q in sh.run(["lpstat", "-d"]).out:
            ui.info("Diese Queue ist der Standarddrucker")

        ui.info("PPD-Analyse:")
        ppd = self.rcat(f"/etc/cups/ppd/{q}.ppd")
        if ppd:
            nick = re.search(r"^\*NickName.*$", ppd, re.M)
            ui.info(nick[0] if nick else tr("NickName unbekannt"))
            keys = ("ModelName|FileVersion|cupsVersion|cupsManualCopies|cupsMaxCopies|cupsFilter2?|cupsPreFilter|"
                    "LandscapeOrientation|cupsBackSide|Default(PageSize|PageRegion|Resolution|Duplex|Orientation|ColorModel|InputSlot|MediaType)")
            ui.indent("\n".join(re.findall(rf"^\*(?:{keys}):.*$", ppd, re.M)))
            try:
                ui.info(tr("PPD-Datum: {date}", date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(Path(f"/etc/cups/ppd/{q}.ppd").stat().st_mtime))))
            except OSError:
                pass
            if re.search(r"hpcups|hplip|hpps", ppd, re.I): f.flags.add("hplip"); ui.info("Treiber: HPLIP (proprietär/hpcups)")
            elif re.search(r"driverless|everywhere", ppd, re.I): ui.info("Treiber: treiberlos (IPP Everywhere/driverless)")
            else: ui.info("Treiber: weder HPLIP noch driverless erkannt (Gutenprint/Foomatic/andere?)")
            if re.search(r"^\*cupsManualCopies:\s*True", ppd, re.M):
                ui.info("cupsManualCopies=True → CUPS-Filter erzeugen die Kopien (Normalfall bei HPLIP)")
            m = re.search(r'^\*cupsMaxCopies:\s*"?(\d+)', ppd, re.M)
            if m and int(m[1]) <= 1:
                f.add_bad(f"PPD begrenzt Kopien: cupsMaxCopies={m[1]}", "copies")
            fdir = cupsutil.filter_dir()
            for line in re.findall(r"^\*cupsFilter2?:.*$", ppd, re.M):
                tok = re.sub(r'^\*cupsFilter2?:\s*"(.*)".*$', r"\1", line).split()[-1:] or ["-"]
                tok = tok[0]
                if tok == "-":
                    continue
                if (fdir and (fdir / tok).exists()) or Path(tok).exists() or sh.have(tok):
                    ui.ok(tr('Filter vorhanden: {tok}', tok=tok))
                else:
                    f.add_bad(tr('Filter laut PPD benötigt, aber nicht installiert: {tok}', tok=tok), "filter")
        else:
            ui.info("Keine PPD in /etc/cups/ppd (typisch für IPP-Everywhere-Queues) oder nicht lesbar")

        ui.info("Optionen der Queue (lpoptions -l, * = aktueller Standard):")
        ui.indent(sh.run(["lpoptions", "-p", q, "-l"]).out)
        ui.info("Gesetzte Standardoptionen (lpoptions):")
        skip = re.compile(r"^(printer-info|printer-location|device-uri|printer-make-and-model|printer-uri-supported|marker-|"
                          r"printer-type|printer-state|printer-is|printer-commands|printer-id|auth-info|copies-supported)")
        ui.indent("\n".join(t for t in sh.run(["lpoptions", "-p", q]).out.split() if "=" in t and not skip.match(t)))

        ui.info("IPP-Attribute laut CUPS (ipptool):")
        self.show_ipp(cupsutil.ipp_attrs(ctx, f"ipp://localhost:631/printers/{q}"), tr('CUPS-Queue {q}', q=q))

        pc = self.rcat("/etc/cups/printers.conf")
        if pc:
            blk = printers_conf_block(pc, q)
            if blk:
                ui.info("printers.conf (Auszug, Optionen/Limits):")
                lines = re.findall(r"^(?:Option|DeviceURI|State|StateMessage|Reason|Accepting|Shared|ErrorPolicy|OpPolicy|"
                                   r"JobSheets|Quota|PageLimit|KLimit|JobQuotaPeriod).*$", blk, re.M)
                ui.indent("\n".join(lines))
                if any(re.match(r"(PageLimit|KLimit|JobQuotaPeriod)", l) and not l.endswith(" 0") for l in lines):
                    f.add_bad("Quota/Seitenlimit in printers.conf gesetzt – kann Aufträge/Kopien begrenzen", "copies")
                if re.search(r"^Option (orientation-requested|landscape|copies|number-up|print-scaling|fit-to-page)", blk, re.M):
                    f.add_warn("printers.conf erzwingt Standardoptionen für Ausrichtung/Kopien/Skalierung (siehe 'Option ...')", "opts")
        else:
            ui.info("printers.conf nicht lesbar (ohne sudo normal)")

    def sec_ippusb_direct(self) -> None:
        port = cupsutil.ippusb_port(self.ctx)
        if not port:
            return
        ui.sec(tr('5b. Drucker direkt über ipp-usb (Port {port})', port=port))
        self.show_ipp(cupsutil.ipp_attrs(self.ctx, f"ipp://localhost:{port}/ipp/print"), "Drucker direkt (ipp-usb)")

    # ---- 6 ---------------------------------------------------------------
    def sec_cupsconf(self) -> None:
        import os
        ui.sec("6. CUPS-Konfiguration & Benutzeroptionen")
        f = self.f
        c = self.rcat("/etc/cups/cupsd.conf")
        if c:
            ui.info("Relevante Zeilen aus cupsd.conf:")
            ui.indent("\n".join(re.findall(r"^(?:MaxCopies|MaxJobs|MaxJobsPerPrinter|MaxJobsPerUser|DefaultPaperSize|"
                                           r"PreserveJobHistory|JobRetryLimit|ErrorPolicy|Browsing|LogLevel|Classification).*$", c, re.M)))
            m = re.search(r"^MaxCopies\s+(\d+)", c, re.M)
            if m and int(m[1]) <= 1:
                f.add_bad(tr('cupsd.conf: MaxCopies {v1} → technisch nur 1 Kopie erlaubt', v1=m[1]), "maxcopies")
            elif m:
                ui.ok(tr('MaxCopies = {v1}', v1=m[1]))
            else:
                ui.ok("Kein MaxCopies gesetzt (Standard 9999)")
            m = re.search(r"^MaxJobsPerPrinter\s+(\d+)", c, re.M)
            if m and int(m[1]) <= 1:
                f.add_warn(tr('MaxJobsPerPrinter {v1} – nur 1 Auftrag pro Drucker gleichzeitig', v1=m[1]))
        else:
            ui.info("cupsd.conf nicht lesbar (ohne sudo normal)")
        ui.info("Konfigurationssyntax (cupsd -t):")
        r = self.sh.run(["cupsd", "-t"])
        if r.rc == 126:                          # nicht ausführbar für normale Benutzer
            r = self.priv(["cupsd", "-t"])
            if not r.ok and not (r.out + r.err).strip():
                r = Result(126, "", "cupsd ist ohne sudo nicht ausführbar (Konfigurationsprüfung übersprungen)")
        ui.indent("\n".join((r.out + r.err).splitlines()[:8]))
        for p in (self.ctx.home / ".cups/lpoptions", Path("/etc/cups/lpoptions")):
            if p.is_file():
                ui.info(tr('{p}:', p=p))
                text = p.read_text(errors="replace")
                ui.indent(text)
                if FORCED_OPTS.search(text):
                    f.add_warn(tr('{p} setzt Ausrichtung/Kopien/Skalierung als Standard – überschreibt '
                        'Programm-Einstellungen', p=p), "opts")
            else:
                ui.info(tr('{p}: nicht vorhanden', p=p))
        env = {k: os.environ.get(k, "") for k in ("PRINTER", "LPDEST", "CUPS_SERVER")}
        ui.info(tr("Umgebungsvariablen: {env}", env=" ".join(f"{k}='{v}'" for k, v in env.items())))
        if env["PRINTER"] or env["LPDEST"]:
            f.add_warn("PRINTER/LPDEST gesetzt – Programme nutzen evtl. eine andere Queue als erwartet")

    # ---- 7 ---------------------------------------------------------------
    def sec_logs(self) -> None:
        ui.sec("7. CUPS-Logs (letzte 7 Tage)")
        log = self.jc("-u", "cups", "--since", "-7 days", "--no-pager")
        if not log.strip():
            try:
                log = "\n".join(Path("/var/log/cups/error_log").read_text(errors="replace").splitlines()[-500:])
            except OSError:
                log = ""
        if not log.strip():
            ui.info("Keine Logs lesbar (sudo oder Mitgliedschaft in systemd-journal nötig)")
            return
        pat = re.compile(r"filter failed|stopped with status|hpcups|hplip|pdftopdf|gstoraster|unsupported|denied|failed|"
                         r"error|cannot|can't|abort|backend.*(fail|error)", re.I)
        e = [l for l in log.splitlines() if pat.search(l)][-25:]
        if e:
            self.f.add_warn("Auffällige CUPS-Meldungen:", "logerr")
            ui.indent("\n".join(e))
            if any("filter failed" in l.lower() for l in e):
                self.f.add_bad("Im Log: 'Filter failed' → ein Druckfilter bricht ab (Ursache steht in den Zeilen davor)")
        else:
            ui.ok("Keine Fehlermeldungen im CUPS-Log")

    # ---- 8 ---------------------------------------------------------------
    def sec_apps(self) -> None:
        import os
        ui.sec("8. Programm-Einstellungen")
        home = self.ctx.home
        ok = home / ".config/okularrc"
        if ok.is_file():
            ui.info("~/.config/okularrc (Druck-/Dreh-relevant):")
            ui.indent("\n".join(f"{i}:{l}" for i, l in enumerate(ok.read_text(errors="replace").splitlines(), 1)
                                if re.search(r"print|orient|rotat|copies|scal", l, re.I)))
        for x in sorted((home / ".config/libreoffice").glob("*/user/registrymodifications.xcu")):
            ui.info(tr('{x} (Druck-relevante Einträge, max. 15):', x=x))
            hits = [l for l in x.read_text(errors="replace").splitlines()
                    if re.search(r"Orientation|Copies|Collate|PrinterName|PrintOptions|PaperOrientation|PaperSize", l, re.I)]
            ui.indent("\n".join(hits[:15]))
        ui.info(tr("Qt/VCL-Umgebung: QT_QPA_PLATFORMTHEME='{v1}' SAL_USE_VCLPLUGIN='{v2}'", v1=os.environ.get('QT_QPA_PLATFORMTHEME', ''), v2=os.environ.get('SAL_USE_VCLPLUGIN', '')))
        self.f.hint("App-Profil testen: soffice -env:UserInstallation=file:///tmp/lo-testprofil --writer (dann Querformat drucken)")
        self.f.hint("Okular mit frischer Config testen: XDG_CONFIG_HOME=$(mktemp -d) okular datei.pdf")
        self.f.hint("Im Okular-/LibreOffice-Druckdialog prüfen: 'Seite automatisch drehen/zentrieren', Ausrichtung, 'An Seite anpassen', Kopien (Sortieren)")

    # ---- 9 Tests -----------------------------------------------------------
    def _job(self, label: str, args: list[str], file: Path) -> None:
        ctx, q = self.ctx, self.q
        r = self.sh.run(["lp", "-d", q, *args, file])
        if "does not exist" in (r.out + r.err):
            time.sleep(4)
            r = self.sh.run(["lp", "-d", q, *args, file])
        print(f"   lp -d {q} {' '.join(args)} → {(r.out + r.err).strip()}")
        m = re.search(r"request id is (\S+)", r.out)
        if not m:
            self.f.add_bad(f"{label}: lp-Befehl fehlgeschlagen")
            return
        cupsutil.wait_job(ctx, q, m[1])

    def do_tests(self) -> None:
        ui.sec("9. Testdrucke (ohne Programme – direkt über CUPS)")
        f, sh = self.f, self.sh
        if not sh.have("lp"):
            ui.warn("lp fehlt – Testdrucke nicht möglich")
            return
        quer, hoch = testpdf.make_test_pdfs(self.ctx.workdir("dg"))
        start = time.strftime("%Y-%m-%d %H:%M:%S")
        debug = self.debug
        if debug:
            if self.priv(["cupsctl", "--debug-logging"]).ok:
                ui.info("CUPS-Debug-Logging vorübergehend eingeschaltet (warte 4 s)")
                time.sleep(4)
            else:
                ui.warn("Debug-Logging nicht möglich (sudo nötig)")
                debug = False
        try:
            print("  T1: Querformat-PDF ohne Zusatzoptionen (so wie ein Programm es sendet)")
            self._job("T1", ["-o", "media=A4"], quer)
            r1 = ui.ask("T1: Seite quer, Text groß + waagrecht lesbar, nichts abgeschnitten? [j/n]")
            print("  T2: Hochformat-PDF mit orientation-requested=4 (CUPS soll Inhalt um 90° drehen)")
            self._job("T2", ["-o", "media=A4", "-o", "orientation-requested=4"], hoch)
            r2 = ui.ask("T2: Text läuft um 90° gedreht entlang der LANGEN Papierkante? [j/n]")
            print("  T3: Hochformat-PDF, 2 Kopien (-n 2)")
            self._job("T3", ["-o", "media=A4", "-n", "2"], hoch)
            r3 = ui.ask("T3: Wie viele Blätter kamen heraus? (erwartet 2)")
        finally:
            if debug:
                self.priv(["cupsctl", "--no-debug-logging"])
                ui.info("CUPS-Debug-Logging wieder ausgeschaltet")
        if debug:
            ui.info("Debug-Auszug der Testaufträge (Optionen, Rotation, Kopien):")
            log = self.jc("-u", "cups", "--since", start, "--no-pager")
            ui.indent("\n".join([l for l in log.splitlines() if re.search(
                r"argv\[5\]|orientation|copies|landscape|rotate|autorot|fit-to|print-scaling|filter failed|pdftopdf", l, re.I)][:40]))

        print(f"\n  {ui.BD}{tr('Auswertung der Testdrucke:')}{ui.N}")
        if ui.is_yes(r1):
            ui.ok("T1: CUPS druckt Querformat direkt korrekt → Ursache im Programm (Druckdialog/Profil/Qt-/GTK-Schicht)")
            f.hint("Querformat geht direkt über CUPS: frisches LibreOffice-/Okular-Profil testen (Abschnitt 8), Dialog-Optionen prüfen.")
        elif r1.strip().lower()[:1] == "n":
            f.add_bad("T1: Querformat wird schon beim direkten Druck über CUPS falsch gedruckt → Ursache in Queue/PPD/Filter/Treiber")
            f.hint("Querformat schon über 'lp' falsch: Filterkette prüfen ('filtertest'), dann Queue/Treiber wechseln.")
        else:
            ui.info("T1: keine Angabe")
        if ui.is_yes(r2):
            ui.ok("T2: Drehung per orientation-requested funktioniert")
        elif r2.strip().lower()[:1] == "n":
            f.add_bad("T2: orientation-requested=4 wird ignoriert → Filter/Treiber dreht nicht (pdftopdf/HPLIP/Drucker-IPP)")
            f.hint("orientation-requested wird ignoriert: Filterkette (pdftopdf, cups-filters, libcupsfilters) prüfen – 'filtertest' bzw. 'matrix'.")
        else:
            ui.info("T2: keine Angabe")
        if r3 == "2":
            ui.ok("T3: 2 Kopien funktionieren direkt über CUPS → Begrenzung kommt vom Programm/Druckdialog")
        elif r3 == "1":
            f.add_bad("T3: nur 1 Blatt trotz -n 2 → Kopien werden auf CUPS-/Treiber-/Drucker-Ebene verschluckt")
            f.hint("Kopien schon über 'lp -n 2' falsch: MaxCopies, cupsManualCopies/cupsMaxCopies, Quota, Filterkette ('filtertest'/'matrix') oder Treiberwechsel.")
        elif not r3:
            ui.info("T3: keine Angabe")
        else:
            ui.warn(tr('T3: unerwartete Blattzahl: {r3}', r3=r3))

    # ---- Zusammenfassung -----------------------------------------------------
    def summary(self) -> None:
        ui.sec(tr("ZUSAMMENFASSUNG"))
        f = self.f
        if f.bad:
            print(f"{ui.R}{ui.BD}{tr('Fehler ({n}):', n=len(f.bad))}{ui.N}")
            for x in f.bad: print(f"  - {x}")
        else:
            print(f"{ui.G}{tr('Keine eindeutigen Fehler gefunden.')}{ui.N}")
        if f.warns:
            print(f"{ui.Y}{ui.BD}{tr('Warnungen ({n}):', n=len(f.warns))}{ui.N}")
            for x in f.warns: print(f"  - {x}")
        print(f"\n{ui.BD}{tr('Wahrscheinliche Ursachen / Empfehlungen (nach Priorität):')}{ui.N}")
        for i, s in enumerate(recommendations(f), 1):
            print(f"  {i}) {tr(s)}")
        if f.hints:
            print(f"\n{ui.BD}{tr('Weitere Hinweise:')}{ui.N}")
            for x in f.hints: print(f"  * {x}")
        print("\n" + tr("Bericht gespeichert: {path}", path=self.report))

    # ---- Ablauf ----------------------------------------------------------------
    def safe(self, fn, *args, default=None):
        """Ein Abschnitt darf scheitern, ohne die ganze Diagnose abzubrechen."""
        try:
            return fn(*args)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            self.f.add_warn(tr("Abschnitt '{v1}' übersprungen: {v2}: {e}", v1=fn.__name__, v2=type(e).__name__, e=e))
            return default

    def main(self) -> None:
        ctx, sh, f = self.ctx, self.sh, self.f
        print(f"{ui.BD}Druck-Diagnose  {time.strftime('%d.%m.%Y %H:%M:%S')}{ui.N}")
        self.safe(self.sec_system)
        self.safe(self.sec_updates)
        if not self.safe(self.sec_services, default=True):
            return self.summary()
        self.safe(self.sec_usb)
        ui.sec("5. Warteschlangen")
        ui.indent(sh.run(["lpstat", "-t"]).out)
        allq = cupsutil.list_queues(ctx)
        if not allq:
            f.add_bad("Keine Druckerwarteschlange eingerichtet")
            f.hint("Drucker einrichten: Befehl 'detect' oder 'repair'")
            return self.summary()
        if self.prn:
            hpq = [self.prn]
        else:
            hpq = [q for q in allq if re.search(r"hp|envy|7640|localhost:600", f"{q} {cupsutil.queue_uri(ctx, q)}", re.I)] or allq
        ui.info(tr("Zu analysierende Queue(s): {names}", names=" ".join(hpq)))
        if len(hpq) > 1:
            f.add_warn(f"Mehrere passende Queues ({' '.join(hpq)}) – wahrscheinlich Doppel-Einrichtung (z. B. HPLIP + IPP/driverless)", "multi")
        for q in hpq:
            self.safe(self.analyze_queue, q)
        d = cupsutil.default_queue(ctx)
        self.q = d if d in hpq else hpq[0]
        self.safe(self.sec_ippusb_direct)
        self.safe(self.sec_cupsconf)
        self.safe(self.sec_logs)
        self.safe(self.sec_apps)
        go = {"yes": True, "no": False}.get(self.tests)
        if go is None:
            print()
            go = ui.is_yes(ui.ask(tr("Testdrucke über Queue '{v1}' durchführen? (3 Aufträge, 4 Blatt A4) [j/N]", v1=self.q)))
        if go:
            self.safe(self.do_tests)
        self.summary()


def run(ctx: Context, queue: str | None = None, tests: str = "ask", debug: bool = False) -> Findings:
    sh = ctx.sh
    if not sh.need("lpstat", "lpoptions"):
        return Findings()
    if not sh.is_root and sh.have("sudo") and ctx.confirm(
            "Für erweiterte Prüfungen (Logs, cupsd.conf, printers.conf) sudo verwenden?"):
        sh.ensure_sudo(False)
    d = Diagnose(ctx, queue or ctx.queue, tests, debug)
    d.report = str(ctx.home / f"druck-diagnose-{time.strftime('%Y%m%d-%H%M%S')}.txt")
    with ui.tee_to(Path(d.report)):
        d.main()
    return d.f
