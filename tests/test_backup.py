"""Sicherungen: auflisten, anlegen, zurückspielen (mit nachgebauter Shell, nichts wird wirklich geändert)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from druck import ui                                  # noqa: E402
from druck.commands import backup                     # noqa: E402
from druck.context import Context                     # noqa: E402
from druck.sh import Result                           # noqa: E402
from test_manager import FakeShell                    # noqa: E402


def make_ctx(**kw):
    home = Path(tempfile.mkdtemp())
    return Context(sh=FakeShell(dry_run=kw.get("dry_run", False), results=kw.get("results"),
                                tools=kw.get("tools", ("systemctl", "tar"))),
                   home=home, tmp=home, user="anna", dry_run=kw.get("dry_run", False))


def make_backup(ctx, stamp="20261128-101500", tar=True, lpo=True):
    d = ctx.home / f"druck-backup-{stamp}"
    d.mkdir()
    if tar:
        (d / "etc-cups.tar.gz").write_bytes(b"x" * 2048)
    if lpo:
        (d / "lpoptions").write_text("Default Buero\n")
    return d


class TestListe(unittest.TestCase):
    def test_sortiert_neueste_zuerst_und_liest_inhalt(self):
        ctx = make_ctx()
        make_backup(ctx, "20261101-080000")
        make_backup(ctx, "20261128-101500", lpo=False)
        make_backup(ctx, "20261120-120000", tar=False)
        (ctx.home / "druck-backup-quatsch").mkdir()                 # kein gültiger Name
        (ctx.home / "anderes").mkdir()
        b = backup.list_backups(ctx)
        self.assertEqual([x.name for x in b], ["druck-backup-20261128-101500", "druck-backup-20261120-120000",
                                              "druck-backup-20261101-080000"])
        self.assertEqual(b[0].when, "28.11.2026 10:15")
        self.assertEqual((b[0].has_tar, b[0].has_lpoptions, b[0].size), (True, False, 2048))
        self.assertFalse(b[1].has_tar)

    def test_label_und_groesse(self):
        ctx = make_ctx()
        make_backup(ctx)
        make_backup(ctx, "20261001-000000", tar=False, lpo=False)
        new, old = backup.list_backups(ctx)
        self.assertEqual(backup.label(new), "28.11.2026 10:15  ·  Druckeinstellungen (2 KB)  ·  eigene Voreinstellungen")
        self.assertIn("UNVOLLSTÄNDIG", backup.label(old))
        self.assertEqual(backup.format_size(5), "5 B")
        self.assertEqual(backup.format_size(3 * 1024 * 1024), "3,0 MB")

    def test_leerer_home(self):
        self.assertEqual(backup.list_backups(make_ctx()), [])
        ctx = make_ctx()
        ctx.home = ctx.home / "gibt-es-nicht"
        self.assertEqual(backup.list_backups(ctx), [])


class TestRestore(unittest.TestCase):
    def setUp(self):
        ui.enable_color(False)

    def cmds(self, ctx): return [c for c, _ in ctx.sh.calls]

    def test_ablauf_und_lpoptions(self):
        ctx = make_ctx()
        d = make_backup(ctx)
        self.assertTrue(backup.restore(ctx, d))
        c = self.cmds(ctx)
        names = [" ".join(x[:3]) for x in c]
        i_safety = next(i for i, x in enumerate(c) if x[0] == "tar" and x[1] == "czf")      # Sicherung zuerst
        i_stop = c.index(["systemctl", "stop", "cups.service", "cups.socket"])
        i_untar = next(i for i, x in enumerate(c) if x[:2] == ["tar", "xzf"])
        i_start = c.index(["systemctl", "start", "cups.socket", "cups.service"])
        self.assertTrue(i_safety < i_stop < i_untar < i_start, names)
        self.assertEqual(c[i_untar][-2:], ["-C", "/"])
        self.assertTrue(c[i_untar][2].endswith("etc-cups.tar.gz"))
        self.assertEqual((ctx.home / ".cups" / "lpoptions").read_text(), "Default Buero\n")
        self.assertEqual(len([p for p in ctx.home.iterdir() if p.name.startswith("druck-backup-")]) >= 1, True)

    def test_dienst_wird_auch_bei_fehler_wieder_gestartet(self):
        ctx = make_ctx()
        d = make_backup(ctx)
        # Reihenfolge der Antworten: [Sicherung tar, ... ] – wir lassen alles gelingen, nur „tar xzf“ scheitert
        orig = ctx.sh.run
        def run(cmd, **kw):
            if [str(x) for x in cmd[:2]] == ["tar", "xzf"]:
                ctx.sh.calls.append(([str(x) for x in cmd], kw.get("sudo", False)))
                return Result(2, "", "tar: Fehler")
            return orig(cmd, **kw)
        ctx.sh.run = run
        self.assertFalse(backup.restore(ctx, d))
        self.assertIn(["systemctl", "start", "cups.socket", "cups.service"], self.cmds(ctx))
        self.assertFalse((ctx.home / ".cups" / "lpoptions").exists())      # bei Fehler nichts überschreiben

    def test_ungueltige_oder_unvollstaendige_sicherung(self):
        ctx = make_ctx()
        self.assertFalse(backup.restore(ctx, ctx.home / "irgendwo"))
        other = Path(tempfile.mkdtemp()) / "druck-backup-20261128-101500"
        other.mkdir()
        (other / "etc-cups.tar.gz").write_bytes(b"x")
        self.assertFalse(backup.restore(ctx, other))                       # liegt nicht im Home-Ordner
        d = make_backup(ctx, tar=False)
        self.assertFalse(backup.restore(ctx, d))
        self.assertEqual(ctx.sh.calls, [])

    def test_ohne_systemctl_oder_sudo(self):
        ctx = make_ctx(tools=("tar",))
        self.assertFalse(backup.restore(ctx, make_backup(ctx)))
        ctx = make_ctx()
        ctx.sh.sudo_ok = False
        self.assertFalse(backup.restore(ctx, make_backup(ctx)))
        self.assertEqual(ctx.sh.calls, [])

    def test_trockenlauf_aendert_keine_dateien(self):
        ctx = make_ctx(dry_run=True)
        d = make_backup(ctx)
        self.assertTrue(backup.restore(ctx, d))
        self.assertFalse((ctx.home / ".cups" / "lpoptions").exists())


if __name__ == "__main__":
    unittest.main()
