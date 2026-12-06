import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from druck import archive, pacman, testpdf, ui
from druck.commands import detect, hold
from druck.cupsutil import parse_ipp_attrs, copies_upper


class T(unittest.TestCase):
    def test_vercmp(self):
        v = pacman.vercmp
        self.assertEqual(v("2.1.1-4", "2.2.1-2"), -1)
        self.assertEqual(v("2.2.1-2", "2.2.1-2"), 0)
        self.assertEqual(v("2.10.0-1", "2.9.0-1"), 1)
        self.assertEqual(v("1:1.0-1", "2.0-1"), 1)
        self.assertEqual(v("1.0rc1-1", "1.0-1"), -1)
        self.assertEqual(v("1.0a-1", "1.0-1"), -1)
        self.assertEqual(v("1.0.1-1", "1.0-1"), 1)

    def test_archive_listing(self):
        html = ('<a href="libcupsfilters-2.1.1-4-x86_64.pkg.tar.zst">x</a>  05-Jan-2026 10:00  1M\n'
                '<a href="libcupsfilters-2.1.1-4-x86_64.pkg.tar.zst.sig">x</a>  05-Jan-2026 10:00  1K\n'
                '<a href="libcupsfilters-2.2.1-2-x86_64.pkg.tar.zst">x</a>  01-Mar-2026 10:00  1M\n'
                '<a href="libcupsfilters-docs-1.0-1-any.pkg.tar.zst">x</a>\n')
        e = archive.parse_listing("libcupsfilters", html)
        self.assertEqual([x.version for x in e], ["2.1.1-4", "2.2.1-2"])
        self.assertEqual(e[0].date, "05-Jan-2026 10:00")

    def test_ignorepkg(self):
        e = hold.edit_ignorepkg
        base = "[options]\nHoldPkg = pacman\n#IgnorePkg =\n\n[core]"
        a = e(base, "add", "libcupsfilters")
        self.assertIn("[options]\nIgnorePkg = libcupsfilters", a)
        self.assertEqual(e(a, "add", "libcupsfilters"), a)
        self.assertEqual(e("IgnorePkg = a libcupsfilters b", "remove", "libcupsfilters"), "IgnorePkg = a b")
        self.assertNotIn("IgnorePkg = ", e("IgnorePkg = libcupsfilters", "remove", "libcupsfilters"))

    def test_frame(self):
        W, H = 10, 6
        px = bytearray([255] * (W * H))
        for x in range(2, 8): px[1 * W + x] = 0; px[4 * W + x] = 0
        for y in range(1, 5): px[y * W + 2] = 0; px[y * W + 7] = 0
        self.assertEqual(testpdf.frame_size(b"P5\n10 6\n255\n" + bytes(px)), (6, 4, 10, 6))
        self.assertEqual(testpdf.frame_size(b"x"), (0, 0, 0, 0))

    def test_ipp(self):
        a = parse_ipp_attrs("    copies-supported (rangeOfInteger) = 1-99\n    printer-state (enum) = idle\n")
        self.assertEqual(copies_upper(a), 99)

    def test_lpinfo(self):
        txt = ("Device: uri = hp:/usb/ENVY_7640_series?serial=X\n\tclass = direct\n\tinfo = HP ENVY\n"
               "\tmake-and-model = HP ENVY 7640 series\n"
               "\tdevice-id = MFG:HP;CMD:LDL,PCL,URF;MDL:ENVY 7640 series;\n\tlocation = \n"
               "Device: uri = socket\n\tclass = network\n")
        d = detect.parse_lpinfo(txt)
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0].mfg, d[0].mdl, d[0].is_usb, d[0].driverless), ("HP", "ENVY 7640 series", True, True))


