"""Drucker-/Auftragsverwaltung: Parser (mit echter CUPS-Ausgabe), Anzeigetexte und Aktionen."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from druck import manager as m                      # noqa: E402
from druck import ui                                 # noqa: E402
from druck.context import Context                    # noqa: E402
from druck.sh import Result                          # noqa: E402

# Echte Ausgabe von `LC_ALL=C lpstat -l -t` (CUPS 2.4), gekürzt um unwichtige Attributzeilen.
LPSTAT = """scheduler is running
system default destination: Buero-HP
device for Buero-HP: socket://127.0.0.1:9
device for Netzwerk-Test: ipp://192.168.1.50/ipp/print
Buero-HP accepting requests since Sat Nov 28 09:47:56 2026
Netzwerk-Test accepting requests since Sat Nov 28 09:46:17 2026
printer Buero-HP now printing Buero-HP-4.  enabled since Sat Nov 28 09:47:56 2026
\tcfFilterChain: universal (PID 1464) exited with no errors.
\tForm mounted:
\tContent types: any
\tDescription: HP ENVY 7640
\tAlerts: none
\tLocation: Arbeitszimmer
\tConnection: direct
\tUsers allowed:
\t\t(all)
printer Netzwerk-Test disabled since Sat Nov 28 09:46:17 2026 -
\tPapierstau (Test)
\tForm mounted:
\tContent types: any
\tDescription: Netzwerk-Test
\tAlerts: paused
\tLocation: 
\tConnection: direct
Netzwerk-Test-1         root              1024   Sat Nov 28 09:46:17 2026
\tAlerts: none
\tqueued for Netzwerk-Test
Netzwerk-Test-3         root              1024   Sat Nov 28 09:46:17 2026
\tAlerts: job-hold-until-specified
\tqueued for Netzwerk-Test
Buero-HP-4              anna              2048   Sat Nov 28 09:47:56 2026
\tAlerts: none
\tqueued for Buero-HP
"""

IPP = """        job-printer-uri (uri) = ipp://localhost:631/printers/Netzwerk-Test
        job-originating-user-name (nameWithoutLanguage) = root
        job-name (nameWithoutLanguage) = Rechnung Oktober.pdf
        job-id (integer) = 1
        job-state (enum) = pending
        -- separator --
        job-printer-uri (uri) = ipp://localhost:631/printers/Netzwerk-Test
        job-id (integer) = 3
        job-state (enum) = pending-held
        -- separator --
        job-printer-uri (uri) = ipp://localhost:631/printers/Buero-HP
        job-name (nameWithoutLanguage) = Brief an Oma.odt
        job-id (integer) = 4
        job-state (enum) = processing
