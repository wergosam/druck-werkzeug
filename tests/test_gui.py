import sys, threading, types, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from druck import guicore as g
from druck import ui


class TestCore(unittest.TestCase):
    def test_ansi_state_across_chunks(self):
        st = set()
        a = g.parse_ansi("\x1b[32m[OK]", st)
        b = g.parse_ansi(" weiter\x1b[0m ende\x1b[2K", st)
        self.assertEqual(a, [("[OK]", ("green",))])
        self.assertEqual(b, [(" weiter", ("green",)), (" ende", ())])
        self.assertEqual(g.parse_ansi("\x1b[1m\x1b[31mX\x1b[33mY", set()),
                         [("X", ("bold", "red")), ("Y", ("bold", "yellow"))])

    def test_detect_prompt(self):
        self.assertEqual(g.detect_prompt(":: Proceed with installation? [Y/n] "), ("yn", True))
        self.assertEqual(g.detect_prompt("Overwrite? [y/N]"), ("yn", False))
        self.assertEqual(g.detect_prompt("[sudo] password for me: "), ("password", False))
        self.assertIsNone(g.detect_prompt("downloading... 50%"))
        self.assertEqual(g.last_line("a\nb\n\n:: Proceed? [Y/n] "), ":: Proceed? [Y/n]")

    def test_run_pty_answers_prompt(self):
        out, asked = [], []
        def on_prompt(kind, text):
            asked.append((kind, text)); return "y"
        rc = g.run_pty(["sh", "-c", 'printf "Weiter? [Y/n] "; read a; echo "antwort=$a"; exit 3'],
                       {"PATH": "/usr/bin:/bin"}, out.append, on_prompt)
        self.assertEqual(rc, 3)
        self.assertEqual(asked, [("yn", "Weiter? [Y/n]")])
        self.assertIn("antwort=y", "".join(out))

    def test_run_pty_no_prompt_and_no_echo(self):
        out = []
        rc = g.run_pty(["sh", "-c", "echo hallo; echo fehler >&2"], {"PATH": "/usr/bin:/bin"},
                       out.append, lambda k, t: "n")
        text = "".join(out)
        self.assertEqual(rc, 0)
        self.assertIn("hallo", text); self.assertIn("fehler", text)

    def test_bridge_roundtrip_and_exception(self):
        b = g.Bridge(); res = {}
        def worker():
            res["v"] = b.call(lambda x: x * 2, 21)
            try: b.call(lambda: 1 / 0)
            except ZeroDivisionError: res["exc"] = True
        t = threading.Thread(target=worker); t.start()
        while t.is_alive():
            b.pump(); t.join(0.01)
        self.assertEqual(res, {"v": 42, "exc": True})

    def test_queue_writer(self):
        b = g.Bridge(); w = g.QueueWriter(b.out)
        print("zeile", file=w)
        self.assertEqual(b.drain_output(), "zeile\n")
        self.assertFalse(w.isatty())


# ---------------------------------------------------------------- tkinter-Attrappe
class _W:
    def __init__(self, *a, **k): self.kw = k
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        return lambda *a, **k: _W()
    def yview(self, *a): return (0.0, 1.0)


class _Text(_W):
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self.buf = []
    def insert(self, idx, text, tags=()): self.buf.append((text, tags))
    def delete(self, *a): self.buf.clear()
    def get(self, *a): return "".join(t for t, _ in self.buf)


