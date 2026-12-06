"""Queue sauber neu aufbauen: ipp-usb (treiberlos) oder HPLIP (hpcups)."""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from .. import cupsutil, distro, testpdf, ui
from ..context import Context
from ..i18n import tr

MODEL_RE = r"envy[ _-]*7640"


class Repair:
    def __init__(self, ctx: Context, mode: str, qname: str, model_re: str, do_test: bool):
        self.ctx, self.mode, self.qname = ctx, mode, qname
        self.model_re, self.do_test = model_re, do_test
        self.sh = ctx.sh
        self.backup = ctx.home / f"druck-backup-{time.strftime('%Y%m%d-%H%M%S')}"
        self.result_ok: bool | None = None

    # 1 ---------------------------------------------------------------------
    def step_backup(self) -> bool:
        ui.sec("1. Sicherung")
        ctx, sh = self.ctx, self.sh
        if not ctx.dry_run:
            self.backup.mkdir(parents=True, exist_ok=True)
        if sh.run(["tar", "czf", self.backup / "etc-cups.tar.gz", "/etc/cups"], sudo=True, mutating=True).ok:
            ui.ok("/etc/cups gesichert")
        lpo = ctx.home / ".cups/lpoptions"
        if lpo.is_file() and not ctx.dry_run:
            shutil.copy(lpo, self.backup / "lpoptions")
            ui.ok("~/.cups/lpoptions gesichert")
        if not ctx.dry_run:
            (self.backup / "lpstat-t.txt").write_text(sh.run(["lpstat", "-t"]).out)
            pm = distro.get_pm(ctx)
            keys = ["cups", "cups-filters", "libcupsfilters", "libppd", "cups-browsed", "qpdf", "ghostscript",
                    "poppler", "hplip", "ipp-usb", "libreoffice-fresh", "okular"]
            names = list(dict.fromkeys(n for k in keys for n in distro.pkgs_for(pm.family, k)))
            lines = pm.list_installed("|".join(re.escape(n) for n in names)) if names else []
            (self.backup / "pakete.txt").write_text("\n".join(lines) + "\n")
            sh.run(["chown", "-R", ctx.user, self.backup], sudo=True)
        ui.info(tr('Sicherung in: {v1}', v1=self.backup))
        ui.info(tr('Wiederherstellen: sudo systemctl stop cups; sudo tar xzf {v1}/etc-cups.tar.gz '
            '-C /; sudo systemctl start cups', v1=self.backup))
        return True

    # 2 ---------------------------------------------------------------------
    def step_usblp(self) -> None:
        ui.sec("2. Kernelmodul usblp sperren")
        ctx, sh = self.ctx, self.sh
        f = Path("/etc/modprobe.d/no-usblp.conf")
        if f.is_file() and "blacklist usblp" in f.read_text():
            ui.ok(tr('usblp ist bereits gesperrt ({f})', f=f))
        elif ctx.confirm("usblp sperren (blockiert ipp-usb/libusb-Zugriff auf den Drucker)?"):
            if sh.run(["tee", f], sudo=True, input="blacklist usblp\n", mutating=True).ok:
                ui.ok(tr('{f} angelegt', f=f))
        loaded = any(l.startswith("usblp ") for l in Path("/proc/modules").read_text().splitlines())
        if loaded:
            if sh.run(["modprobe", "-r", "usblp"], sudo=True, mutating=True).ok:
                ui.ok("usblp entladen")
            else:
                ui.warn("usblp konnte nicht entladen werden – wirkt nach Neustart bzw. Drucker aus-/einschalten")
        else:
            ui.ok("usblp nicht geladen")

    # 3 ---------------------------------------------------------------------
    def step_packages(self) -> bool:
        ui.sec("3. Pakete")
        pm = distro.get_pm(self.ctx)
        want = ["cups", "cups-filters", "ghostscript", "ipp-usb" if self.mode == "ippusb" else "hplip"]
        missing: list[str] = []
        for key in want:
            if distro.have_pkg(self.ctx, key):
                ui.ok(tr('{key} installiert', key=key))
                continue
            names = distro.installable(self.ctx, [key])
            if names:
                missing += names
            else:
                ui.info(tr('{key} ist in den Paketquellen nicht vorhanden – übersprungen', key=key))
        if missing:
            ui.warn(tr("Fehlt: {names}", names=" ".join(missing)))
            if not distro.can_install(self.ctx):
                ui.warn(tr('Bitte von Hand installieren: {v1}', v1=pm.install_hint(missing) if pm.family != distro.UNKNOWN else ' '.join(missing)))
            elif self.ctx.confirm(f"Fehlende Pakete installieren ({pm.install_hint(missing)})?"):
                if not pm.install(missing):
                    ui.err("Installation fehlgeschlagen")
                    return False
        return True

    # 4 ---------------------------------------------------------------------
    def step_userprefs(self) -> None:
        ui.sec("4. Benutzer-Standardoptionen")
        f = self.ctx.home / ".cups/lpoptions"
        if not f.is_file():
            ui.ok("~/.cups/lpoptions nicht vorhanden")
            return
        ui.info(tr('Inhalt von {f}:', f=f))
        ui.indent(f.read_text())
        if self.ctx.confirm(tr('Datei entfernen (Sicherung liegt in {v1})?', v1=self.backup)):
            if not self.ctx.dry_run:
                f.unlink()
            ui.ok("entfernt")

    # 5 ---------------------------------------------------------------------
    def step_services(self) -> None:
        ui.sec("5. Dienste & alte Queues")
        ctx, sh = self.ctx, self.sh
        sh.run(["systemctl", "enable", "--now", "cups.service"], sudo=True, mutating=True)
        if sh.run(["systemctl", "list-unit-files", "cups.socket"]).ok:
            sh.run(["systemctl", "enable", "--now", "cups.socket"], sudo=True, mutating=True)
        if sh.run(["systemctl", "is-active", "cups-browsed.service"]).out.strip() == "active":
            ui.warn("cups-browsed läuft (erzeugt automatisch zusätzliche Queues)")
            if ctx.confirm("cups-browsed deaktivieren?"):
                if sh.run(["systemctl", "disable", "--now", "cups-browsed.service"], sudo=True, mutating=True).ok:
                    ui.ok("cups-browsed deaktiviert")
        old = [q for q in cupsutil.list_queues(ctx)
               if re.search(r"hp|envy|7640|localhost:600|implicitclass",
                            f"{q} {cupsutil.queue_uri(ctx, q)}", re.I)]
        if not old:
            ui.ok("Keine alten HP-Queues vorhanden")
            return
        ui.info(tr("Gefundene alte HP-Queues: {names}", names=" ".join(old)))
        if ctx.confirm("Diese Queues löschen (werden neu angelegt)?"):
            for q in old:
                if sh.run(["lpadmin", "-x", q], sudo=True, mutating=True).ok:
                    ui.ok(tr('gelöscht: {q}', q=q))

    # 6 ---------------------------------------------------------------------
    def _wait_port(self) -> str | None:
        port = cupsutil.wait_ippusb_port(self.ctx)
        return f"ipp://localhost:{port}/ipp/print" if port else None

    def mode_ippusb(self) -> bool:
        ui.sec("6. Queue anlegen – Modus ippusb (treiberlos)")
        ctx, sh = self.ctx, self.sh
        for a in (["unmask"], ["enable", "--now"], ["restart"]):
            sh.run(["systemctl", *a, "ipp-usb.service"], sudo=True, mutating=True)
        if ctx.dry_run:
            uri = "ipp://localhost:60000/ipp/print"
        else:
            ui.info("Warte auf ipp-usb-Port (Drucker eingeschaltet und per USB verbunden?) ...")
            uri = self._wait_port()
            if not uri:
                ui.warn("ipp-usb hat den Drucker noch nicht übernommen.")
                ui.info("Bitte Drucker AUS- und wieder EINSCHALTEN (oder USB-Kabel kurz abziehen).")
                if not ctx.yes:
                    ui.ask(" Danach Enter drücken ...")
                sh.run(["systemctl", "restart", "ipp-usb.service"], sudo=True)
                uri = self._wait_port()
            if not uri:
                ui.err("ipp-usb liefert keinen Port. Prüfe: journalctl -u ipp-usb -n 40 ; lsusb ; lsmod | grep usblp")
                return False
        ui.ok(tr('ipp-usb erreichbar: {uri}', uri=uri))
        sh.run(["systemctl", "restart", "cups.service"], sudo=True, mutating=True)
        time.sleep(0 if ctx.dry_run else 2)
        r = sh.run(["lpadmin", "-p", self.qname, "-E", "-v", uri, "-m", "everywhere"], sudo=True, mutating=True)
        if not r.ok:
            ui.err(tr('lpadmin fehlgeschlagen: {v1}', v1=r.err.strip()))
            return False
        ui.ok(tr("Queue '{v1}' angelegt (IPP Everywhere über ipp-usb)", v1=self.qname))
        return True

    def mode_hplip(self) -> bool:
        ui.sec("6. Queue anlegen – Modus HPLIP")
        ctx, sh = self.ctx, self.sh
        sh.run(["systemctl", "disable", "--now", "ipp-usb.service"], sudo=True, mutating=True)
        if sh.run(["systemctl", "mask", "ipp-usb.service"], sudo=True, mutating=True).ok:
            ui.ok("ipp-usb deaktiviert und maskiert (verhindert Konflikt mit HPLIP)")
        sh.run(["systemctl", "restart", "cups.service"], sudo=True, mutating=True)
        time.sleep(0 if ctx.dry_run else 2)
        uri = ""
        for attempt in (1, 2):
            uris = [l.split()[1] for l in sh.run(["lpinfo", "-v"], timeout=60).lines
                    if len(l.split()) > 1 and l.split()[1].startswith("hp:")]
            uri = next((u for u in uris if re.search(self.model_re, u, re.I)),
                       uris[0] if uris else "")
            if uri:
                break
            if attempt == 1:
                ui.warn("Kein hp:-Gerät gefunden. Drucker AUS- und wieder EINSCHALTEN.")
                if not ctx.yes:
                    ui.ask(" Danach Enter drücken ...")
                time.sleep(3)
        if not uri:
            ui.err("HPLIP findet den Drucker nicht (lpinfo -v). Prüfe: hp-check -t ; lsusb")
            return False
        ui.ok(tr('HPLIP-Geräte-URI: {uri}', uri=uri))
        models = [l.split()[0] for l in sh.run(["lpinfo", "-m"], timeout=90).lines
                  if re.search(self.model_re, l, re.I)]
        ppd = next((m for m in models if "hpcups" in m.lower()), models[0] if models else "")
        if not ppd:
            ui.err("Keine passende PPD gefunden (lpinfo -m | grep -i envy). Alternativ: sudo hp-setup -i")
            return False
        ui.ok(tr('Treiber (PPD): {ppd}', ppd=ppd))
        r = sh.run(["lpadmin", "-p", self.qname, "-E", "-v", uri, "-m", ppd], sudo=True, mutating=True)
        if not r.ok:
            ui.err(tr('lpadmin fehlgeschlagen: {v1}', v1=r.err.strip()))
            return False
        ui.ok(tr("Queue '{v1}' angelegt (HPLIP/hpcups)", v1=self.qname))
        return True

    # 7 ---------------------------------------------------------------------
    def step_finish(self) -> None:
        ui.sec("7. Queue-Feinschliff & Prüfung")
        ctx, sh, q = self.ctx, self.sh, self.qname
        if sh.run(["lpadmin", "-p", q, "-o", "media=A4"], sudo=True, mutating=True).ok:
            ui.ok("Standardpapier A4")
        if sh.run(["lpadmin", "-d", q], sudo=True, mutating=True).ok:
            ui.ok(tr("'{q}' ist jetzt Standarddrucker", q=q))
        sh.run(["cupsenable", q], sudo=True, mutating=True)
        sh.run(["cupsaccept", q], sudo=True, mutating=True)
        ui.indent(sh.run(["lpstat", "-p", q]).out)
        attrs = cupsutil.ipp_attrs(ctx, f"ipp://localhost:631/printers/{q}")
        for k in ("copies-supported", "copies-default", "orientation-requested-default",
                  "orientation-requested-supported", "print-scaling-default", "printer-state-reasons"):
            if k in attrs:
                print(f"        {k} = {attrs[k]}")
        hi = cupsutil.copies_upper(attrs)
        if hi is None:
            ui.info("copies-supported nicht ermittelbar")
        elif hi <= 1:
            ui.warn(tr('copies-supported = {v1} → Kopien weiterhin auf 1 begrenzt', v1=attrs['copies-supported']))
        else:
            ui.ok(tr('copies-supported = {v1}', v1=attrs['copies-supported']))

    # 8 ---------------------------------------------------------------------
    def step_tests(self) -> None:
        ui.sec("8. Testdrucke (2 Aufträge, insgesamt 3 Blatt A4)")
        ctx, sh, q = self.ctx, self.sh, self.qname
        quer, hoch = testpdf.make_test_pdfs(ctx.workdir("rp"))

        def job(args: list[str], f: Path) -> None:
            r = sh.run(["lp", "-d", q, *args, f])
            if "does not exist" in (r.out + r.err):
                time.sleep(4)
                r = sh.run(["lp", "-d", q, *args, f])
            print("   " + (r.out + r.err).strip())
            m = re.search(r"request id is (\S+)", r.out)
            if m:
                cupsutil.wait_job(ctx, q, m[1])

        job(["-o", "media=A4"], quer)
        r1 = ui.ask(" T1: Seite quer, Text groß + waagrecht lesbar, nichts abgeschnitten? [j/n]")
        job(["-o", "media=A4", "-n", "2"], hoch)
        r3 = ui.ask(" T2: Wie viele Blätter 'TEST HOCHFORMAT' kamen heraus? (erwartet 2)")
        print()
        self.result_ok = True
        if ui.is_yes(r1):
            ui.ok("Querformat korrekt")
        else:
            ui.err("Querformat weiterhin falsch")
            self.result_ok = False
        if r3 == "2":
            ui.ok("2 Kopien korrekt")
        else:
            ui.err(tr('Kopien weiterhin falsch (Blätter: {v1})', v1=r3 or '?'))
            self.result_ok = False

    def final_hints(self) -> None:
        ui.sec("Ergebnis")
        if self.result_ok is True:
            ui.ok(tr("Beide Tests bestanden. In LibreOffice/Okular die Queue '{v1}' wählen "
                '(Programme neu starten).', v1=self.qname))
        elif self.result_ok is False:
            other = "hplip" if self.mode == "ippusb" else "ippusb"
            ui.warn(tr("Nicht alles korrekt im Modus '{v1}'. Nächste Schritte:", v1=self.mode))
            print(tr('   1) Anderen Modus testen:   python -m druck repair -m {other}', other=other))
            print("   2) Zeigen beide Modi dasselbe, liegt es vor dem Treiber in der Filterkette:")
            print("      python -m druck filtertest   (Kopien/Drehung ohne Papier messen)")
            print("      python -m druck matrix       (ältere libcupsfilters 2.1.1 testen)")


def run(ctx: Context, mode: str = "ippusb", qname: str = "Envy7640", model_re: str = MODEL_RE,
        do_test: bool = True) -> int:
    if not ctx.sh.need("lpstat", "lpadmin") or not ctx.sh.ensure_sudo(True):
        return 1
    r = Repair(ctx, mode, qname, model_re, do_test)
    print(f"{ui.BD}{tr('Druck-Reparatur  Modus: {mode}  Queue: {qname}', mode=mode, qname=qname)}{ui.N}")
    if not ctx.confirm("Fortfahren? (Sicherung wird zuerst angelegt)"):
        print("Abgebrochen.")
        return 0
    r.step_backup()
    r.step_usblp()
    if not r.step_packages():
        return 1
    r.step_userprefs()
    r.step_services()
    ok = r.mode_ippusb() if mode == "ippusb" else r.mode_hplip()
    if not ok:
        r.final_hints()
        return 1
    r.step_finish()
    if do_test and not ctx.dry_run and ctx.confirm("Testdrucke jetzt durchführen?"):
        r.step_tests()
    r.final_hints()
    return 0