"""


class FakeShell:
    def __init__(self, dry_run=False, results=None, tools=("ipptool",)):
        self.dry_run, self.is_root, self.tools = dry_run, False, set(tools)
        self.calls, self.results, self.sudo_ok = [], list(results or []), True

    def have(self, t): return t in self.tools

    def ensure_sudo(self, required=True): return self.sudo_ok

    def run(self, cmd, *, sudo=False, mutating=False, **kw):
        self.calls.append(([str(c) for c in cmd], sudo))
        if mutating and self.dry_run:
            return Result(0)
        return self.results.pop(0) if self.results else Result(0)


def make_ctx(**kw):
    t = Path(tempfile.mkdtemp())
    return Context(sh=FakeShell(**kw), home=t, tmp=t, user="anna", dry_run=kw.get("dry_run", False))


class TestParse(unittest.TestCase):
    def setUp(self):
        self.s = m.parse_status(LPSTAT)
        self.p = {p.name: p for p in self.s.printers}

    def test_drucker(self):
        self.assertEqual([p.name for p in self.s.printers], ["Buero-HP", "Netzwerk-Test"])
        self.assertEqual(self.s.default, "Buero-HP")
        b, n = self.p["Buero-HP"], self.p["Netzwerk-Test"]
        self.assertEqual((b.state, b.is_default, b.jobs), ("printing", True, 1))
        self.assertEqual((b.description, b.location), ("HP ENVY 7640", "Arbeitszimmer"))
        self.assertEqual(b.uri, "socket://127.0.0.1:9")
        self.assertEqual((n.state, n.reason, n.jobs, n.is_default), ("paused", "Papierstau (Test)", 2, False))
        self.assertEqual(n.alerts, "paused")
        self.assertTrue(n.accepting and b.accepting)

    def test_pausengrund_nur_aus_erster_zeile(self):
        # „Form mounted:“ ist ein bekanntes Attribut und darf nie als Grund gelten
        text = "printer X disabled since Sat Nov 28 09:46:17 2026 -\n\tForm mounted:\n\tAlerts: paused\n"
        self.assertEqual(m.parse_status(text).printers[0].reason, "")

    def test_auftraege(self):
        j = {x.ref: x for x in self.s.jobs}
        self.assertEqual(list(j), ["Netzwerk-Test-1", "Netzwerk-Test-3", "Buero-HP-4"])
        self.assertEqual((j["Netzwerk-Test-1"].printer, j["Netzwerk-Test-1"].number), ("Netzwerk-Test", 1))
        self.assertEqual((j["Buero-HP-4"].user, j["Buero-HP-4"].size), ("anna", 2048))
        self.assertEqual(j["Netzwerk-Test-3"].state, "held")
        self.assertEqual(j["Netzwerk-Test-1"].state, "queued")

    def test_nimmt_keine_auftraege_an(self):
        t = ("X not accepting requests since Sat Nov 28 09:46:17 2026 -\n\treason\n"
             "printer X is idle.  enabled since Sat Nov 28 09:46:17 2026\n")
        p = m.parse_status(t).printers[0]
        self.assertFalse(p.accepting)
        self.assertIn("nimmt keine Aufträge an", m.printer_status_text(p))

    def test_kein_standarddrucker_und_leer(self):
        s = m.parse_status("scheduler is running\nno system default destination\n")
        self.assertEqual((s.printers, s.jobs, s.default), ([], [], ""))

    def test_ipp_jobs(self):
        info = m.parse_ipp_jobs(IPP)
        self.assertEqual(info[("Netzwerk-Test", 1)], ("Rechnung Oktober.pdf", "queued"))
        self.assertEqual(info[("Netzwerk-Test", 3)], ("", "held"))
        self.assertEqual(info[("Buero-HP", 4)], ("Brief an Oma.odt", "printing"))


class TestTexte(unittest.TestCase):
    def test_status_und_anschluss(self):
        self.assertEqual(m.printer_status_text(m.Printer("a", state="idle")), "Bereit")
        self.assertEqual(m.printer_status_text(m.Printer("a", state="paused", reason="Paused")), "Pausiert")
        self.assertEqual(m.connection_text("usb://HP/Envy"), "USB")
        self.assertEqual(m.connection_text("ipp://localhost:60000/ipp/print"), "USB (ipp-usb)")
        self.assertEqual(m.connection_text("ipp://10.0.0.5/ipp/print"), "Netzwerk")
        self.assertEqual(m.connection_text("dnssd://Drucker._ipp._tcp.local/"), "Netzwerk")
        self.assertEqual(m.connection_text("cups-pdf:/"), "PDF-Datei")
        self.assertEqual(m.connection_text(""), "–")

    def test_groesse_und_zeit(self):
        self.assertEqual(m.format_size(10), "10 B")
        self.assertEqual(m.format_size(1536), "1,5 KB")
        self.assertEqual(m.format_size(3 * 1024 * 1024), "3,0 MB")
        self.assertEqual(m.format_when("Sat Nov 28 09:46:17 2026"), "28.11. 09:46")
        self.assertEqual(m.format_when("irgendwas"), "irgendwas")

    def test_auftragsstatus(self):
        paused = [m.Printer("P", state="paused")]
        self.assertEqual(m.job_status_text(m.Job("P-1", "P", 1), paused), "Wartet (Drucker pausiert)")
        self.assertEqual(m.job_status_text(m.Job("P-1", "P", 1, state="held"), paused), "Angehalten")
        self.assertEqual(m.job_status_text(m.Job("P-1", "P", 1, state="printing"), []), "Druckt")


class TestSnapshot(unittest.TestCase):
    def test_ok_mit_ipp_anreicherung(self):
        ctx = make_ctx(results=[Result(0, LPSTAT), Result(0, IPP)])
        snap = m.snapshot(ctx)
        self.assertEqual(snap.error, "")
        j = {x.ref: x for x in snap.jobs}
        self.assertEqual(j["Netzwerk-Test-1"].title, "Rechnung Oktober.pdf")
        self.assertEqual(j["Buero-HP-4"].state, "printing")
        self.assertEqual(j["Netzwerk-Test-3"].state, "held")
        self.assertEqual(ctx.sh.calls[0][0], ["lpstat", "-l", "-t"])
        self.assertEqual(ctx.sh.calls[1][0][:3], ["ipptool", "-tv", "ipp://localhost/"])

    def test_ohne_ipptool_bleibt_lpstat(self):
        ctx = make_ctx(results=[Result(0, LPSTAT)], tools=())
        snap = m.snapshot(ctx)
        self.assertEqual(len(snap.jobs), 3)
        self.assertEqual(len(ctx.sh.calls), 1)

    def test_cups_nicht_erreichbar(self):
        snap = m.snapshot(make_ctx(results=[Result(1, "", "lpstat: Unable to connect to server: Connection refused")]))
        self.assertIn("CUPS", snap.error)
        self.assertIn("Connection refused", snap.error)

    def test_cups_gestoppt_lpstat_meldet_rc_null(self):
        # Echtes Verhalten: „scheduler is not running“ mit Rückgabewert 0 – darf nicht „kein Drucker“ heißen
        snap = m.snapshot(make_ctx(results=[Result(0, "scheduler is not running\n")]))
        self.assertIn("CUPS läuft nicht", snap.error)
        self.assertEqual(snap.printers, [])
        self.assertEqual(m.assess(snap).level, "err")

    def test_lpstat_fehlt(self):
        snap = m.snapshot(make_ctx(results=[Result(127, "", "Programm nicht gefunden: lpstat")]))
        self.assertIn("cups", snap.error)


class TestAktionen(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)

    def cmds(self, ctx): return [c for c, _ in ctx.sh.calls]

    def test_befehle(self):
        ctx = make_ctx()
        self.assertTrue(m.set_default(ctx, "A"))
        self.assertTrue(m.set_enabled(ctx, "A", False))
        self.assertTrue(m.set_enabled(ctx, "A", True))
        self.assertTrue(m.delete_printer(ctx, "A"))
        self.assertTrue(m.cancel_job(ctx, "A-3"))
        self.assertTrue(m.cancel_all(ctx, ["A", "B"]))
        self.assertTrue(m.hold_job(ctx, "A-3", True))
        self.assertTrue(m.hold_job(ctx, "A-3", False))
        self.assertTrue(m.print_testpage(ctx, "A"))
        c = self.cmds(ctx)
        self.assertEqual(c[0], ["lpoptions", "-d", "A"])
        self.assertEqual(c[1], ["cupsdisable", "A"])
        self.assertEqual(c[2], ["cupsenable", "A"])
        self.assertEqual(c[3], ["lpadmin", "-x", "A"])
        self.assertEqual(c[4], ["cancel", "A-3"])
        self.assertEqual(c[5:7], [["cancel", "-a", "A"], ["cancel", "-a", "B"]])
        self.assertEqual(c[7], ["lp", "-i", "A-3", "-H", "hold"])
        self.assertEqual(c[8], ["lp", "-i", "A-3", "-H", "resume"])
        self.assertEqual(c[9][:4], ["lp", "-d", "A", "-t"])
        self.assertTrue(c[9][-1].endswith("hoch.pdf"))

    def test_trockenlauf_aendert_nichts(self):
        ctx = make_ctx(dry_run=True)
        self.assertTrue(m.delete_printer(ctx, "A"))
        self.assertEqual(len(ctx.sh.calls), 1)               # nur der (nicht ausgeführte) Befehl

    def test_sudo_wiederholung_bei_fehlenden_rechten(self):
        ctx = make_ctx(results=[Result(1, "", "cupsdisable: Forbidden"), Result(0)])
        self.assertTrue(m.set_enabled(ctx, "A", False))
        self.assertEqual([s for _, s in ctx.sh.calls], [False, True])

    def test_kein_sudo_bei_anderem_fehler(self):
        ctx = make_ctx(results=[Result(1, "", "cupsdisable: Operation failed: client-error-not-found")])
        self.assertFalse(m.set_enabled(ctx, "A", False))
        self.assertEqual(len(ctx.sh.calls), 1)

    def test_sudo_abgelehnt(self):
        ctx = make_ctx(results=[Result(1, "", "lpadmin: Forbidden")])
        ctx.sh.sudo_ok = False
        self.assertFalse(m.delete_printer(ctx, "A"))
        self.assertEqual(len(ctx.sh.calls), 1)


IPP_PRINTER = """        printer-make-and-model (textWithoutLanguage) = HP ENVY 7640 Series
        printer-state (enum) = idle
        printer-state-reasons (1setOf keyword) = marker-supply-low-warning,media-empty-error,none
        marker-colors (1setOf nameWithoutLanguage) = #000000,#00FFFF,#FF00FF,#FFFF00,#xyz
        marker-levels (1setOf integer) = 80,45,12,-1,-3
        marker-names (1setOf nameWithoutLanguage) = Black Ink,Cyan Ink,Magenta Ink,Yellow Ink,Waste
        marker-types (1setOf keyword) = ink-cartridge,ink-cartridge,ink-cartridge,ink-cartridge,waste-ink