class _Tree(_W):
    """Minimaler ttk.Treeview: Zeilen, Reihenfolge, Markierung."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self.rows = {}; self.order = []; self._sel = []
    def insert(self, parent, index, iid=None, values=(), tags=()):
        self.rows[iid] = (tuple(values), tuple(tags)); self.order.insert(index, iid); return iid
    def item(self, iid, **kw):
        v, t = self.rows[iid]; self.rows[iid] = (tuple(kw.get("values", v)), tuple(kw.get("tags", t)))
    def delete(self, iid):
        self.rows.pop(iid); self.order.remove(iid); self._sel = [x for x in self._sel if x != iid]
    def get_children(self, *a): return tuple(self.order)
    def move(self, iid, parent, index): self.order.remove(iid); self.order.insert(index, iid)
    def selection(self): return tuple(self._sel)
    def selection_set(self, *ids): self._sel = list(ids)


class _Var:
    def __init__(self, value="", **k): self.v = value
    def get(self): return self.v
    def set(self, v): self.v = v


class _Root(_W):
    def __init__(self): super().__init__(); self.cb = []
    def after(self, ms, fn): self.cb.append(fn)


def install_fake_tk():
    tk = types.ModuleType("tkinter")
    for n in ("Toplevel", "Listbox", "Frame", "Canvas", "Button", "Label"): setattr(tk, n, _W)
    tk.Text, tk.Tk, tk.TclError = _Text, _Root, Exception
    tk.StringVar = tk.BooleanVar = tk.Variable = _Var
    ttk = types.ModuleType("tkinter.ttk")
    for n in ("Frame", "Label", "Button", "Checkbutton", "Entry", "Combobox", "Scrollbar", "PanedWindow",
              "Notebook", "Progressbar"): setattr(ttk, n, type(n, (_W,), {}))
    ttk.Treeview = _Tree
    class Style(_W):
        def theme_names(self): return []
    ttk.Style = Style
    mb = types.ModuleType("tkinter.messagebox")
    mb.calls = []
    mb.askyesno = lambda *a, **k: (mb.calls.append(a), True)[1]
    mb.showinfo = mb.askokcancel = lambda *a, **k: True
    sd = types.ModuleType("tkinter.simpledialog"); sd.askstring = lambda *a, **k: "geheim"
    fd = types.ModuleType("tkinter.filedialog"); fd.asksaveasfilename = lambda **k: ""
    font = types.ModuleType("tkinter.font")
    font.nametofont = lambda n: _W()
    tk.ttk, tk.messagebox, tk.simpledialog, tk.filedialog, tk.font = ttk, mb, sd, fd, font
    for name, m in (("tkinter", tk), ("tkinter.ttk", ttk), ("tkinter.messagebox", mb),
                    ("tkinter.simpledialog", sd), ("tkinter.filedialog", fd), ("tkinter.font", font)):
        sys.modules[name] = m
    return mb


class TestGuiSmoke(unittest.TestCase):
    """Baut App + führt Jobs mit gefälschtem tkinter aus: fängt Namens-/Ablauffehler ab."""

    @classmethod
    def setUpClass(cls):
        cls.saved = {k: sys.modules.get(k) for k in
                     ("tkinter", "tkinter.ttk", "tkinter.messagebox", "tkinter.simpledialog",
                      "tkinter.filedialog", "tkinter.font", "druck.gui")}
        cls.mb = install_fake_tk()
        sys.modules.pop("druck.gui", None)
        from druck import gui, manager
        cls.gui = gui
        cls._orig_snapshot = manager.snapshot
        manager.snapshot = lambda ctx: manager.Snapshot(error="Testumgebung", stamp=0.0)  # kein echtes CUPS

    @classmethod
    def tearDownClass(cls):
        from druck import manager
        manager.snapshot = cls._orig_snapshot
        for k, v in cls.saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v
        ui.hooks.ask = ui.hooks.confirm = ui.hooks.choose = None
        ui.enable_color(False)

    def make(self):
        import tempfile
        from druck.context import Context
        from druck.sh import Shell
        t = Path(tempfile.mkdtemp())
        ctx = Context(sh=Shell(dry_run=True), home=t, tmp=t, user="x")
        return self.gui.App(_Root(), ctx)

    def wait(self, app):
        app.thread.join(5)
        for _ in range(3): app._pump()

    def test_job_output_dialog_and_verdict(self):
        from druck.commands.filtertest import FilterResult
        app = self.make()
        asked_confirm = []
        orig_askyesno = self.gui.MessageDialog.askyesno
        self.gui.MessageDialog.askyesno = classmethod(
            lambda cls, parent, title, msg, default_yes=True: (asked_confirm.append(msg), True)[1]
        )
        try:
            def job(ctx):
                ui.ok("hallo")
                assert ui.confirm("Frage?") is True          # läuft über Hook -> Bridge -> MessageDialog
                assert ui.choose("w", ["a", "b"]) is None    # ChooseDialog (gefälscht) -> None
                return FilterResult(True, True)
            app.start("Test", job)
            # Hauptschleife simulieren, solange der Thread läuft
            while app.thread.is_alive():
                app._pump(); app.thread.join(0.01)
            self.wait(app)
        finally:
            self.gui.MessageDialog.askyesno = orig_askyesno
        text = app.log.text.get()
        self.assertIn("hallo", text)
        self.assertIn("▶ Test", text)
        self.assertTrue(any("Frage?" in str(c) for c in asked_confirm))
        self.assertFalse(app.running)

    def test_exception_is_reported_not_raised(self):
        app = self.make()
        app.start("Boom", lambda ctx: 1 / 0)
        while app.thread.is_alive():
            app._pump(); app.thread.join(0.01)
        self.wait(app)
        self.assertIn("ZeroDivisionError", app.log.text.get())
        self.assertFalse(app.running)

    def test_quiet_startup_job(self):
        app = self.make()
        seen = []
        app.start("Startprüfung", lambda ctx: seen.append(1), quiet=True)
        while app.thread.is_alive():
            app._pump(); app.thread.join(0.01)
        self.wait(app)
        self.assertEqual(seen, [1])
        self.assertNotIn("▶", app.log.text.get())          # leise: keine Kopfzeile im Protokoll
        self.assertFalse(app.running)

    def test_startup_respects_flag(self):
        app = self.make()
        app.ctx.startup = False
        app._startup()
        self.assertIsNone(app.thread)                      # kein Job gestartet

    def test_settings_dialog_starts_job(self):
        app = self.make()
        jobs = []
        app.start = lambda title, job, quiet=False: jobs.append((title, job))
        self.gui.ParamDialog.ask = classmethod(lambda cls, parent, title, fields, intro="", ok_text="Start":
                                                {"session": False, "perm": True, "stop": False})
        app.act_settings()
        self.assertEqual([t for t, _ in jobs], ["Einstellungen"])
        from druck import settings
        seen = []
        orig, settings.apply = settings.apply, lambda ctx, a, b, c=None: seen.append((a, b, c))
        try:
            jobs[0][1](app.ctx)
        finally:
            settings.apply = orig
        self.assertEqual(seen, [(False, True, False)])

    def test_alle_tooltips_sind_uebersetzt(self):
        import importlib
        from druck import i18n
        for code in [c for c in i18n.LANGUAGES if c != "de"]:
            table = importlib.import_module(f"druck.translations.{code}").T
            fehlend = [k for k, v in self.gui.TIPS.items() if v not in table]
            self.assertEqual(fehlend, [], code)

    def test_sprache_wird_gespeichert(self):
        from druck import i18n, settings
        app = self.make()
        app.start = lambda title, job, quiet=False, stay=False: None
        shown = []
        orig_info = self.gui.MessageDialog.showinfo
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        self.gui.ParamDialog.ask = classmethod(lambda cls, parent, title, fields, intro="", ok_text="Start":
                                               {"lang": "Français", "session": True, "perm": False, "stop": True})
        try:
            umgebaut = []
            app.apply_language_live = lambda: umgebaut.append(True)
            app.act_settings()
            self.assertEqual(settings.get(app.ctx, "language"), "fr")
            self.assertEqual(i18n.current(), "fr")
            self.assertEqual(umgebaut, [True])          # Oberfläche wird sofort neu aufgebaut
            self.assertEqual(shown, [])                 # kein „Neustart nötig“-Hinweis
            # Schlägt der Neuaufbau fehl, kommt der Hinweis auf den Neustart
            app.apply_language_live = lambda: 1 / 0
            i18n.set_language("de")
            app.act_settings()
            self.assertTrue(shown and "Sprache" in shown[0])
        finally:
            self.gui.MessageDialog.showinfo = orig_info
            i18n.set_language("de")

    def test_findings_view(self):
        from druck.findings import Findings
        app = self.make()
        f = Findings(); f.bad.append("kaputt"); f.flags.add("copies")
        app.show_findings(f)
        txt = app.findings_view.text.get()
        self.assertIn("kaputt", txt); self.assertIn("Kopien-Limit", txt)

    def test_sudo_password_hook(self):
        app = self.make()
        orig_ask = self.gui.TextPromptDialog.ask
        self.gui.TextPromptDialog.ask = classmethod(
            lambda cls, parent, title, prompt, show=None, ok_text="OK": "geheim"
        )
        try:
            self.assertEqual(app._d_password(False), "geheim")
        finally:
            self.gui.TextPromptDialog.ask = orig_ask
        self.assertIsNotNone(ui.hooks.choose)


    # ---- Reiter „Drucker“ und „Aufträge“ -------------------------------------
    def _snap(self, printers=None, jobs=None, default="Buero"):
        from druck import manager as m
        printers = printers if printers is not None else [
            m.Printer("Buero", state="idle", uri="usb://HP/Envy", description="HP Envy", location="Arbeitszimmer",
                      is_default=True, jobs=1),
            m.Printer("Netz", state="paused", reason="Papierstau", uri="ipp://10.0.0.5/ipp/print")]
        jobs = jobs if jobs is not None else [
            m.Job("Buero-4", "Buero", 4, user="anna", size=2048, when="Sat Nov 28 09:46:17 2026", title="Brief.odt"),
            m.Job("Netz-5", "Netz", 5, user="anna", size=10, when="Sat Nov 28 09:50:00 2026")]
        return m.Snapshot(printers=printers, jobs=jobs, default=default, stamp=1.0)

    def test_reiter_zeigen_drucker_und_auftraege(self):
        app = self.make()
        app._apply_snapshot(self._snap())
        t = app.printer_page.tree
        self.assertEqual(t.order, ["Buero", "Netz"])
        self.assertEqual(t.rows["Buero"][0][:6], ("★", "Buero", "Bereit", "USB", "…", "1"))
        self.assertIn("Pausiert (Papierstau)", t.rows["Netz"][0][2])
        self.assertEqual(t.rows["Netz"][1], ("warn",))
        j = app.job_page.tree
        self.assertEqual(j.order, ["Buero-4", "Netz-5"])
        self.assertEqual(j.rows["Buero-4"][0][2], "Brief.odt")
        self.assertEqual(j.rows["Netz-5"][0][2], "(nicht sichtbar)")
        self.assertEqual(j.rows["Netz-5"][0][-1], "Wartet (Drucker pausiert)")

    def test_zeilen_werden_abgeglichen_markierung_bleibt(self):
        from druck import manager as m
        app = self.make()
        app._apply_snapshot(self._snap())
        app.printer_page.tree.selection_set("Netz")
        app._apply_snapshot(self._snap(printers=[m.Printer("Netz", state="idle", uri="ipp://x/")], jobs=[]))
        t = app.printer_page.tree
        self.assertEqual(t.order, ["Netz"])
        self.assertEqual(t.selection(), ("Netz",))              # Markierung blieb erhalten
        self.assertEqual(t.rows["Netz"][0][2], "Bereit")
        self.assertEqual(app.job_page.tree.order, [])

    def test_fehlerzustand_und_leere_liste(self):
        from druck import manager as m
        app = self.make()
        app._apply_snapshot(m.Snapshot(error="Der Druckdienst CUPS ist nicht erreichbar.", stamp=1.0))
        self.assertEqual(app.printer_page.tree.order, [])
        self.assertIn("nicht erreichbar", app.printer_page.info_text)
        self.assertIn("systemctl start cups", app.job_page.info_text)
        app._apply_snapshot(m.Snapshot(stamp=1.0))
        self.assertEqual(app.printer_page.tree.order, [])

    def test_aktion_ohne_markierung_fragt_nach(self):
        from druck import manager as m
        calls = []
        orig = m.set_enabled; m.set_enabled = lambda *a: calls.append(a)
        shown = []
        orig_info = self.gui.MessageDialog.showinfo
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app = self.make()
            app._apply_snapshot(self._snap())
            app.printer_page.tree.selection_set()                # Vorauswahl aufheben: nichts markiert
            app.act_printer_pause()
        finally:
            m.set_enabled = orig; self.gui.MessageDialog.showinfo = orig_info
        self.assertEqual(calls, [])
        self.assertTrue(shown and "markieren" in shown[0])
        self.assertFalse(app.running)

    def test_aktion_pausieren_bleibt_auf_reiter(self):
        from druck import manager as m
        calls = []
        orig = m.set_enabled; m.set_enabled = lambda ctx, n, en: (calls.append((n, en)), True)[1]
        try:
            app = self.make()
            app._apply_snapshot(self._snap())
            app.printer_page.tree.selection_set("Buero")
            app.act_printer_pause()
            self.wait(app)
        finally:
            m.set_enabled = orig
        self.assertEqual(calls, [("Buero", False)])
        self.assertEqual(app._active_tab, "printers")           # kein Sprung ins Protokoll
        self.assertFalse(app.running)

    def test_fehlgeschlagene_aktion_zeigt_protokoll(self):
        from druck import manager as m
        orig = m.set_default; m.set_default = lambda ctx, n: False
        try:
            app = self.make()
            app._apply_snapshot(self._snap())
            app.printer_page.tree.selection_set("Netz")
            app.act_printer_default()
            self.wait(app)
        finally:
            m.set_default = orig
        self.assertEqual(app._active_tab, "log")
        self.assertFalse(app.running)

    def test_alle_auftraege_abbrechen_nach_rueckfrage(self):
        from druck import manager as m
        calls = []
        orig = m.cancel_all; m.cancel_all = lambda ctx, ps: (calls.append(list(ps)), True)[1]
        asked = []
        orig_ask = self.gui.MessageDialog.askyesno
        self.gui.MessageDialog.askyesno = classmethod(lambda cls, parent, title, msg, default_yes=True: (asked.append(msg), True)[1])
        try:
            app = self.make()
            app._apply_snapshot(self._snap())
            app._snap = self._snap()
            app.act_job_cancel_all()
            self.wait(app)
        finally:
            m.cancel_all = orig; self.gui.MessageDialog.askyesno = orig_ask
        self.assertEqual(calls, [["Buero", "Netz"]])
        self.assertTrue(asked and "2" in asked[0])


    def test_standarddrucker_wird_vorgewaehlt(self):
        app = self.make()
        app._apply_snapshot(self._snap())
        self.assertEqual(app.printer_page.selected(), ["Buero"])

    def test_details_fuellstaende_und_hinweise(self):
        from druck import manager as m
        app = self.make()
        app._apply_snapshot(self._snap())
        d = m.Details(markers=[m.Marker("Black Ink", 80, "#000000", "ink-cartridge"),
                               m.Marker("Waste", -3, "", "waste-ink")],
                      reasons=[("warn", "Papier ist leer")], model="HP Envy")
        app._apply_details("Buero", d)
        title, reasons, markers, msg = app.printer_page.detail_state
        self.assertEqual(title, "Details: Buero – HP Envy")
        self.assertEqual(reasons, [("warn", "Papier ist leer")])
        self.assertEqual(markers[0], ("Black Ink", 80, "#000000", "80 %", ""))
        self.assertEqual(markers[1][3:], ("noch vorhanden", "Auffangbehälter: 100 % = voll"))
        self.assertEqual(msg, "")

    def test_details_ohne_fuellstaende_erklaert_es(self):
        from druck import manager as m
        app = self.make()
        app._apply_snapshot(self._snap())
        app._apply_details("Buero", m.Details())
        self.assertIn("keine Füllstände", app.printer_page.detail_state[3])
        app._apply_details("Buero", m.Details(error="ipptool fehlt"))
        self.assertEqual(app.printer_page.detail_state[3], "ipptool fehlt")

    def test_voreinstellungen_nur_geaenderte_werden_gespeichert(self):
        from druck import manager as m
        calls = []
        orig = m.set_options
        m.set_options = lambda ctx, n, ch, system_wide=False: (calls.append((n, ch, system_wide)), True)[1]
        opts = [m.Option("PageSize", "Papierformat", [("Letter", "Letter"), ("A4", "A4")], "Letter"),
                m.Option("Duplex", "Beidseitig drucken", [("None", "Nein (einseitig)"),
                                                          ("DuplexNoTumble", "Ja – an der langen Kante wenden")], "None")]
        seen = {}
        orig_ask = self.gui.ParamDialog.ask
        def fake_ask(parent, title, fields, intro="", ok_text="Start"):
            seen["fields"] = fields
            return {"PageSize": "A4", "Duplex": "Nein (einseitig)", "_all": True}
        self.gui.ParamDialog.ask = staticmethod(fake_ask)
        try:
            app = self.make()
            app._show_options("Buero", opts)
            self.wait(app)
        finally:
            m.set_options = orig; self.gui.ParamDialog.ask = orig_ask
        self.assertEqual(calls, [("Buero", {"PageSize": "A4"}, True)])     # Duplex unverändert -> nicht enthalten
        self.assertEqual(seen["fields"][0]["default"], "Letter")
        self.assertEqual(seen["fields"][-1]["kind"], "check")

    def test_voreinstellungen_ohne_optionen_meldet(self):
        shown = []
        orig_info = self.gui.MessageDialog.showinfo
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app = self.make()
            app._show_options("Buero", [])
        finally:
            self.gui.MessageDialog.showinfo = orig_info
        self.assertTrue(shown and "keine einstellbaren Optionen" in shown[0])

    def test_ueber_zeigt_version(self):
        from druck import __version__
        shown = []
        orig_info = self.gui.MessageDialog.showinfo
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app = self.make()
            app.act_about()
        finally:
            self.gui.MessageDialog.showinfo = orig_info
        self.assertTrue(shown and __version__ in shown[0] and "GPL" in shown[0])
        self.assertIn("about", self.gui.TIPS)


    def test_drucker_hinzufuegen(self):
        from druck import manager as m
        calls = []
        orig = m.add_network_printer
        m.add_network_printer = lambda ctx, n, a, make_default=False: (calls.append((n, a, make_default)), True)[1]
        asked = {}
        orig_ask = self.gui.ParamDialog.ask
        def fake_ask(parent, title, fields, intro="", ok_text="Start"):
            asked["name_default"] = fields[0]["default"]
            return {"name": " Brother ", "addr": " 192.168.1.50 ", "default": True}
        self.gui.ParamDialog.ask = staticmethod(fake_ask)
        try:
            app = self.make()
            app._apply_snapshot(self._snap(printers=[m.Printer("Netzwerkdrucker")]))
            app.act_printer_add()
            self.wait(app)
        finally:
            m.add_network_printer = orig; self.gui.ParamDialog.ask = orig_ask
        self.assertEqual(asked["name_default"], "Netzwerkdrucker-2")      # Vorschlag kollidiert nicht
        self.assertEqual(calls, [("Brother", "192.168.1.50", True)])

    def test_drucker_hinzufuegen_ohne_adresse_fragt_nach(self):
        shown = []
        orig_ask, orig_info = self.gui.ParamDialog.ask, self.gui.MessageDialog.showinfo
        self.gui.ParamDialog.ask = staticmethod(lambda *a, **k: {"name": "X", "addr": " ", "default": False})
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app = self.make()
            app.act_printer_add()
        finally:
            self.gui.ParamDialog.ask, self.gui.MessageDialog.showinfo = orig_ask, orig_info
        self.assertTrue(shown and "Adresse" in shown[0])
        self.assertFalse(app.running)


    def test_ampel_gruen_gelb_rot(self):
        from druck import manager as m
        app = self.make()
        app._apply_snapshot(self._snap(printers=[m.Printer("Buero", state="idle", is_default=True)], jobs=[]))
        info = app.printer_page.info_text
        self.assertIn("Alles in Ordnung", info)
        self.assertIn("Standarddrucker: Buero", info)
        app._apply_snapshot(self._snap())                                   # „Netz“ ist pausiert
        info = app.printer_page.info_text
        self.assertIn("Es gibt Hinweise", info)
        self.assertIn("„Netz“ ist pausiert (Papierstau)", info)
        app._apply_details("Buero", m.Details(reasons=[("err", "Papierstau – bitte Stau beseitigen")]))
        self.assertIn("Es gibt ein Problem", app.printer_page.info_text)    # Details färben die Ampel
        app._apply_snapshot(m.Snapshot(error="Der Druckdienst CUPS ist nicht erreichbar.", stamp=1.0))
        self.assertIn("CUPS neu starten", app.printer_page.info_text)

    def test_ampel_begrenzt_zahl_der_hinweise(self):
        from druck import manager as m
        app = self.make()
        ps = [m.Printer(f"P{i}", state="paused") for i in range(6)]
        app._apply_snapshot(self._snap(printers=ps, jobs=[], default="P0"))
        info = app.printer_page.info_text
        self.assertEqual(info.count("•"), 4)
        self.assertIn("und 2 weitere", info)

    def test_cups_neustart_nach_rueckfrage(self):
        from druck import manager as m
        calls = []
        orig = m.restart_cups; m.restart_cups = lambda ctx: (calls.append(1), True)[1]
        answers = iter([False, True])
        orig_ask = self.gui.MessageDialog.askyesno
        self.gui.MessageDialog.askyesno = classmethod(lambda cls, parent, title, msg, default_yes=True: next(answers))
        try:
            app = self.make()
            app.act_cups_restart()                     # „Nein“: nichts passiert
            self.assertEqual(calls, [])
            app.act_cups_restart()                     # „Ja“
            self.wait(app)
        finally:
            m.restart_cups = orig; self.gui.MessageDialog.askyesno = orig_ask
        self.assertEqual(calls, [1])
        self.assertEqual(app._active_tab, "printers")


    def _mk_backup(self, app, stamp, tar=True):
        d = app.ctx.home / f"druck-backup-{stamp}"
        d.mkdir(exist_ok=True)
        if tar:
            (d / "etc-cups.tar.gz").write_bytes(b"x")
        return d

    def _run_backups(self, app, pick, yes=True):
        """act_backups mit vorgegebener Auswahl; liefert (Aufrufe von create/restore, Hinweise)."""
        calls, shown, options = [], [], {}
        bk = self.gui.backup
        orig = (bk.create, bk.restore, self.gui.ChooseDialog.ask, self.gui.MessageDialog.askyesno,
                self.gui.MessageDialog.showinfo)
        bk.create = lambda ctx: (calls.append(("create",)), True)[1]
        bk.restore = lambda ctx, path: (calls.append(("restore", Path(path).name)), True)[1]
        def ask(parent, title, prompt, opts):
            options["opts"] = opts
            return pick(opts)
        self.gui.ChooseDialog.ask = staticmethod(ask)
        self.gui.MessageDialog.askyesno = classmethod(lambda cls, parent, title, msg, default_yes=True: yes)
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app.act_backups()
            if app.thread is not None:              # nur warten, wenn wirklich ein Job gestartet wurde
                self.wait(app)
        finally:
            (bk.create, bk.restore, self.gui.ChooseDialog.ask, self.gui.MessageDialog.askyesno,
             self.gui.MessageDialog.showinfo) = orig
        return calls, shown, options["opts"]

    def test_sicherungen_neue_anlegen(self):
        app = self.make()
        self._mk_backup(app, "20261101-080000")
        calls, shown, opts = self._run_backups(app, lambda o: 0)
        self.assertEqual(calls, [("create",)])
        self.assertIn("neue Sicherung", opts[0])
        self.assertEqual(len(opts), 2)

    def test_sicherungen_zurueckspielen_nach_rueckfrage(self):
        app = self.make()
        self._mk_backup(app, "20261101-080000")
        self._mk_backup(app, "20261128-101500")
        calls, _, opts = self._run_backups(app, lambda o: 1)               # 1 = neueste Sicherung
        self.assertEqual(calls, [("restore", "druck-backup-20261128-101500")])
        self.assertIn("28.11.2026 10:15", opts[1])
        calls, _, _ = self._run_backups(app, lambda o: 2, yes=False)       # Rückfrage mit „Nein“
        self.assertEqual(calls, [])

    def test_sicherungen_abbruch_und_unvollstaendig(self):
        app = self.make()
        self._mk_backup(app, "20261101-080000", tar=False)
        calls, shown, _ = self._run_backups(app, lambda o: None)
        self.assertEqual((calls, shown), ([], []))
        calls, shown, _ = self._run_backups(app, lambda o: 1)
        self.assertEqual(calls, [])
        self.assertTrue(shown and "unvollständig" in shown[0])


    def test_pausieren_knopf_schaltet_um(self):
        app = self.make()
        app._apply_snapshot(self._snap())                                  # „Buero“ bereit, „Netz“ pausiert
        app.printer_page.tree.selection_set("Buero")
        app._printer_selected(["Buero"])
        self.assertEqual(app.btn_pause.label, "Pausieren")
        app.printer_page.tree.selection_set("Netz")
        app._printer_selected(["Netz"])
        self.assertEqual(app.btn_pause.label, "Fortsetzen")

    def test_pausieren_knopf_ruft_passende_aktion(self):
        from druck import manager as m
        calls = []
        orig = m.set_enabled; m.set_enabled = lambda ctx, n, en: (calls.append((n, en)), True)[1]
        try:
            app = self.make()
            app._apply_snapshot(self._snap())
            app.printer_page.tree.selection_set("Netz")
            app.act_printer_pause_toggle(); self.wait(app)                 # pausiert -> fortsetzen
            app.printer_page.tree.selection_set("Buero")
            app.act_printer_pause_toggle(); self.wait(app)                 # bereit -> pausieren
        finally:
            m.set_enabled = orig
        self.assertEqual(calls, [("Netz", True), ("Buero", False)])

    def test_umbenennen_nach_rueckfrage(self):
        from druck import manager as m
        calls = []
        orig = m.rename_printer; m.rename_printer = lambda ctx, o, n: (calls.append((o, n)), True)[1]
        answers = {"ask": iter([{"name": " Neuer-Name "}, {"name": "Neuer-Name"}, {"name": "Buero"}]),
                   "yes": iter([False, True])}
        shown = []
        o_ask, o_yes, o_info = self.gui.ParamDialog.ask, self.gui.MessageDialog.askyesno, self.gui.MessageDialog.showinfo
        self.gui.ParamDialog.ask = staticmethod(lambda *a, **k: next(answers["ask"]))
        self.gui.MessageDialog.askyesno = classmethod(lambda cls, parent, title, msg, default_yes=True: next(answers["yes"]))
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app = self.make()
            app._apply_snapshot(self._snap())
            app.printer_page.tree.selection_set("Buero")
            app.act_printer_rename()                                       # Rückfrage mit „Nein“
            self.assertEqual(calls, [])
            app.act_printer_rename()                                       # Rückfrage mit „Ja“
            self.wait(app)
            app._apply_snapshot(self._snap())                              # Liste nach dem Job neu, Markierung setzen
            app.printer_page.tree.selection_set("Buero")
            app.act_printer_rename()                                       # gleicher Name -> Hinweis
        finally:
            m.rename_printer = orig
            self.gui.ParamDialog.ask, self.gui.MessageDialog.askyesno, self.gui.MessageDialog.showinfo = o_ask, o_yes, o_info
        self.assertEqual(calls, [("Buero", "Neuer-Name")])
        self.assertTrue(shown and "anderen Namen" in shown[0])


    def test_assistent_leitet_zur_passenden_aktion(self):
        app = self.make()
        called = []
        names = ("act_detect", "act_printer_add", "act_auto", "act_repair", "act_backups")
        for n in names:
            setattr(app, n, (lambda n=n: called.append(n)))
        texts = [t for t, _ in app._assistant_choices()]
        self.assertEqual(len(texts), 7)
        picks = iter([0, 1, 2, 3, 4, 5, 6, None])
        orig = self.gui.ChooseDialog.ask
        self.gui.ChooseDialog.ask = staticmethod(lambda parent, title, prompt, opts: next(picks))
        try:
            for _ in range(7):
                app.act_assistant()
            self.assertEqual(called[:4], ["act_detect", "act_printer_add", "act_auto", "act_repair"])
            self.assertEqual(app._active_tab, "printers")            # zuletzt „umbenennen, pausieren …“ -> Reiter
            self.assertEqual(called[4], "act_backups")
            app.act_assistant()                                       # Abbrechen: nichts passiert
            self.assertEqual(len(called), 5)
        finally:
            self.gui.ChooseDialog.ask = orig

    def test_assistent_hat_klartext_ohne_fachbegriffe_im_titel(self):
        app = self.make()
        for text, fn in app._assistant_choices():
            self.assertTrue(callable(fn))
            self.assertNotIn("CUPS", text)
            self.assertNotIn("Queue", text)


    def test_fuellstand_spalte(self):
        from druck import manager as m
        app = self.make()
        app._apply_snapshot(self._snap())
        self.assertEqual(app.printer_page.tree.rows["Buero"][0][4], "…")            # noch nicht gelesen
        d = m.Details(markers=[m.Marker("Schwarz", 80, "#000000", "ink-cartridge"),
                               m.Marker("Magenta", 12, "#ff00ff", "ink-cartridge"),
                               m.Marker("Rest", 99, "", "waste-ink")])
        app._apply_all_details({"Buero": d, "Netz": m.Details(error="ipptool fehlt")})
        rows = app.printer_page.tree.rows
        self.assertEqual(rows["Buero"][0][4], "12 % Magenta")                         # Auffangbehälter zählt nicht
        self.assertEqual(rows["Netz"][0][4], "–")
        self.assertEqual(app._det_tried, {"Buero", "Netz"})
        app._apply_details("Buero", m.Details(markers=[m.Marker("Schwarz", 5, "", "toner")]))
        self.assertEqual(app.printer_page.tree.rows["Buero"][0][4], "5 % Schwarz")    # Einzelabruf aktualisiert die Spalte

    def test_autostart_knopf_nur_wenn_noetig(self):
        from druck import manager as m
        app = self.make()
        s = self._snap(); s.autostart = "enabled"
        app._apply_snapshot(s)
        self.assertFalse(app.btn_autostart._shown)
        s = self._snap(); s.autostart = "disabled"
        app._apply_snapshot(s)
        self.assertTrue(app.btn_autostart._shown)
        self.assertIn("startet nicht automatisch", app.printer_page.info_text)

    def test_autostart_aktivieren_nach_rueckfrage(self):
        from druck import manager as m
        calls = []
        orig = m.enable_autostart; m.enable_autostart = lambda ctx: (calls.append(1), True)[1]
        answers = iter([False, True])
        orig_ask = self.gui.MessageDialog.askyesno
        self.gui.MessageDialog.askyesno = classmethod(lambda cls, parent, title, msg, default_yes=True: next(answers))
        try:
            app = self.make()
            app.act_autostart()
            self.assertEqual(calls, [])
            app.act_autostart(); self.wait(app)
        finally:
            m.enable_autostart = orig; self.gui.MessageDialog.askyesno = orig_ask
        self.assertEqual(calls, [1])

    def test_bericht_speichern(self):
        import tempfile
        target = Path(tempfile.mkdtemp()) / "bericht.txt"
        shown = []
        o_fd = self.gui.filedialog.asksaveasfilename
        o_info = self.gui.MessageDialog.showinfo
        self.gui.filedialog.asksaveasfilename = lambda **kw: (kw["initialfile"].startswith("druck-bericht-") or 1/0) and str(target)
        self.gui.MessageDialog.showinfo = classmethod(lambda cls, parent, title, msg: shown.append(msg))
        try:
            app = self.make()
            app._save_report("Inhalt des Berichts\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "Inhalt des Berichts\n")
            self.assertTrue(shown and "Weitergeben" in shown[0] and str(target) in shown[0])
            self.gui.filedialog.asksaveasfilename = lambda **kw: ""                        # Abbrechen
            shown.clear()
            app._save_report("egal")
            self.assertEqual(shown, [])
        finally:
            self.gui.filedialog.asksaveasfilename = o_fd; self.gui.MessageDialog.showinfo = o_info


    def test_menuereihenfolge_und_trockenlauf(self):
        app = self.make()
        self.assertEqual([g for g, _ in app._actions()], ["Start", "Einrichten", "Prüfen", "Pakete"])
        app.dry_var.set(True)                                    # Haken (jetzt im Menü „Prüfen“) wirkt wie zuvor
        app.sync_ctx()
        self.assertTrue(app.ctx.dry_run and app.ctx.sh.dry_run)
        app.dry_var.set(False)
        app.sync_ctx()
        self.assertFalse(app.ctx.dry_run or app.ctx.sh.dry_run)


    def test_abhaengigkeiten_knopf_startet_pruefung(self):
        from druck import deps
        calls = []
        orig = deps.manual_check
        deps.manual_check = lambda ctx: (calls.append(1), True)[1]
        try:
            app = self.make()
            pakete = dict(app._actions())["Pakete"]
            self.assertIn("Abhängigkeiten prüfen …", [label for label, _, _ in pakete])
            app.act_deps()
            self.wait(app)
        finally:
            deps.manual_check = orig
        self.assertEqual(calls, [1])
        self.assertEqual(app._active_tab, "log")                  # Ausgabe der Prüfung im Protokoll


    def test_matrix_nur_unter_arch_sichtbar(self):
        from druck import distro
        app = self.make()
        def labels(pm):
            app.ctx._pm = pm
            return [label for _, items in app._actions() for label, _, _ in items]
        for pm in (distro.Apt(app.ctx.sh), distro.Dnf(app.ctx.sh), distro.Zypper(app.ctx.sh), distro.PackageManager(app.ctx.sh)):
            self.assertNotIn("Matrix-Test", labels(pm), pm.family)
            self.assertIn("Downgrade (ältere Version)", labels(pm))
        self.assertIn("Matrix-Test", labels(distro.Pacman(app.ctx.sh)))
        self.assertEqual(len(labels(distro.Pacman(app.ctx.sh))) - len(labels(distro.Apt(app.ctx.sh))), 1)

    def test_passwortdialog_nennt_root_bei_opensuse(self):
        from druck import distro
        seen = []
        orig = self.gui.TextPromptDialog.ask
        self.gui.TextPromptDialog.ask = staticmethod(lambda parent, title, msg, show="": seen.append(msg) or "pw")
        try:
            app = self.make()
            app.ctx._pm = distro.Zypper(app.ctx.sh)
            app._d_password(False)
            app.ctx._pm = distro.Apt(app.ctx.sh)
            app._d_password(False)
            app._d_password(True)
        finally:
            self.gui.TextPromptDialog.ask = orig
        self.assertIn("root", seen[0])
        self.assertNotIn("root", seen[1])
        self.assertTrue(seen[2].startswith("Falsches Passwort"))


if __name__ == "__main__":
    unittest.main()
