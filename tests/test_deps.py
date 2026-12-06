"""Abhängigkeiten: Erkennung, Installationsangebot beim Start, Merken von Ablehnungen, tkinter-Sonderfall."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from druck import cli, deps, settings, startup, ui    # noqa: E402
from druck.context import Context                      # noqa: E402
from druck.sh import Result                            # noqa: E402

ALL_CMDS = {c for d in deps.DEPS for c in d.commands}


class DepsShell:
    """Nachgebaute Shell mit Zustand: welche Programme/Pakete vorhanden sind; pacman -S „installiert“."""

    def __init__(self, tools=(), pkgs=None, arch=True, dry_run=False, install_rc=0):
        self.tools = set(tools) | ({"pacman"} if arch else set())
        self.pkgs = dict(pkgs or {})
        self.dry_run, self.is_root, self.install_rc = dry_run, False, install_rc
        self.live_calls, self.calls = [], []
        self.on_install = None

    def have(self, t): return t in self.tools

    def ensure_sudo(self, required=True): return True

    def run(self, cmd, **kw):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        if cmd[:2] == ["pacman", "-Q"]:
            v = self.pkgs.get(cmd[2])
            return Result(0, f"{cmd[2]} {v}") if v else Result(1, "", "Fehler: Paket nicht gefunden")
        return Result(0)

    def run_live(self, cmd, *, sudo=False, mutating=True):
        cmd = [str(c) for c in cmd]
        self.live_calls.append((cmd, sudo))
        if mutating and self.dry_run:
            return 0
        if self.install_rc == 0:
            for d in deps.DEPS:
                if d.package in cmd[3:]:
                    self.tools |= set(d.commands)
                    self.pkgs[d.package] = "1.0"
            if self.on_install:
                self.on_install(cmd)
        return self.install_rc


class Base(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)
        self.mod = True                                   # ist tkinter importierbar?
        self._orig_mod, self._orig_hook = deps._has_module, ui.hooks.confirm
        deps._has_module = lambda name: self.mod
        self.asked, self.answer = [], True
        ui.hooks.confirm = lambda q, d: (self.asked.append(q), self.answer)[1]

    def tearDown(self):
        deps._has_module, ui.hooks.confirm = self._orig_mod, self._orig_hook

    def ctx(self, **kw):
        home = Path(tempfile.mkdtemp())
        sh = DepsShell(**kw)
        return Context(sh=sh, home=home, tmp=home, user="anna", dry_run=sh.dry_run)

    def out(self, fn, *a):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = fn(*a)
        return r, buf.getvalue()


class TestErkennung(Base):
    def test_alles_da(self):
        ctx = self.ctx(tools=ALL_CMDS, pkgs={"nss-mdns": "0.15"})
        self.assertEqual(deps.missing(ctx), [])

    def test_fehlendes_wird_erkannt_inklusive_paket_ohne_programm(self):
        ctx = self.ctx(tools={"lpstat", "lpadmin", "ipptool", "avahi-browse"})
        names = [d.package for d in deps.missing(ctx)]
        self.assertEqual(names, ["cups-filters", "poppler", "nss-mdns", "ipp-usb", "usbutils"])

    def test_cups_braucht_alle_befehle_und_tk_das_modul(self):
        ctx = self.ctx(tools=ALL_CMDS - {"ipptool"}, pkgs={"nss-mdns": "1"})
        self.assertEqual([d.package for d in deps.missing(ctx)], ["cups"])
        self.mod = False
        ctx = self.ctx(tools=ALL_CMDS, pkgs={"nss-mdns": "1"})
        self.assertEqual([d.package for d in deps.missing(ctx)], ["tk"])

    def test_beschreibung_markiert_pflicht(self):
        text = deps.describe([d for d in deps.DEPS if d.package in ("cups", "poppler")])
        self.assertIn("• cups – Druckdienst", text)
        self.assertIn("(nötig)", text.splitlines()[0])
        self.assertNotIn("(nötig)", text.splitlines()[1])

    def test_ohne_pacman_gilt_paketpruefung_als_erfuellt(self):
        ctx = self.ctx(tools=ALL_CMDS, arch=False)
        self.assertEqual(deps.missing(ctx), [])


class TestStart(Base):
    def test_nichts_fehlt_keine_frage(self):
        ctx = self.ctx(tools=ALL_CMDS, pkgs={"nss-mdns": "1"})
        self.out(deps.startup_check, ctx)
        self.assertEqual((self.asked, ctx.sh.live_calls), ([], []))

    def test_installation_nach_zustimmung(self):
        ctx = self.ctx(tools={"lpstat", "lpadmin", "ipptool"}, pkgs={"nss-mdns": "1"})
        _, text = self.out(deps.startup_check, ctx)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("cups-filters – Filtertest", self.asked[0])
        self.assertIn("sudo pacman -S --needed cups-filters poppler avahi ipp-usb usbutils", self.asked[0])
        cmd, sudo = ctx.sh.live_calls[0]
        self.assertEqual((cmd, sudo), (["pacman", "-S", "--needed", "cups-filters", "poppler", "avahi", "ipp-usb", "usbutils"], True))
        self.assertEqual(deps.missing(ctx), [])                                  # danach wirklich vollständig
        self.assertIn("Installiert:", text)

    def test_ablehnung_merkt_nur_optionale_pakete(self):
        self.answer = False
        ctx = self.ctx(tools=set(), pkgs={})                                      # alles fehlt, auch das Pflichtpaket cups
        self.out(deps.startup_check, ctx)
        self.assertEqual(ctx.sh.live_calls, [])
        declined = settings.get(ctx, "deps_declined")
        self.assertNotIn("cups", declined)                                        # Pflicht wird immer wieder angeboten
        self.assertIn("avahi", declined)
        # nächster Start: nur noch Pflichtpaket(e) in der Frage
        self.asked.clear()
        self.out(deps.startup_check, ctx)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("• cups", self.asked[0])
        self.assertNotIn("avahi", self.asked[0])

    def test_nur_abgelehnte_optionale_fragen_nicht_erneut(self):
        ctx = self.ctx(tools={"lpstat", "lpadmin", "ipptool"}, pkgs={"nss-mdns": "1"})
        settings.set_value(ctx, "deps_declined", ["cups-filters", "poppler", "avahi", "ipp-usb", "usbutils"])
        self.out(deps.startup_check, ctx)
        self.assertEqual(self.asked, [])

    def test_ohne_pacman_nur_hinweis(self):
        ctx = self.ctx(tools={"lpstat"}, arch=False)
        _, text = self.out(deps.startup_check, ctx)
        self.assertEqual((self.asked, ctx.sh.live_calls), ([], []))
        self.assertIn("kennt das Programm nicht", text)

    def test_startup_run_ruft_die_pruefung_zuerst(self):
        calls = []
        orig = deps.startup_check
        deps.startup_check = lambda ctx: calls.append("deps")
        try:
            ctx = self.ctx(tools=ALL_CMDS)
            ctx.sh.run = lambda *a, **k: Result(1)
            try:
                startup.run(ctx)
            except Exception:
                pass                                                                 # avahi-Teil ist hier nicht Thema
        finally:
            deps.startup_check = orig
        self.assertEqual(calls, ["deps"])


class TestInstallation(Base):
    def test_fehlschlag_nennt_syu_hinweis(self):
        ctx = self.ctx(tools=set(), install_rc=1)
        ok, text = self.out(deps.install, ctx, [d for d in deps.DEPS if d.package == "avahi"])
        self.assertFalse(ok)
        self.assertIn("sudo pacman -Syu", text)
        self.assertNotIn("-Sy ", text.replace("-Syu", ""))                           # nie ein Teil-Update vorschlagen/ausführen
        self.assertTrue(all("-Sy" not in c for c, _ in ctx.sh.live_calls))

    def test_trockenlauf_installiert_nicht(self):
        ctx = self.ctx(tools=set(), dry_run=True)
        miss = deps.missing(ctx)
        ok, text = self.out(deps.install, ctx, miss)
        self.assertTrue(ok)
        self.assertEqual(deps.missing(ctx), miss)
        self.assertIn("Trockenlauf", text)

    def test_noch_nicht_verfuegbar_nach_installation(self):
        ctx = self.ctx(tools=set())
        ctx.sh.install_rc = 0
        orig = ctx.sh.run_live
        ctx.sh.run_live = lambda cmd, **kw: (orig(cmd, **kw), ctx.sh.tools.discard("avahi-browse"))[0]   # „Installation“ ohne Wirkung
        ok, text = self.out(deps.install, ctx, [d for d in deps.DEPS if d.package == "avahi"])
        self.assertFalse(ok)
        self.assertIn("Noch nicht verfügbar: avahi", text)

    def test_nichts_zu_tun(self):
        ctx = self.ctx()
        self.assertTrue(deps.install(ctx, []))
        self.assertEqual(ctx.sh.live_calls, [])


class TestManuell(Base):
    def test_alles_vorhanden(self):
        ctx = self.ctx(tools=ALL_CMDS, pkgs={"nss-mdns": "1"})
        ok, text = self.out(deps.manual_check, ctx)
        self.assertTrue(ok)
        self.assertIn("Alles vorhanden.", text)
        self.assertEqual(self.asked, [])

    def test_fehlendes_wird_gelistet_und_installiert_und_ablehnung_aufgehoben(self):
        ctx = self.ctx(tools={"lpstat", "lpadmin", "ipptool"}, pkgs={"nss-mdns": "1"})
        settings.set_value(ctx, "deps_declined", ["avahi", "poppler", "zzz"])
        ok, text = self.out(deps.manual_check, ctx)
        self.assertTrue(ok)
        self.assertIn("avahi", text)
        self.assertIn("FEHLT", text)
        self.assertEqual(settings.get(ctx, "deps_declined"), ["zzz"])                # Erledigtes entfernt, Rest bleibt

    def test_ablehnen_und_ohne_pacman(self):
        self.answer = False
        ctx = self.ctx(tools={"lpstat", "lpadmin", "ipptool"})
        ok, _ = self.out(deps.manual_check, ctx)
        self.assertFalse(ok)
        self.assertEqual(ctx.sh.live_calls, [])
        ctx = self.ctx(tools={"lpstat"}, arch=False)
        ok, text = self.out(deps.manual_check, ctx)
        self.assertFalse(ok)
        self.assertIn("kennt das Programm nicht", text)
        self.assertIn("nss-mdns", text)
        self.assertIn("nicht prüfbar (kein Paketmanager erkannt)", text)           # statt eines falschen „OK“


class TestTkinter(Base):
    def test_vorhanden(self):
        self.assertTrue(deps.ensure_tkinter(self.ctx(tools={"pacman"})))
        self.assertEqual(self.asked, [])

    def test_installiert_und_ist_danach_ladbar(self):
        self.mod = False
        ctx = self.ctx()
        ctx.sh.on_install = lambda cmd: setattr(self, "mod", True)                   # „tk“ macht tkinter ladbar
        ok, _ = self.out(deps.ensure_tkinter, ctx)
        self.assertTrue(ok)
        self.assertEqual(ctx.sh.live_calls[0], (["pacman", "-S", "--needed", "tk"], True))
        self.assertIn("sudo pacman -S --needed tk", self.asked[0])

    def test_installiert_aber_neustart_noetig(self):
        self.mod = False
        ok, text = self.out(deps.ensure_tkinter, self.ctx())
        self.assertFalse(ok)
        self.assertIn("neu starten", text)

    def test_abgelehnt_fehlgeschlagen_ohne_pacman(self):
        self.mod = False
        self.answer = False
        self.assertFalse(self.out(deps.ensure_tkinter, self.ctx())[0])
        self.answer = True
        self.assertFalse(self.out(deps.ensure_tkinter, self.ctx(install_rc=1))[0])
        ok, text = self.out(deps.ensure_tkinter, self.ctx(arch=False))
        self.assertFalse(ok)
        self.assertIn("Paketmanager", text)
        self.assertFalse(self.out(deps.ensure_tkinter, self.ctx(dry_run=True))[0])     # Trockenlauf: nichts installiert


class TestCli(unittest.TestCase):
    def test_befehl_deps_existiert(self):
        self.assertEqual(cli.build_parser().parse_args(["deps"]).cmd, "deps")

    def test_gui_start_bricht_ohne_tkinter_ab(self):
        import argparse
        calls = []
        orig = deps.ensure_tkinter
        deps.ensure_tkinter = lambda ctx: (calls.append(1), False)[1]
        try:
            self.assertEqual(cli._start_gui(object(), argparse.Namespace(install_launcher=False)), 1)
        finally:
            deps.ensure_tkinter = orig
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