"""

LPOPTIONS = """PageSize/Media Size: Letter Legal *A4 A5 Custom.WIDTHxHEIGHT
InputSlot/Media Source: *Default Upper Manual
Duplex/2-Sided Printing: *None DuplexNoTumble DuplexTumble
Resolution/Output Resolution: 300dpi *600dpi
ColorModel/Color Mode: *RGB Gray
Option1/Duplexer: *False True
Einzeloption/Nur eine: *X
"""


class TestDetails(unittest.TestCase):
    def test_fuellstaende_und_hinweise(self):
        d = m.parse_printer_attrs(IPP_PRINTER)
        self.assertEqual(d.model, "HP ENVY 7640 Series")
        self.assertEqual([(x.name, x.level, x.color, x.kind) for x in d.markers][:2],
                         [("Black Ink", 80, "#000000", "ink-cartridge"), ("Cyan Ink", 45, "#00FFFF", "ink-cartridge")])
        self.assertEqual(d.markers[4].color, "")                       # ungültige Farbe -> leer
        self.assertEqual(d.reasons, [("warn", "Tinte oder Toner geht zur Neige"),
                                     ("err", "Papier ist leer – bitte Papier nachlegen")])
        self.assertEqual(d.error, "")

    def test_fuellstand_ausblenden(self):
        d = m.parse_printer_attrs(IPP_PRINTER, hide_levels=True)
        self.assertEqual(d.markers, [])
        self.assertTrue(d.levels_hidden)
        self.assertEqual(d.reasons, [])                      # Papier-/Tintenhinweise entfallen
        self.assertEqual(m.fill_text(d), "ausgeblendet")
        self.assertTrue(m.parse_printer_attrs(IPP_PRINTER).markers)   # ohne Option unverändert

    def test_ausblenden_laesst_stau_stehen(self):
        txt = "printer-state-reasons (1setOf keyword) = media-jam-error,media-empty-report\n"
        d = m.parse_printer_attrs(txt, hide_levels=True)
        self.assertEqual([x[1] for x in d.reasons], ["Papierstau – bitte Stau beseitigen"])

    def test_ausblenden_umschalten(self):
        ctx = make_ctx()
        self.assertFalse(m.levels_hidden(ctx, "A"))
        self.assertTrue(m.toggle_levels_hidden(ctx, "A"))
        self.assertTrue(m.levels_hidden(ctx, "A"))
        self.assertFalse(m.levels_hidden(ctx, "B"))
        self.assertFalse(m.toggle_levels_hidden(ctx, "A"))
        self.assertFalse(m.levels_hidden(ctx, "A"))

    def test_marker_texte(self):
        self.assertEqual(m.marker_text(m.Marker("a", 45)), "45 %")
        self.assertEqual(m.marker_text(m.Marker("a", -1)), "unbekannt")
        self.assertEqual(m.marker_text(m.Marker("a", -3)), "noch vorhanden")
        self.assertEqual(m.marker_text(m.Marker("a", 250)), "100 %")
        self.assertIn("voll", m.marker_note(m.Marker("w", 90, kind="waste-ink")))
        self.assertEqual(m.marker_note(m.Marker("b", 90, kind="ink-cartridge")), "")

    def test_hinweis_klartext(self):
        self.assertIsNone(m.reason_text("none"))
        self.assertEqual(m.reason_text("media-jam-error"), ("err", "Papierstau – bitte Stau beseitigen"))
        self.assertEqual(m.reason_text("offline-report")[0], "warn")
        self.assertEqual(m.reason_text("media-empty-report")[0], "info")
        self.assertIn("Papiersensor", m.reason_text("media-empty-report")[1])
        self.assertEqual(m.reason_text("media-empty")[0], "warn")
        self.assertEqual(m.reason_text("media-empty-warning")[0], "warn")
        self.assertEqual(m.reason_text("paused"), ("warn", "Drucker ist pausiert"))
        sev, text = m.reason_text("irgendwas-neues-warning")
        self.assertEqual(sev, "warn")
        self.assertIn("irgendwas-neues-warning", text)

    def test_leere_antwort_ist_fehler(self):
        self.assertTrue(m.parse_printer_attrs("").error)

    def test_fetch_ohne_ipptool(self):
        d = m.fetch_details(make_ctx(tools=()), "A")
        self.assertIn("ipptool", d.error)

    def test_fetch_liest_trotz_rc_ungleich_null(self):
        # CUPS meldet „ignorierte Attribute“ als FAIL (rc 1) – die Daten müssen trotzdem ankommen
        ctx = make_ctx(results=[Result(1, IPP_PRINTER, "")])
        d = m.fetch_details(ctx, "Mein-Drucker")
        self.assertEqual(len(d.markers), 5)
        self.assertEqual(ctx.sh.calls[0][0][:3], ["ipptool", "-tv", "ipp://localhost/printers/Mein-Drucker"])


class TestOptionen(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)
        self.o = {x.key: x for x in m.parse_options(LPOPTIONS)}

    def test_bekannte_optionen_mit_klartext(self):
        self.assertEqual(list(self.o), ["PageSize", "InputSlot", "Duplex", "Resolution", "ColorModel"])
        self.assertEqual(self.o["Duplex"].label, "Beidseitig drucken")
        self.assertEqual(self.o["Duplex"].current, "None")
        self.assertEqual([c[1] for c in self.o["Duplex"].choices],
                         ["Nein (einseitig)", "Ja – an der langen Kante wenden", "Ja – an der kurzen Kante wenden"])

    def test_aktuelle_werte_und_custom(self):
        self.assertEqual(self.o["PageSize"].current, "A4")
        self.assertNotIn("Custom.WIDTHxHEIGHT", [c[0] for c in self.o["PageSize"].choices])
        self.assertEqual([c[1] for c in self.o["Resolution"].choices], ["300 dpi", "600 dpi"])
        self.assertEqual([c[1] for c in self.o["ColorModel"].choices], ["Farbe", "Graustufen"])
        self.assertEqual(self.o["InputSlot"].choices[0], ("Default", "Automatisch"))

    def test_unbekannte_und_einwertige_optionen_fehlen(self):
        self.assertNotIn("Option1", self.o)
        self.assertNotIn("Einzeloption", self.o)

    def test_get_options_bei_fehler_leer(self):
        self.assertEqual(m.get_options(make_ctx(results=[Result(1, "", "boom")]), "A"), [])
        ctx = make_ctx(results=[Result(0, LPOPTIONS)])
        self.assertEqual(len(m.get_options(ctx, "A")), 5)
        self.assertEqual(ctx.sh.calls[0][0], ["lpoptions", "-p", "A", "-l"])

    def test_set_options_benutzerkonto_und_alle(self):
        ctx = make_ctx()
        self.assertTrue(m.set_options(ctx, "A", {"Duplex": "DuplexNoTumble", "PageSize": "A4"}))
        self.assertEqual(ctx.sh.calls[0], (["lpoptions", "-p", "A", "-o", "Duplex=DuplexNoTumble", "-o", "PageSize=A4"], False))
        ctx = make_ctx()
        self.assertTrue(m.set_options(ctx, "A", {"Duplex": "None"}, system_wide=True))
        self.assertEqual(ctx.sh.calls[0][0], ["lpadmin", "-p", "A", "-o", "Duplex=None"])

    def test_set_options_ohne_aenderung_und_trockenlauf(self):
        ctx = make_ctx()
        self.assertTrue(m.set_options(ctx, "A", {}))
        self.assertEqual(ctx.sh.calls, [])
        ctx = make_ctx(dry_run=True)
        self.assertTrue(m.set_options(ctx, "A", {"PageSize": "A4"}))
        self.assertEqual(len(ctx.sh.calls), 1)


IPP_PROBE = "        printer-make-and-model (textWithoutLanguage) = Brother HL-L2350\n        printer-state (enum) = idle\n"


class TestHinzufuegen(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)

    def test_adresse_normalisieren(self):
        n = m.normalize_uri
        self.assertEqual(n("192.168.1.50"), "ipp://192.168.1.50/ipp/print")
        self.assertEqual(n(" drucker.local "), "ipp://drucker.local/ipp/print")
        self.assertEqual(n("10.0.0.5/ipp/print"), "ipp://10.0.0.5/ipp/print")
        self.assertEqual(n("[fe80::1]"), "ipp://[fe80::1]/ipp/print")
        self.assertEqual(n("socket://1.2.3.4:9100"), "socket://1.2.3.4:9100")
        self.assertEqual(n("ipps://x/ipp/print"), "ipps://x/ipp/print")
        for bad in ("", "a b", "ftp://x", "ipp://", "x;rm -rf"):
            self.assertIsNone(n(bad), bad)

    def test_erfolg_mit_standard(self):
        # lpstat (Name frei) -> ipptool-Probe -> lpadmin -> lpoptions
        ctx = make_ctx(results=[Result(1, "", "lpstat: Unknown destination"), Result(0, IPP_PROBE)])
        self.assertTrue(m.add_network_printer(ctx, "Brother", "192.168.1.50", make_default=True))
        c = self.cmds(ctx)
        self.assertEqual(c[0], ["lpstat", "-p", "Brother"])
        self.assertEqual(c[1][:3], ["ipptool", "-tv", "ipp://192.168.1.50/ipp/print"])
        self.assertEqual(c[2], ["lpadmin", "-p", "Brother", "-E", "-v", "ipp://192.168.1.50/ipp/print",
                                "-m", "everywhere", "-o", "media=A4"])
        self.assertEqual(c[3], ["lpoptions", "-d", "Brother"])

    def cmds(self, ctx): return [c for c, _ in ctx.sh.calls]

    def test_unerreichbar_bricht_vor_lpadmin_ab(self):
        ctx = make_ctx(results=[Result(1), Result(1, "", "Unable to connect")])
        self.assertFalse(m.add_network_printer(ctx, "X", "10.9.9.9"))
        self.assertFalse(any(c[0] == "lpadmin" for c in self.cmds(ctx)))

    def test_name_vergeben_oder_ungueltig(self):
        ctx = make_ctx(results=[Result(0, "printer X is idle")])
        self.assertFalse(m.add_network_printer(ctx, "X", "10.0.0.1"))
        self.assertEqual(len(ctx.sh.calls), 1)                          # nur die Namensprüfung
        ctx = make_ctx()
        self.assertFalse(m.add_network_printer(ctx, "mit leer", "10.0.0.1"))
        self.assertFalse(m.add_network_printer(ctx, "ok", "kaputt adresse"))
        self.assertEqual(ctx.sh.calls, [])

    def test_socket_ohne_probe(self):
        ctx = make_ctx(results=[Result(1)])
        self.assertTrue(m.add_network_printer(ctx, "Jet", "socket://10.0.0.7:9100"))
        self.assertNotIn("ipptool", [c[0] for c in self.cmds(ctx)])

    def test_trockenlauf(self):
        ctx = make_ctx(dry_run=True, results=[Result(1), Result(0, IPP_PROBE)])
        self.assertTrue(m.add_network_printer(ctx, "T", "10.0.0.2"))
        self.assertEqual(self.cmds(ctx)[2][0], "lpadmin")               # wird nur angezeigt, nicht ausgeführt


class TestAmpel(unittest.TestCase):
    def snap(self, printers, jobs=()):
        return m.Snapshot(printers=list(printers), jobs=list(jobs), default="A", stamp=1.0)

    def test_alles_gut(self):
        a = m.assess(self.snap([m.Printer("A", state="idle")]))
        self.assertEqual((a.level, a.headline), ("ok", "Alles in Ordnung"))
        self.assertEqual(a.items, ["1 Drucker, keine offenen Aufträge"])
        a = m.assess(self.snap([m.Printer("A", state="idle"), m.Printer("B", state="idle")], [m.Job("A-1", "A", 1)]))
        self.assertEqual(a.items, ["2 Drucker, 1 offener Auftrag"])

    def test_dienst_nicht_erreichbar_und_kein_drucker(self):
        a = m.assess(m.Snapshot(error="Der Druckdienst CUPS ist nicht erreichbar."))
        self.assertEqual(a.level, "err")
        self.assertTrue(any("CUPS neu starten" in t for t in a.items))
        a = m.assess(self.snap([]))
        self.assertEqual((a.level, a.headline), ("warn", "Es ist noch kein Drucker eingerichtet"))

    def test_pausiert_mit_wartenden_auftraegen(self):
        p = m.Printer("A", state="paused", reason="Papierstau")
        a = m.assess(self.snap([p], [m.Job("A-1", "A", 1), m.Job("A-2", "A", 2)]))
        self.assertEqual(a.level, "warn")
        self.assertIn("„A“ ist pausiert (Papierstau); 2 Aufträge warten", a.items[0])
        self.assertIn("Fortsetzen", a.items[0])
        a = m.assess(self.snap([m.Printer("A", state="paused", reason="Paused")], [m.Job("A-1", "A", 1)]))
        self.assertIn("ist pausiert; 1 Auftrag wartet", a.items[0])

    def test_angehalten_und_nimmt_nicht_an(self):
        a = m.assess(self.snap([m.Printer("A", accepting=False)], [m.Job("A-1", "A", 1, state="held")]))
        texts = " | ".join(a.items)
        self.assertIn("nimmt keine neuen Aufträge an", texts)
        self.assertIn("1 Auftrag ist angehalten", texts)

    def test_details_fliessen_ein_fehler_zuerst(self):
        d = m.Details(markers=[m.Marker("Schwarz", 8, "", "ink-cartridge"), m.Marker("Cyan", 0, "", "ink-cartridge"),
                               m.Marker("Rest", 95, "", "waste-ink"), m.Marker("Gelb", 50), m.Marker("X", -1)],
                      reasons=[("err", "Papierstau – bitte Stau beseitigen"), ("info", "Nur Info"),
                               ("warn", "Drucker ist pausiert")])
        a = m.assess(self.snap([m.Printer("A", state="paused")]), {"A": d, "Fremd": d})
        self.assertEqual(a.level, "err")
        self.assertEqual(a.headline, "Es gibt ein Problem")
        self.assertIn("Papierstau", a.items[0])                                   # Fehler stehen vorn
        joined = " | ".join(a.items)
        self.assertIn("Schwarz ist fast leer (8 %)", joined)
        self.assertIn("Cyan ist leer", joined)
        self.assertIn("Rest ist fast voll (95 %)", joined)
        self.assertNotIn("Nur Info", joined)
        self.assertNotIn("Gelb", joined)
        self.assertEqual(joined.count("pausiert"), 1)                             # nicht doppelt gemeldet
        self.assertNotIn("Fremd", joined)


class TestNeustart(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)

    def test_neustart_mit_sudo(self):
        ctx = make_ctx(results=[Result(0), Result(0, "scheduler is running")], tools=("systemctl",))
        self.assertTrue(m.restart_cups(ctx))
        self.assertEqual(ctx.sh.calls[0], (["systemctl", "restart", "cups.service"], True))
        self.assertEqual(ctx.sh.calls[1][0], ["lpstat", "-r"])

    def test_ohne_systemctl_und_ohne_sudo(self):
        self.assertFalse(m.restart_cups(make_ctx(tools=())))
        ctx = make_ctx(tools=("systemctl",))
        ctx.sh.sudo_ok = False
        self.assertFalse(m.restart_cups(ctx))
        self.assertEqual(ctx.sh.calls, [])

    def test_fehler_und_trockenlauf(self):
        ctx = make_ctx(results=[Result(1, "", "Failed to restart cups.service")], tools=("systemctl",))
        self.assertFalse(m.restart_cups(ctx))
        ctx = make_ctx(dry_run=True, tools=("systemctl",))
        self.assertTrue(m.restart_cups(ctx))
        self.assertEqual(len(ctx.sh.calls), 1)


class TestUmbenennen(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)
        self.ppd = Path(tempfile.mkdtemp())
        (self.ppd / "Buero-HP.ppd").write_text("*PPD-Adobe")

    def ctx(self, extra=(), **kw):
        # Antworten in Reihenfolge: lpstat -p <neu> (frei = rc 1), lpstat -l -t (ohne ipptool nur ein Aufruf)
        return make_ctx(results=[Result(1), Result(0, LPSTAT), *extra], tools=(), **kw)

    def cmds(self, ctx): return [c for c, _ in ctx.sh.calls]

    def test_erfolg_mit_standard_und_auftraegen(self):
        ctx = self.ctx()
        self.assertTrue(m.rename_printer(ctx, "Buero-HP", "Buero-Neu", ppd_dir=self.ppd))
        c = self.cmds(ctx)[2:]                                # ohne die beiden Leseaufrufe
        self.assertEqual(c[0], ["lpadmin", "-p", "Buero-Neu", "-E", "-v", "socket://127.0.0.1:9",
                                "-P", str(self.ppd / "Buero-HP.ppd"), "-D", "HP ENVY 7640", "-L", "Arbeitszimmer"])
        self.assertEqual(c[1], ["lpmove", "Buero-HP", "Buero-Neu"])
        self.assertEqual(c[2], ["lpadmin", "-d", "Buero-Neu"])
        self.assertEqual(c[3], ["lpoptions", "-d", "Buero-Neu"])
        self.assertEqual(c[4], ["lpadmin", "-x", "Buero-HP"])
        self.assertEqual(c[5], ["lpoptions", "-x", "Buero-HP"])
        self.assertTrue(all(sudo for (_, sudo) in ctx.sh.calls[2:5]))          # Verwaltungsbefehle mit sudo

    def test_pausierter_drucker_bleibt_pausiert_treiberlos_ohne_ppd(self):
        ctx = self.ctx()
        self.assertTrue(m.rename_printer(ctx, "Netzwerk-Test", "Netz2", ppd_dir=self.ppd))
        c = self.cmds(ctx)[2:]
        self.assertEqual(c[0][:7], ["lpadmin", "-p", "Netz2", "-E", "-v", "ipp://192.168.1.50/ipp/print", "-m"])
        self.assertEqual(c[0][7], "everywhere")
        self.assertIn(["lpmove", "Netzwerk-Test", "Netz2"], c)
        self.assertIn(["cupsdisable", "Netz2"], c)
        self.assertNotIn(["lpadmin", "-d", "Netz2"], c)                          # war nicht Standard
        self.assertEqual(c[-2], ["lpadmin", "-x", "Netzwerk-Test"])

    def test_ohne_ppd_und_nicht_ipp_wird_abgelehnt(self):
        ctx = self.ctx()
        self.assertFalse(m.rename_printer(ctx, "Buero-HP", "Neu", ppd_dir=Path(tempfile.mkdtemp())))
        self.assertFalse(any(c[0] == "lpadmin" for c in self.cmds(ctx)))

    def test_neuer_drucker_scheitert_nichts_wird_geloescht(self):
        ctx = self.ctx(extra=[Result(1, "", "lpadmin: Bad device-uri")])
        self.assertFalse(m.rename_printer(ctx, "Buero-HP", "Neu", ppd_dir=self.ppd))
        self.assertFalse(any(c[:2] == ["lpadmin", "-x"] for c in self.cmds(ctx)))

    def test_verschieben_scheitert_alter_drucker_bleibt(self):
        ctx = self.ctx(extra=[Result(0), Result(1, "", "lpmove: Forbidden")])
        self.assertFalse(m.rename_printer(ctx, "Buero-HP", "Neu", ppd_dir=self.ppd))
        self.assertFalse(any(c[:2] == ["lpadmin", "-x"] for c in self.cmds(ctx)))

    def test_pruefungen(self):
        ctx = make_ctx(tools=())
        self.assertFalse(m.rename_printer(ctx, "A", "mit leer"))
        self.assertFalse(m.rename_printer(ctx, "A", "A"))
        self.assertEqual(ctx.sh.calls, [])
        ctx = make_ctx(results=[Result(0, "printer X is idle")], tools=())            # Name schon vergeben
        self.assertFalse(m.rename_printer(ctx, "A", "X"))
        ctx = self.ctx()
        self.assertFalse(m.rename_printer(ctx, "GibtsNicht", "Neu", ppd_dir=self.ppd))

    def test_ohne_sudo_und_trockenlauf(self):
        ctx = self.ctx()
        ctx.sh.sudo_ok = False
        self.assertFalse(m.rename_printer(ctx, "Buero-HP", "Neu", ppd_dir=self.ppd))
        self.assertFalse(any(c[0] == "lpadmin" for c in self.cmds(ctx)))
        ctx = self.ctx(dry_run=True)
        self.assertTrue(m.rename_printer(ctx, "Buero-HP", "Neu", ppd_dir=self.ppd))


class TestAutostartFuellstandBericht(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)

    def test_autostart_parsen(self):
        self.assertEqual(m.parse_enabled("enabled\nenabled\n"), "enabled")
        self.assertEqual(m.parse_enabled("static\ndisabled\n"), "enabled")      # Socket aktiv reicht
        self.assertEqual(m.parse_enabled("disabled\ndisabled\n"), "disabled")
        self.assertEqual(m.parse_enabled("masked\ndisabled"), "disabled")
        self.assertEqual(m.parse_enabled(""), "")
        self.assertEqual(m.parse_enabled("Failed to get unit file state"), "")

    def test_autostart_zustand_und_aktivieren(self):
        ctx = make_ctx(results=[Result(1, "disabled\ndisabled\n")], tools=("systemctl",))
        self.assertEqual(m.autostart_state(ctx), "disabled")
        self.assertEqual(ctx.sh.calls[0][0], ["systemctl", "is-enabled", "cups.service", "cups.socket"])
        self.assertEqual(m.autostart_state(make_ctx(tools=())), "")
        ctx = make_ctx(tools=("systemctl",))
        self.assertTrue(m.enable_autostart(ctx))
        self.assertEqual(ctx.sh.calls[0], (["systemctl", "enable", "cups.service"], True))
        ctx = make_ctx(tools=("systemctl",)); ctx.sh.sudo_ok = False
        self.assertFalse(m.enable_autostart(ctx))
        self.assertFalse(m.enable_autostart(make_ctx(tools=())))

    def test_ampel_meldet_fehlenden_autostart(self):
        snap = m.Snapshot(printers=[m.Printer("A", state="idle")], autostart="disabled", stamp=1.0)
        a = m.assess(snap)
        self.assertEqual(a.level, "warn")
        self.assertIn("Beim Start aktivieren", a.items[0])
        snap.autostart = "enabled"
        self.assertEqual(m.assess(snap).level, "ok")
        snap.autostart = ""                                                         # unbekannt: keine Warnung
        self.assertEqual(m.assess(snap).level, "ok")

    def test_fuellstand_kurztext(self):
        self.assertEqual(m.fill_text(None), "…")
        self.assertEqual(m.fill_text(m.Details()), "–")
        self.assertEqual(m.fill_text(m.Details(markers=[m.Marker("X", -1)])), "–")
        d = m.Details(markers=[m.Marker("Schwarz", 80, kind="ink-cartridge"), m.Marker("Cyan", 45, kind="ink-cartridge"),
                               m.Marker("Rest", 5, kind="waste-ink")])
        self.assertEqual(m.fill_text(d), "45 % Cyan")
        self.assertEqual(m.lowest_marker(d).name, "Cyan")
        self.assertEqual(m.fill_text(m.Details(markers=[m.Marker("Z", 300)])), "100 % Z")

    def test_bericht_inhalt_und_datenschutz(self):
        t = Path(tempfile.mkdtemp())
        ctx = Context(sh=FakeShell(results=[Result(0, "Linux 6.1"), Result(0, "cups 2.4.12-1\nfoo 1.0\nhplip 3.24-1\n"),
                                            Result(0, "Nov 29 10:00:00 pc cupsd[1]: Fehler bei anna in " + str(t) + "/x")],
                                tools=("pacman", "journalctl")),
                      home=t, tmp=t, user="anna")
        snap = m.Snapshot(
            printers=[m.Printer("Buero", state="paused", reason="Papierstau", uri="ipp://192.168.1.5/ipp/print",
                                is_default=True, jobs=1, description="HP Envy", location="Büro")],
            jobs=[m.Job("Buero-3", "Buero", 3, user="anna", size=2048, when="Sat Nov 28 09:46:17 2026",
                        title="Geheime Kündigung.pdf")],
            default="Buero", stamp=1.0, autostart="disabled")
        d = {"Buero": m.Details(markers=[m.Marker("Schwarz", 12, "#000000", "ink-cartridge")], model="HP Envy 7640",
                                reasons=[("err", "Papierstau – bitte Stau beseitigen")])}
        r = m.build_report(ctx, snap, d)
        for must in ("Es gibt ein Problem", "Buero  [Standard]", "Pausiert (Papierstau)", "ipp://192.168.1.5/ipp/print",
                     "Füllstand:  Schwarz: 12 %", "Papierstau – bitte Stau beseitigen", "Buero-3: Wartet (Drucker pausiert)",
                     "cups 2.4.12-1", "hplip 3.24-1", "Autostart: NEIN", "Kernel:    Linux 6.1"):
            self.assertIn(must, r)
        self.assertNotIn("foo 1.0", r)                                              # nur relevante Pakete
        self.assertNotIn("Geheime Kündigung", r)                                    # keine Dokumentnamen
        self.assertNotIn("anna", r)                                                 # Benutzername unkenntlich
        self.assertNotIn(str(t), r)                                                 # Home-Pfad unkenntlich
        self.assertIn("<benutzer>", r)
        self.assertIn("vor dem Weitergeben prüfen", r)

    def test_bericht_ohne_pacman_journalctl_und_leer(self):
        r = m.build_report(make_ctx(tools=()), m.Snapshot(stamp=1.0))
        self.assertIn("(keine)", r)
        self.assertIn("kein Paketmanager erkannt", r)
        self.assertIn("journalctl nicht verfügbar", r)
        self.assertIn("Es ist noch kein Drucker eingerichtet", r)


if __name__ == "__main__":
    unittest.main()