class TestDiagnose(unittest.TestCase):
    def test_block(self):
        from druck.commands.diagnose import printers_conf_block
        txt = "<Printer A>\nOption copies 1\n</Printer>\n<DefaultPrinter B>\nState Idle\n</DefaultPrinter>\n<Printer B2>\nX 1\n</Printer>\n"
        self.assertIn("Option copies 1", printers_conf_block(txt, "A"))
        b = printers_conf_block(txt, "B")
        self.assertIn("State Idle", b)
        self.assertNotIn("X 1", b)          # Standarddrucker-Block endet bei </DefaultPrinter>
        self.assertNotIn("copies", printers_conf_block(txt, "B2"))
        self.assertEqual(printers_conf_block(txt, "Z"), "")

    def test_recommendations(self):
        from druck.commands.diagnose import recommendations
        from druck.findings import Findings
        f = Findings(); f.flags |= {"copies", "libcf"}; f.bad.append("x")
        r = recommendations(f)
        self.assertTrue(r[0].startswith("Kopien-Limit"))
        self.assertTrue(any("libcupsfilters" in s for s in r))
        self.assertEqual(len(recommendations(Findings())), 3)
        g = Findings(); g.flags |= {"ippusb", "hplip"}
        self.assertTrue(any("parallel" in s for s in recommendations(g)))


AVAHI_IPP = (
    '+;enp3s0;IPv4;HP\\032ENVY;_ipp._tcp;local\n'
    '=;enp3s0;IPv4;HP\\032ENVY\\0327640\\032series\\032[3A4B5C];_ipp._tcp;local;HPDF1234.local;192.168.1.50;631;'
    '"txtvers=1" "rp=ipp/print" "ty=HP ENVY 7640 series" "product=(HP ENVY 7640 series)" '
    '"pdl=application/octet-stream,image/jpeg,image/urf" "URF=CP1,W8,DM1" "usb_MFG=HP" "usb_MDL=ENVY 7640 series"\n'
    '=;enp3s0;IPv6;HP\\032ENVY\\0327640\\032series\\032[3A4B5C];_ipp._tcp;local;HPDF1234.local;fe80::1234;631;"rp=ipp/print"\n'
    '=;wlp2s0;IPv4;HP\\032ENVY\\0327640\\032series\\032[3A4B5C];_ipp._tcp;local;HPDF1234.local;192.168.1.50;631;"rp=ipp/print"\n'
    '=;lo;IPv4;Lokal\\032USB;_ipp._tcp;local;localhost;127.0.0.1;60000;"rp=ipp/print"\n'
    '=;enp3s0;IPv4;B\\195\\188ro\\032Laser;_ipp._tcp;local;laser.local;192.168.1.60;631;"rp=ipp/print" "ty=Brother HL-L2350DW"\n'
)
AVAHI_SOCK = ('=;enp3s0;IPv4;HP\\032ENVY\\0327640\\032series\\032[3A4B5C];_pdl-datastream._tcp;local;HPDF1234.local;192.168.1.50;9100;"ty=HP"\n'
              '=;enp3s0;IPv4;Nur\\032Socket;_pdl-datastream._tcp;local;nsock.local;192.168.1.70;9100;"ty=Foo Bar 3000"\n')


