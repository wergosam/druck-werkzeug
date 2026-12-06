"""Distributionserkennung, Paketmanager-Backends (apt/dnf/zypper/pacman) und Abhängigkeiten je Familie."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from druck import deps, distro, settings, ui          # noqa: E402
from druck.context import Context                      # noqa: E402
from druck.sh import Result                            # noqa: E402

OSR = {
    "manjaro": 'NAME="Manjaro Linux"\nID=manjaro\nID_LIKE=arch\nPRETTY_NAME="Manjaro Linux"',
    "arch": 'ID=arch\nPRETTY_NAME="Arch Linux"',
    "ubuntu": 'NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 24.04.1 LTS"',
    "mint": 'ID=linuxmint\nID_LIKE="ubuntu debian"\nPRETTY_NAME="Linux Mint 22"',
    "debian": 'ID=debian\nPRETTY_NAME="Debian GNU/Linux 12 (bookworm)"',
    "fedora": 'ID=fedora\nPRETTY_NAME="Fedora Linux 40"\nVARIANT_ID=workstation',
    "silverblue": 'ID=fedora\nVARIANT_ID=silverblue\nPRETTY_NAME="Fedora Linux 40 (Silverblue)"',
    "rocky": 'ID="rocky"\nID_LIKE="rhel centos fedora"\nPRETTY_NAME="Rocky Linux 9.4"',
    "leap": 'ID="opensuse-leap"\nID_LIKE="suse opensuse"\nPRETTY_NAME="openSUSE Leap 15.6"',
    "tumbleweed": 'ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\nPRETTY_NAME="openSUSE Tumbleweed"',
    "microos": 'ID="opensuse-microos"\nPRETTY_NAME="openSUSE MicroOS"',
    "void": 'ID=void\nPRETTY_NAME="Void Linux"',
}


class FamShell:
    """Nachgebaute Shell: `answers` ordnet Befehlsanfang -> Result; unbekannte Befehle liefern Result(0)."""

    def __init__(self, tools=(), answers=None, dry_run=False):
        self.tools, self.answers = set(tools), answers or {}
        self.dry_run, self.is_root = dry_run, False
        self.calls, self.live_calls, self.live_rc = [], [], 0

    def have(self, t): return t in self.tools

    def ensure_sudo(self, required=True): return True

    def run(self, cmd, **kw):
        cmd = [str(c) for c in cmd]
        self.calls.append((cmd, kw.get("sudo", False)))
        for prefix, res in self.answers.items():
            if " ".join(cmd).startswith(prefix):
                return res(cmd) if callable(res) else res
        return Result(0)

    def run_live(self, cmd, *, sudo=False, mutating=True):
        self.live_calls.append(([str(c) for c in cmd], sudo))
        return 0 if (mutating and self.dry_run) else self.live_rc


class TestErkennung(unittest.TestCase):
    def fam(self, key, immutable=False):
        return distro.detect_distro(OSR[key], immutable=immutable)

    def test_familien(self):
        want = {"manjaro": "arch", "arch": "arch", "ubuntu": "debian", "mint": "debian", "debian": "debian",
                "fedora": "fedora", "rocky": "fedora", "leap": "suse", "tumbleweed": "suse", "void": "unknown"}
        for key, fam in want.items():
            self.assertEqual(self.fam(key).family, fam, key)

    def test_unveraenderliche_systeme(self):
        self.assertTrue(self.fam("silverblue").immutable)
        self.assertTrue(self.fam("microos").immutable)
        self.assertFalse(self.fam("fedora").immutable)
        self.assertTrue(self.fam("fedora", immutable=True).immutable)              # /run/ostree-booted

    def test_label_und_parser(self):
        self.assertEqual(self.fam("ubuntu").label, "Ubuntu 24.04.1 LTS (Debian-Familie)")
        self.assertEqual(distro.detect_distro("", immutable=False).family, "unknown")
        self.assertEqual(distro.parse_os_release('# c\nA="x y"\nB=\'z\'\nkaputt\n'), {"A": "x y", "B": "z"})

    def test_paketnamen_je_familie(self):
        self.assertEqual(distro.pkgs_for("arch", "avahi"), ["avahi"])
        self.assertEqual(distro.pkgs_for("debian", "avahi"), ["avahi-daemon", "avahi-utils"])
        self.assertEqual(distro.pkgs_for("fedora", "tk"), ["python3-tkinter"])
        self.assertEqual(distro.pkgs_for("suse", "poppler"), ["poppler-tools"])
        self.assertEqual(distro.pkgs_for("suse", "ipp-usb"), ["ipp-usb"])            # Standard = Schlüssel
        self.assertEqual(distro.pkgs_for("fedora", "splix"), [])                     # bewusst: gibt es dort nicht
        self.assertEqual(distro.pkgs_for("debian", "unbekannt-xyz"), ["unbekannt-xyz"])


class TestWahlDesPaketmanagers(unittest.TestCase):
    def pick(self, key, tools):
        return distro.make_pm(FamShell(tools=tools), distro.detect_distro(OSR[key], immutable=False))

    def test_nach_familie(self):
        self.assertEqual(self.pick("ubuntu", {"apt-get"}).family, "debian")
        self.assertEqual(self.pick("fedora", {"dnf"}).family, "fedora")
        self.assertEqual(self.pick("leap", {"zypper"}).family, "suse")
        self.assertEqual(self.pick("manjaro", {"pacman"}).family, "arch")

    def test_fehlt_das_programm_wird_nach_vorhandenem_gesucht(self):
        pm = self.pick("ubuntu", {"pacman"})                                        # os-release sagt Debian, nur pacman da
        self.assertEqual((pm.family, pm.distro.family), ("arch", "arch"))
        self.assertEqual(self.pick("void", {"dnf"}).family, "fedora")

    def test_unbekannt(self):
        pm = self.pick("void", set())
        self.assertEqual(pm.family, "unknown")
        self.assertIsNone(pm.installed("x"))
        self.assertFalse(pm.available("x"))
        ctx = Context(sh=FamShell(), home=Path("/tmp"), tmp=Path("/tmp"), user="a", distro=distro.detect_distro(OSR["void"], False))
        self.assertFalse(distro.can_install(ctx))

    def test_unveraenderlich_kann_nicht_installieren(self):
        ctx = Context(sh=FamShell(tools={"dnf"}), home=Path("/tmp"), tmp=Path("/tmp"), user="a",
                      distro=distro.detect_distro(OSR["silverblue"], immutable=False))
        self.assertEqual(distro.get_pm(ctx).family, "fedora")
        self.assertFalse(distro.can_install(ctx))


class TestApt(unittest.TestCase):
    def pm(self, **answers):
        return distro.Apt(FamShell(tools={"apt-get"}, answers=answers))

    def test_installiert_und_version(self):
        pm = self.pm(**{"dpkg-query -W -f=${db:Status-Abbrev}|${Version}\n cups": Result(0, "ii |2.4.7-1\n")})
        self.assertEqual(pm.installed("cups"), "2.4.7-1")
        pm = self.pm(**{"dpkg-query": Result(0, "hi |2.4.7-1\n")})                     # festgehalten, aber installiert
        self.assertEqual(pm.installed("cups"), "2.4.7-1")
        pm = self.pm(**{"dpkg-query": Result(0, "rc |2.4.7-1\n")})                     # entfernt, Konfiguration übrig
        self.assertIsNone(pm.installed("cups"))
        pm = self.pm(**{"dpkg-query": Result(0, "un |\n")})                            # nie installiert
        self.assertIsNone(pm.installed("cups"))
        self.assertIsNone(self.pm(**{"dpkg-query": Result(1, "", "no packages found")}).installed("x"))

    def test_verfuegbar(self):
        self.assertTrue(self.pm(**{"apt-cache policy": Result(0, "cups:\n  Installed: (none)\n  Candidate: 2.4.7-1\n")}).available("cups"))
        self.assertFalse(self.pm(**{"apt-cache policy": Result(0, "x:\n  Installed: (none)\n  Candidate: (none)\n")}).available("x"))
        self.assertFalse(self.pm(**{"apt-cache policy": Result(0, "")}).available("gibts-nicht"))

    def test_versionen_und_festhalten(self):
        madison = " cups | 2.4.7-1ubuntu2 | http://archive noble/main amd64 Packages\n cups | 2.4.6-1 | http://old main amd64 Packages\n cups-client | 1 | x\n"
        pm = self.pm(**{"apt-cache madison": Result(0, madison), "apt-mark showhold": Result(0, "cups\nlibfoo\n")})
        self.assertEqual(pm.versions("cups"), ["2.4.7-1ubuntu2", "2.4.6-1"])
        self.assertTrue(pm.is_held("cups"))
        self.assertFalse(pm.is_held("poppler"))
        self.assertTrue(pm.hold("cups"))
        self.assertEqual(pm.sh.calls[-1], (["apt-mark", "hold", "cups"], True))
        pm.unhold("cups")
        self.assertEqual(pm.sh.calls[-1][0], ["apt-mark", "unhold", "cups"])

    def test_installieren_mit_update_wiederholung(self):
        pm = self.pm()
        pm.sh.live_rc = 0
        self.assertTrue(pm.install(["cups"]))
        self.assertEqual(pm.sh.live_calls, [(["apt-get", "install", "cups"], True)])
        seq = iter([100, 0, 0])
        pm = self.pm()
        pm.sh.run_live = lambda cmd, **kw: (pm.sh.live_calls.append(([str(c) for c in cmd], kw.get("sudo"))), next(seq))[1]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(pm.install(["cups"]))
        self.assertEqual([c for c, _ in pm.sh.live_calls], [["apt-get", "install", "cups"], ["apt-get", "update"], ["apt-get", "install", "cups"]])

    def test_downgrade_befehl_und_hinweis(self):
        pm = self.pm()
        self.assertTrue(pm.install_version("cups", "2.4.6-1"))
        self.assertEqual(pm.sh.live_calls[-1][0], ["apt-get", "install", "--allow-downgrades", "cups=2.4.6-1"])
        self.assertEqual(pm.install_hint(["cups", "cups-client"]), "sudo apt-get install cups cups-client")

    def test_liste_und_log(self):
        pm = self.pm(**{"dpkg-query -W -f=${Package} ${Version}\n": Result(0, "cups 2.4\nlibcups2:amd64 2.4\nbash 5\npoppler-utils 24\n")})
        self.assertEqual(pm.list_installed("cups|libcups2|poppler-utils"), ["cups 2.4", "libcups2:amd64 2.4", "poppler-utils 24"])
        pat = pm.log_pattern(["cups", "libcups2"])
        self.assertTrue(pat.search("2026-11-28 10:00:00 upgrade libcups2:amd64 2.4.6 2.4.7"))
        self.assertFalse(pat.search("2026-11-28 10:00:00 upgrade bash 5 6"))


class TestRpmFamilien(unittest.TestCase):
    def test_rpm_abfragen_gemeinsam(self):
        for cls, tool in ((distro.Dnf, "dnf"), (distro.Zypper, "zypper")):
            pm = cls(FamShell(tools={tool}, answers={"rpm -qa": Result(0, "cups 2.4-1\nbash 5-1\ncups-client 2.4-1\n"),
                                                       "rpm -q": Result(0, "2.4.7-1.fc40\n")}))
            self.assertEqual(pm.installed("cups"), "2.4.7-1.fc40")
            self.assertEqual(pm.list_installed("cups|cups-client"), ["cups 2.4-1", "cups-client 2.4-1"])
            pm = cls(FamShell(tools={tool}, answers={"rpm -q": Result(1, "package x is not installed\n")}))
            self.assertIsNone(pm.installed("x"))

    def test_dnf(self):
        listing = ("Installed Packages\ncups.x86_64   1:2.4.7-1.fc40   @updates\n"
                   "Available Packages\ncups.x86_64   1:2.4.6-1.fc40   fedora\ncups-client.x86_64  1:9  fedora\n")
        pm = distro.Dnf(FamShell(tools={"dnf"}, answers={"dnf -q list --showduplicates": Result(0, listing),
                                                       "dnf -q list cups": Result(0, "cups.x86_64 1:2.4.7 @u\n"),
                                                       "dnf -q list gibts": Result(1, "", "Error: No matching Packages"),
                                                       "dnf versionlock list": Result(0, "cups-1:2.4.7-1.fc40.*\n")}))
        self.assertEqual(pm.versions("cups"), ["1:2.4.7-1.fc40", "1:2.4.6-1.fc40"])
        self.assertTrue(pm.available("cups"))
        self.assertFalse(pm.available("gibts"))
        self.assertTrue(pm.is_held("cups"))
        self.assertFalse(pm.is_held("poppler-utils"))
        self.assertTrue(pm.hold("cups"))
        self.assertEqual(pm.sh.calls[-1], (["dnf", "versionlock", "add", "cups"], True))
        pm.unhold("cups")
        self.assertEqual(pm.sh.calls[-1][0], ["dnf", "versionlock", "delete", "cups"])
        pm.install_version("cups", "1:2.4.6-1.fc40")
        self.assertEqual(pm.sh.live_calls[-1][0], ["dnf", "downgrade", "cups-1:2.4.6-1.fc40"])
        self.assertEqual(pm.install_hint(["a", "b"]), "sudo dnf install a b")

    def test_dnf_hold_ohne_plugin_gibt_hinweis(self):
        pm = distro.Dnf(FamShell(tools={"dnf"}, answers={"dnf versionlock": Result(1, "", "No such command: versionlock")}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertFalse(pm.hold("cups"))
        self.assertIn("versionlock", buf.getvalue())

    def test_zypper(self):
        table = ("S  | Name | Type    | Version     | Arch   | Repository\n---+------+---------+-------------+--------+----------\n"
                 "i+ | cups | package | 2.4.7-1.1   | x86_64 | Main\nv  | cups | package | 2.4.6-2.1   | x86_64 | Update\n"
                 "   | cups-client | package | 9 | x86_64 | Main\n")
        pm = distro.Zypper(FamShell(tools={"zypper"}, answers={
            "zypper -n -q search": Result(0, table), "zypper -n -q info cups": Result(0, "Information for package cups"),
            "zypper -n -q info gibts": Result(104, "", "package 'gibts' not found"),
            "zypper -n locks": Result(0, "# | Name | Type\n--+------+--------\n1 | cups | package\n")}))
        self.assertEqual(pm.versions("cups"), ["2.4.7-1.1", "2.4.6-2.1"])
        self.assertTrue(pm.available("cups"))
        self.assertFalse(pm.available("gibts"))
        self.assertTrue(pm.is_held("cups"))
        self.assertFalse(pm.is_held("poppler-tools"))
        pm.hold("cups")
        self.assertEqual(pm.sh.calls[-1], (["zypper", "-n", "addlock", "cups"], True))
        pm.unhold("cups")
        self.assertEqual(pm.sh.calls[-1][0], ["zypper", "-n", "removelock", "cups"])
        pm.install_version("cups", "2.4.6-2.1")
        self.assertEqual(pm.sh.live_calls[-1][0], ["zypper", "install", "--oldpackage", "cups=2.4.6-2.1"])
        self.assertEqual(pm.install_hint(["a"]), "sudo zypper install a")

    def test_log_muster(self):
        self.assertTrue(distro.Dnf(FamShell()).log_pattern(["cups"]).search("2026-11-28T10:00:00 DEBUG Upgrade: cups-1:2.4.7-1.fc40.x86_64"))
        self.assertTrue(distro.Zypper(FamShell()).log_pattern(["cups"]).search("2026-11-28 10:00:00|install|cups|2.4.7|x86_64|"))
        self.assertTrue(distro.Pacman(FamShell()).log_pattern(["cups"]).search("[2026-11-28T10:00:00+0100] [ALPM] upgraded cups (2.4.6 -> 2.4.7)"))


class DepsFam(unittest.TestCase):
    """Abhängigkeiten je Familie: richtige Paketnamen, nur Verfügbares, Rückfrage, Sonderfälle."""

    def setUp(self):
        ui.enable_color(False)
        self._orig_mod, self._orig_hook = deps._has_module, ui.hooks.confirm
        self.mod, self.asked = True, []
        deps._has_module = lambda name: self.mod
        ui.hooks.confirm = lambda q, d: (self.asked.append(q), True)[1]

    def tearDown(self):
        deps._has_module, ui.hooks.confirm = self._orig_mod, self._orig_hook

    def ctx(self, key, tools, answers=None, immutable=False):
        home = Path(tempfile.mkdtemp())
        return Context(sh=FamShell(tools=tools, answers=answers or {}), home=home, tmp=home, user="anna",
                       distro=distro.detect_distro(OSR[key], immutable=immutable))

    def out(self, fn, *a):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = fn(*a)
        return r, buf.getvalue()

    def test_debian_befehl_ohne_bereits_installierte_pakete(self):
        # avahi-daemon ist schon da, avahi-utils fehlt: nur das Fehlende steht im Befehl
        inst = lambda cmd: Result(0, "ii |1.0\n") if cmd[-1] == "avahi-daemon" else Result(1)
        ctx = self.ctx("ubuntu", {"apt-get"}, {"dpkg-query": inst})
        q = deps._question(ctx, [d for d in deps.DEPS if d.package == "avahi"])
        self.assertIn("sudo apt-get install avahi-utils", q)
        self.assertNotIn("install avahi-daemon", q)

    def test_debian_namen_und_installationsbefehl(self):
        ctx = self.ctx("ubuntu", {"apt-get", "lpstat", "lpadmin", "ipptool"},
                       {"dpkg-query": Result(1), "apt-cache policy": Result(0, "x:\n  Candidate: 1.0\n")})
        names = [d.package for d in deps.missing(ctx)]
        self.assertIn("avahi", names)
        q = deps._question(ctx, [d for d in deps.DEPS if d.package == "avahi"])
        self.assertIn("avahi (avahi-daemon, avahi-utils)", q)
        self.assertIn("sudo apt-get install avahi-daemon avahi-utils", q)

    def test_fedora_installiert_nur_verfuegbare_pakete(self):
        # splix & Co. gibt es nicht überall: hier ist „avahi-tools“ nicht in den Quellen
        avail = lambda cmd: Result(0) if cmd[-1] in ("avahi",) else Result(1, "", "No matching Packages")
        ctx = self.ctx("fedora", {"dnf", "lpstat", "lpadmin", "ipptool"},
                       {"rpm -q": Result(1), "dnf -q list": avail})
        dep = [d for d in deps.DEPS if d.package == "avahi"]
        pkgs, unknown = deps.plan_install(ctx, dep)
        self.assertEqual((pkgs, unknown), (["avahi"], ["avahi-tools"]))
        ok, text = self.out(deps.install, ctx, dep)
        self.assertEqual(ctx.sh.live_calls[0], (["dnf", "install", "avahi"], True))
        self.assertIn("nicht gefunden (übersprungen): avahi-tools", text)

    def test_suse_nichts_installierbar(self):
        ctx = self.ctx("leap", {"zypper", "lpstat", "lpadmin", "ipptool"},
                       {"rpm -q": Result(1), "zypper -n -q info": Result(104)})
        ok, text = self.out(deps.install, ctx, [d for d in deps.DEPS if d.package == "ipp-usb"])
        self.assertFalse(ok)
        self.assertEqual(ctx.sh.live_calls, [])
        self.assertIn("nichts Installierbares", text)

    def test_unveraenderliches_system_installiert_nichts(self):
        ctx = self.ctx("silverblue", {"dnf", "rpm"}, {"rpm -q": Result(1)})
        _, text = self.out(deps.startup_check, ctx)
        self.assertEqual((self.asked, ctx.sh.live_calls), ([], []))
        self.assertIn("unveränderliches System", text)
        ok, text = self.out(deps.install, ctx, deps.missing(ctx))
        self.assertFalse(ok)
        self.assertIn("rpm-ostree", text)

    def test_unbekannte_distribution_nur_hinweis(self):
        ctx = self.ctx("void", set())
        _, text = self.out(deps.startup_check, ctx)
        self.assertEqual(self.asked, [])
        self.assertIn("Arch, Debian, Fedora, openSUSE", text)

    def test_tkinter_je_familie(self):
        self.mod = False
        for key, tool, tk in (("ubuntu", "apt-get", "python3-tk"), ("fedora", "dnf", "python3-tkinter"), ("leap", "zypper", "python3-tk")):
            answers = {"dpkg-query": Result(1), "rpm -q": Result(1), "apt-cache policy": Result(0, "x:\n  Candidate: 1\n")}
            ctx = self.ctx(key, {tool}, answers)
            _, text = self.out(deps.ensure_tkinter, ctx)
            self.assertIn(tk, text + "".join(self.asked), key)
            self.assertEqual(ctx.sh.live_calls[0][0][-1], tk, key)
            self.asked.clear()

    def test_manuelle_pruefung_zeigt_system(self):
        ctx = self.ctx("fedora", {"dnf", "lpstat", "lpadmin", "ipptool", "cupsfilter", "pdftoppm", "pdfinfo",
                                  "avahi-browse", "ipp-usb", "lsusb"}, {"rpm -q": Result(0, "1-1\n")})
        ok, text = self.out(deps.manual_check, ctx)
        self.assertTrue(ok)
        self.assertIn("Fedora Linux 40 (Fedora-Familie) – Paketmanager: dnf", text)


if __name__ == "__main__":
    unittest.main()
