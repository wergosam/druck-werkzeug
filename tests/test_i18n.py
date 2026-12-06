"""Mehrsprachigkeit: Vollständigkeit der Tabellen, Platzhalter, Spracherkennung."""
import importlib
import re
import unittest

from druck import i18n

CODES = [c for c in i18n.LANGUAGES if c != "de"]


def placeholders(s: str) -> list[str]:
    return sorted(re.findall(r"\{(\w+)\}", s))


class TranslationTables(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("de")

    def table(self, code):
        return importlib.import_module(f"druck.translations.{code}").T

    def test_alle_sprachen_haben_dieselben_schluessel(self):
        base = set(self.table("en"))
        self.assertGreater(len(base), 150)
        for code in CODES:
            self.assertEqual(set(self.table(code)), base, code)

    def test_platzhalter_und_zeilenumbrueche_stimmen(self):
        for code in CODES:
            for de, txt in self.table(code).items():
                self.assertTrue(txt.strip(), f"{code}: leer: {de[:40]!r}")
                self.assertEqual(placeholders(de), placeholders(txt), f"{code}: {de[:40]!r}")
                self.assertEqual(de.count("\n"), txt.count("\n"), f"{code}: {de[:40]!r}")
                self.assertEqual(de.startswith("\n"), txt.startswith("\n"), f"{code}: {de[:40]!r}")

    def test_uebersetzen_und_rueckfall(self):
        self.assertEqual(i18n.set_language("en"), "en")
        self.assertEqual(i18n.tr("Abbrechen"), "Cancel")
        self.assertEqual(i18n.tr("Drucker „{n}“ gibt es nicht", n=1), "Drucker „1“ gibt es nicht")  # kein Eintrag -> deutsch
        self.assertEqual(i18n.tr("{n} Aufträge abbrechen? Sie werden nicht gedruckt.", n=3),
                         "Cancel 3 jobs? They will not be printed.")
        i18n.set_language("pt_BR")
        self.assertEqual(i18n.tr("Ja"), "Sim")
        i18n.set_language("de")
        self.assertEqual(i18n.tr("Abbrechen"), "Abbrechen")
        self.assertEqual(i18n.tr(None), None)

    def test_unbekannte_sprache_ist_deutsch(self):
        self.assertEqual(i18n.set_language("xx"), "de")
        self.assertEqual(i18n.current(), "de")


class ConsoleOutput(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("de")

    def test_konsole_und_mehrzahl(self):
        import contextlib
        import io
        from druck import manager, ui
        i18n.set_language("fr")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ui.ok("Keine Änderung.")
            ui.err("Keine Warteschlange gefunden")
        out = buf.getvalue()
        self.assertIn("Aucune modification.", out)
        self.assertIn("[ERR]", out)
        self.assertEqual(manager._plural(1, "Auftrag wartet", "Aufträge warten"), "1 travail en attente")
        self.assertEqual(manager._plural(3, "Auftrag wartet", "Aufträge warten"), "3 travaux en attente")
        i18n.set_language("de")
        self.assertEqual(manager._plural(3, "Auftrag wartet", "Aufträge warten"), "3 Aufträge warten")

    def test_ja_antwort_je_sprache(self):
        from druck import ui
        for code, yes in (("de", "j"), ("de", "y"), ("fr", "o"), ("it", "s"), ("es", "s"), ("pt_BR", "s"), ("en", "y")):
            i18n.set_language(code)
            self.assertTrue(ui.is_yes(yes + "i"), (code, yes))
            self.assertFalse(ui.is_yes("n"), code)


class Detection(unittest.TestCase):
    def test_systemsprache(self):
        d = i18n.detect
        self.assertEqual(d({"LANG": "pt_PT.UTF-8"}), "pt_BR")
        self.assertEqual(d({"LANG": "de_CH.UTF-8"}), "de")
        self.assertEqual(d({"LANG": "fr_BE.UTF-8"}), "fr")
        self.assertEqual(d({"LC_ALL": "es_MX.UTF-8", "LANG": "de_DE.UTF-8"}), "es")
        self.assertEqual(d({"LANGUAGE": "it:en"}), "it")
        self.assertEqual(d({"LANG": "ja_JP.UTF-8"}), "en")      # unbekannt -> Englisch
        self.assertEqual(d({"LANG": "C"}), "de")
        self.assertEqual(d({}), "de")


if __name__ == "__main__":
    unittest.main()


class LiveSwitch(unittest.TestCase):
    """Sprache im laufenden Fenster wechseln. Läuft in einem eigenen Prozess mit echtem Tk
    (die übrigen GUI-Tests ersetzen tkinter durch Attrappen); ohne grafische Sitzung übersprungen."""

    SKRIPT = r"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import tkinter as tk
from druck import gui, i18n
from druck.context import Context
from druck.sh import Shell
try:
    root = tk.Tk()
except tk.TclError:
    sys.exit(77)
gui.App._startup = lambda self: None
tmp = Path(tempfile.mkdtemp())
i18n.set_language("de")
app = gui.App(root, Context(sh=Shell(dry_run=True), home=tmp, tmp=tmp, user="x"))
root.update()
app.log.write("\x1b[32mgrün\x1b[0m\n")
app.select_tab("log")
app.queue_var.set("Buero")
app.dry_var.set(True)
i18n.set_language("fr")
app.apply_language_live()
root.update()
assert app.status.cget("text") == "Prêt.", app.status.cget("text")
assert app._active_tab == "log"
assert app.queue_var.get() == "Buero"
assert app.dry_var.get() is True
assert "grün" in app.log.text.get("1.0", "end")
assert "green" in app.log.text.tag_names("1.0")
assert len(root.winfo_children()) == 3, len(root.winfo_children())
i18n.set_language("pt_BR")
app.apply_language_live()
root.update()
assert app.status.cget("text") == "Pronto."
print("ok")
"""

    def test_fenster_wird_neu_aufgebaut(self):
        import subprocess
        import sys
        from pathlib import Path
        wurzel = str(Path(__file__).resolve().parent.parent)
        r = subprocess.run([sys.executable, "-c", self.SKRIPT, wurzel], capture_output=True, text=True, timeout=60)
        if r.returncode == 77:
            self.skipTest("keine grafische Sitzung")
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertIn("ok", r.stdout)