class TestNetwork(unittest.TestCase):
    def setUp(self):
        from druck.commands import detect
        self.d = detect
        self.svcs = detect.parse_avahi(AVAHI_IPP) + detect.parse_avahi(AVAHI_SOCK)

    def test_parse_unescape_and_txt(self):
        s = self.d.parse_avahi(AVAHI_IPP)
        self.assertEqual(len(s), 5)                                  # '+'-Zeile ignoriert
        self.assertEqual(s[0].name, "HP ENVY 7640 series [3A4B5C]")
        self.assertEqual(s[0].txt["rp"], "ipp/print")
        self.assertEqual(s[0].txt["usb_MDL"], "ENVY 7640 series")
        self.assertEqual(s[3].name, "Lokal USB")
        self.assertEqual([x.name for x in s if "Laser" in x.name], ["Büro Laser"])   # UTF-8-Bytes

    def test_grouping(self):
        nets = self.d.group_services(self.svcs)
        names = [n.name for n in nets]
        self.assertEqual(names, ["Büro Laser", "HP ENVY 7640 series [3A4B5C]", "Nur Socket"])  # lo entfernt, dedupliziert
        hp = nets[1]
        self.assertEqual(hp.best.stype, "_ipp._tcp")                 # IPP vor Socket
        self.assertEqual((hp.best.proto, hp.best.address), ("IPv4", "192.168.1.50"))
        self.assertEqual(set(hp.services), {"_ipp._tcp", "_pdl-datastream._tcp"})

    def test_uri_hostname_or_ip(self):
        nets = {n.name: n for n in self.d.group_services(self.svcs)}
        hp = nets["HP ENVY 7640 series [3A4B5C]"]
        self.assertEqual(self.d.build_uri(hp.best, lambda h: True), "ipp://HPDF1234.local:631/ipp/print")
        self.assertEqual(self.d.build_uri(hp.best, lambda h: False), "ipp://192.168.1.50:631/ipp/print")
        sock = nets["Nur Socket"]
        self.assertEqual(self.d.build_uri(sock.best, lambda h: False), "socket://192.168.1.70:9100")

    def test_device_from_txt(self):
        hp = [n for n in self.d.group_services(self.svcs) if n.name.startswith("HP")][0]
        dev = self.d.net_to_device(hp, lambda h: False)
        self.assertEqual((dev.mfg, dev.mdl), ("HP", "ENVY 7640 series"))
        self.assertTrue(dev.driverless and dev.is_network and not dev.is_usb)
        self.assertIn("URF", dev.device_id["CMD"])
        self.assertIn("treiberlos", self.d.describe(dev))
        sock = [n for n in self.d.group_services(self.svcs) if n.name == "Nur Socket"][0]
        sd = self.d.net_to_device(sock, lambda h: False)
        self.assertFalse(sd.driverless)                              # Socket ohne IPP: PPD-Treiber nötig

    def test_merge_with_cups_dnssd(self):
        nets = self.d.group_services(self.svcs)
        cups = self.d.Device(uri="dnssd://HP%20ENVY%207640%20series%20%5B3A4B5C%5D._ipp._tcp.local/?uuid=x",
                             make_model="HP ENVY 7640 series")
        devs = self.d.merge_network([cups], nets, lambda h: False)
        self.assertEqual(len(devs), 3)                               # HP verschmolzen, 2 neue
        self.assertEqual(devs[0].uri, cups.uri)                      # CUPS-eigene URI bleibt
        self.assertEqual((devs[0].source, devs[0].address), ("cups+avahi", "192.168.1.50"))
        self.assertEqual(devs[0].name, "HP ENVY 7640 series [3A4B5C]")

    def test_avahi_scan_with_fake_shell(self):
        import tempfile
        from druck.context import Context
        from druck.sh import Shell, Result
        class Fake(Shell):
            def have(self, t): return True
            def run(self, cmd, **k):
                if cmd[0] == "avahi-browse":
                    return Result(0, {"_ipp._tcp": AVAHI_IPP, "_pdl-datastream._tcp": AVAHI_SOCK}.get(cmd[-1], ""))
                return Result(1)
        t = Path(tempfile.mkdtemp())
        nets = self.d.avahi_scan(Context(sh=Fake(), home=t, tmp=t, user="x"))
        self.assertEqual(len(nets), 3)

    def test_avahi_daemon_down(self):
        import tempfile
        from druck.context import Context
        from druck.sh import Shell, Result
        class Down(Shell):
            def have(self, t): return True
            def run(self, cmd, **k): return Result(1, "", "Daemon not running")
        t = Path(tempfile.mkdtemp())
        self.assertEqual(self.d.avahi_scan(Context(sh=Down(), home=t, tmp=t, user="x")), [])


class FakeSystemd:
    """Shell-Attrappe: simuliert systemctl für avahi und merkt sich alle Aufrufe."""
    def __init__(self, installed=True, active=False, socket=False, enabled="disabled",
                 socket_enabled="disabled", start_ok=True, dry=False, sudo_ok=True):
        from druck.sh import Shell
        outer = self
        self.state = dict(installed=installed, active=active, socket=socket,
                          enabled=enabled, socket_enabled=socket_enabled)
        self.calls, self.start_ok = [], start_ok

        class FS(Shell):
            def ensure_sudo(self, required=True): return sudo_ok
            def run(self, cmd, **k):
                from druck.sh import Result
                outer.calls.append(list(map(str, cmd)))
                st = outer.state
                if cmd[:2] == ["systemctl", "list-unit-files"]:
                    return Result(0, "avahi-daemon.service enabled\n" if st["installed"] else "0 unit files listed.\n")
                if cmd[:2] == ["systemctl", "is-active"]:
                    on = st["active"] if cmd[2].endswith(".service") else st["socket"]
                    return Result(0 if on else 3, "active\n" if on else "inactive\n")
                if cmd[:2] == ["systemctl", "is-enabled"]:
                    key = "enabled" if cmd[2].endswith(".service") else "socket_enabled"
                    return Result(0, st[key] + "\n")
                if cmd[0] == "systemctl" and cmd[1] in ("enable", "start", "disable", "stop"):
                    if self.dry_run and k.get("mutating"):
                        return Result(0)
                    if not outer.start_ok:
                        return Result(1, "", "Failed")
                    if cmd[1] == "start": st["active"] = True
                    if cmd[1] == "stop": st["active"] = False
                    if cmd[1] == "enable": st.update(active=True, enabled="enabled", socket_enabled="enabled")
                    if cmd[1] == "disable": st.update(enabled="disabled", socket_enabled="disabled")
                    return Result(0)
                return Result(1)
        self.sh = FS(dry_run=dry)

    def acts(self, verb):
        return [c for c in self.calls if c[:2] == ["systemctl", verb]]


def make_ctx(fake):
    import tempfile
    from druck.context import Context
    t = Path(tempfile.mkdtemp())
    return Context(sh=fake.sh, home=t, tmp=t, user="x", dry_run=fake.sh.dry_run)


class TestStartup(unittest.TestCase):
    """Beim Start: avahi automatisch NUR für die Sitzung starten (kein enable, keine Rückfrage)."""
    def setUp(self):
        from druck import deps, startup, settings
        self.startup, self.settings, self.deps = startup, settings, deps
        self._orig_deps_check = deps.startup_check
        deps.startup_check = lambda ctx: None          # hier geht es nur um avahi, nicht um die Abhängigkeitsprüfung
        self.asked = []
        ui.hooks.choose = lambda p, o, s: self.asked.append(p) or 0
        ui.hooks.confirm = lambda q, d: self.asked.append(q) or True

    def tearDown(self):
        self.deps.startup_check = self._orig_deps_check
        ui.hooks.choose = ui.hooks.confirm = None

    def test_inactive_is_started_for_session_only(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.startup.run(c)
        self.assertEqual(f.acts("start"), [["systemctl", "start", "avahi-daemon.service"]])
        self.assertEqual(f.acts("enable"), [])
        self.assertEqual(self.asked, [])                       # keine Rückfrage
        self.assertTrue(f.state["active"] and f.state["enabled"] == "disabled")

    def test_nothing_to_do(self):
        for kw in (dict(active=True), dict(socket=True), dict(installed=False), dict(enabled="masked")):
            f = FakeSystemd(**kw)
            self.startup.run(make_ctx(f))
            self.assertEqual(f.acts("start") + f.acts("enable"), [], kw)

    def test_setting_off_and_legacy_never(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.settings.set_value(c, "avahi_session", False)
        self.startup.run(c)
        self.assertEqual(f.acts("start"), [])
        f2 = FakeSystemd(); c2 = make_ctx(f2)
        self.settings.config_path(c2).parent.mkdir(parents=True)
        self.settings.config_path(c2).write_text('{"avahi": "never"}')   # Datei der Vorgängerversion
        self.startup.run(c2)
        self.assertEqual(f2.acts("start"), [])

    def test_failures_do_not_raise(self):
        f = FakeSystemd(start_ok=False); self.startup.run(make_ctx(f))
        f = FakeSystemd(sudo_ok=False); self.startup.run(make_ctx(f))
        self.assertEqual(f.acts("start"), [])

    def test_dry_run_changes_nothing(self):
        f = FakeSystemd(dry=True); self.startup.run(make_ctx(f))
        self.assertFalse(f.state["active"])

    def test_ensure_running_for_detect(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.assertTrue(self.startup.ensure_running(c))        # fragt, Hook antwortet Ja
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(f.acts("start"), [["systemctl", "start", "avahi-daemon.service"]])
        ui.hooks.confirm = lambda q, d: False
        f2 = FakeSystemd()
        self.assertFalse(self.startup.ensure_running(make_ctx(f2)))
        self.assertFalse(self.startup.ensure_running(make_ctx(FakeSystemd()), ask=False))


class TestShutdown(unittest.TestCase):
    """Beim Beenden stoppen – nur wenn das Tool avahi selbst gestartet hat."""
    def setUp(self):
        from druck import startup, settings
        self.startup, self.settings = startup, settings
        ui.hooks.confirm = lambda q, d: True

    def tearDown(self):
        ui.hooks.confirm = None

    def test_started_by_tool_is_stopped(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.startup.run(c)
        self.assertTrue(c.avahi_started and f.state["active"])
        self.startup.shutdown(c)
        self.assertEqual(f.acts("stop"), [["systemctl", "stop", "avahi-daemon.service"]])
        self.assertFalse(f.state["active"])
        self.assertFalse(c.avahi_started)
        self.startup.shutdown(c)                                # zweiter Aufruf: nichts mehr
        self.assertEqual(len(f.acts("stop")), 1)

    def test_not_started_by_tool_is_left_alone(self):
        for kw in (dict(active=True), dict(socket=True)):       # lief schon vorher
            f = FakeSystemd(**kw); c = make_ctx(f)
            self.startup.run(c)
            self.assertFalse(c.avahi_started)
            self.startup.shutdown(c)
            self.assertEqual(f.acts("stop"), [], kw)

    def test_permanent_socket_and_setting_prevent_stop(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.startup.run(c)
        self.settings.set_permanent(c, True)                    # später dauerhaft aktiviert
        self.startup.shutdown(c)
        self.assertEqual(f.acts("stop"), [])

        f = FakeSystemd(); c = make_ctx(f)
        self.startup.run(c)
        f.state["socket"] = True                                # inzwischen über Socket genutzt
        self.startup.shutdown(c)
        self.assertEqual(f.acts("stop"), [])

        f = FakeSystemd(); c = make_ctx(f)
        self.settings.set_value(c, "avahi_stop_on_exit", False)
        self.startup.run(c)
        self.startup.shutdown(c)
        self.assertEqual(f.acts("stop"), [])
        self.assertTrue(f.state["active"])

    def test_already_stopped_and_failure(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.startup.run(c)
        f.state["active"] = False                               # von Hand gestoppt
        self.startup.shutdown(c)
        self.assertEqual(f.acts("stop"), [])
        f = FakeSystemd(); c = make_ctx(f)
        self.startup.run(c)
        f.start_ok = False                                      # stop schlägt fehl: Warnung, keine Ausnahme
        self.startup.shutdown(c)

    def test_dry_run_shows_but_keeps_running(self):
        f = FakeSystemd(dry=True); c = make_ctx(f)
        self.startup.run(c)
        self.assertTrue(c.avahi_started)                        # im Trockenlauf: so tun als ob
        f.state["active"] = True
        self.startup.shutdown(c)
        self.assertTrue(f.state["active"])

    def test_detect_start_is_also_stopped(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.assertTrue(self.startup.ensure_running(c))
        self.startup.shutdown(c)
        self.assertEqual(len(f.acts("stop")), 1)

    def test_cli_main_calls_shutdown_even_on_error(self):
        from druck import cli, startup
        calls = []
        orig, startup.shutdown = startup.shutdown, lambda ctx: calls.append(ctx)
        try:
            cli.main(["--no-startup", "detect", "--list", "--no-network"])
        finally:
            startup.shutdown = orig
        self.assertEqual(len(calls), 1)

    def test_signals_trigger_clean_exit(self):
        import signal
        from druck import cli
        old = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP)}
        try:
            cli._install_signal_handlers()
            for sig in old:
                with self.assertRaises(SystemExit) as cm:
                    signal.getsignal(sig)(sig, None)
                self.assertEqual(cm.exception.code, 128 + sig)
        finally:
            for sig, h in old.items():
                signal.signal(sig, h)

    def test_settings_option(self):
        c = make_ctx(FakeSystemd())
        self.assertTrue(self.settings.get(c, "avahi_stop_on_exit"))     # Standard: an
        self.settings.apply(c, True, False, False)
        self.assertFalse(self.settings.get(c, "avahi_stop_on_exit"))
        self.assertFalse(self.settings.current(c).avahi_stop_on_exit)


class TestSettings(unittest.TestCase):
    def setUp(self):
        from druck import settings
        self.s = settings

    def test_defaults_and_persistence(self):
        c = make_ctx(FakeSystemd())
        self.assertTrue(self.s.get(c, "avahi_session"))        # Standard: AN
        self.s.set_value(c, "avahi_session", False)
        self.assertFalse(self.s.get(c, "avahi_session"))

    def test_enable_permanent(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.assertTrue(self.s.set_permanent(c, True))
        self.assertEqual(f.acts("enable"), [["systemctl", "enable", "--now", "avahi-daemon.service"]])
        self.assertTrue(self.s.avahi_state(c).permanent)
        self.assertTrue(self.s.set_permanent(c, True))         # bereits aktiv: kein zweiter Aufruf
        self.assertEqual(len(f.acts("enable")), 1)

    def test_disable_permanent_keeps_session_running(self):
        f = FakeSystemd(active=True, enabled="enabled", socket_enabled="enabled"); c = make_ctx(f)
        self.assertTrue(self.s.set_permanent(c, False))
        self.assertEqual(f.acts("disable"), [["systemctl", "disable", "avahi-daemon.service", "avahi-daemon.socket"]])
        self.assertTrue(f.state["active"])                     # läuft in dieser Sitzung weiter
        self.assertFalse(self.s.avahi_state(c).permanent)

    def test_permanent_via_socket_only(self):
        f = FakeSystemd(enabled="disabled", socket_enabled="enabled"); c = make_ctx(f)
        self.assertTrue(self.s.avahi_state(c).permanent)

    def test_refusals(self):
        for kw in (dict(installed=False), dict(enabled="masked")):
            f = FakeSystemd(**kw)
            self.assertFalse(self.s.set_permanent(make_ctx(f), True))
            self.assertEqual(f.acts("enable"), [])
        f = FakeSystemd(start_ok=False)
        self.assertFalse(self.s.set_permanent(make_ctx(f), True))

    def test_apply_only_changes_differences(self):
        f = FakeSystemd(); c = make_ctx(f)
        self.s.apply(c, True, False)                           # alles wie gehabt
        self.assertEqual(f.acts("enable") + f.acts("disable"), [])
        self.s.apply(c, False, True)
        self.assertFalse(self.s.get(c, "avahi_session"))
        self.assertEqual(len(f.acts("enable")), 1)
        cur = self.s.current(c)
        self.assertEqual((cur.avahi_session, cur.avahi_permanent, cur.avahi_available), (False, True, True))

    def test_console_toggle(self):
        f = FakeSystemd(); c = make_ctx(f)
        answers = iter([1, None])                              # "dauerhaft" umschalten, dann zurück
        ui.hooks.choose = lambda p, o, s: next(answers)
        try:
            self.s.run_console(c)
        finally:
            ui.hooks.choose = None
        self.assertTrue(self.s.avahi_state(c).permanent)


class TestRobust(unittest.TestCase):
    def test_not_executable_does_not_raise(self):
        import os, tempfile
        from druck.sh import Shell
        d = tempfile.mkdtemp()
        f = Path(d) / "fakecmd"; f.write_text("#!/bin/sh\necho hi\n"); f.chmod(0o644)
        r = Shell().run(["fakecmd"], env={"PATH": d})
        self.assertEqual(r.rc, 126)
        self.assertIn("nicht ausführbar", r.err)
        self.assertEqual(Shell().run(["gibt-es-nicht-xyz"]).rc, 127)

    def test_diagnose_section_failure_is_contained(self):
        import tempfile
        from druck.commands.diagnose import Diagnose
        from druck.context import Context
        from druck.sh import Shell
        t = Path(tempfile.mkdtemp())
        d = Diagnose(Context(sh=Shell(), home=t, tmp=t, user="x"), None, "no", False)
        def kaputt(): raise PermissionError("nope")
        self.assertEqual(d.safe(kaputt, default="d"), "d")
        self.assertTrue(any("kaputt" in w and "PermissionError" in w for w in d.f.warns))


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
