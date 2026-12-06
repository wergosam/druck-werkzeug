"""Druckererkennung und halbautomatische Treiber-/Queue-Einrichtung.

Ablauf:
  1. Geräte finden: CUPS-Backends (lpinfo -l -v), USB-Bus (sysfs, Geräteklasse 7) und
     Netzwerkdrucker über DNS-SD/mDNS (avahi-browse), mit Namen, Adresse und Fähigkeiten
  2. Strategie bestimmen: treiberlos (IPP Everywhere) oder PPD-Treiber (lpinfo -m)
  3. Fehlen Treiber: Pakete aus den Paketquellen vorschlagen (AUR/Hersteller-Treiber nur als Hinweis)
  4. Queue mit lpadmin anlegen

Nichts wird ohne Rückfrage installiert; AUR-Pakete und Hersteller-Treiber werden nie automatisch installiert.
"""
from __future__ import annotations

import re
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from .. import cupsutil, distro, startup, ui
from ..context import Context
from ..i18n import tr

USB_VENDORS = {
    "03f0": "HP", "04f9": "Brother", "04b8": "Epson", "04a9": "Canon", "04e8": "Samsung",
    "0924": "Xerox", "043d": "Lexmark", "06bc": "OKI", "0482": "Kyocera", "04dd": "Sharp",
    "05ca": "Ricoh", "0471": "Philips", "03f9": "Kodak",
}

# Treiber-Hinweise je Hersteller. 'repo' sind logische Paketnamen (distro.PKGMAP übersetzt sie je Distribution);
# installiert wird nur, was die Paketquellen kennen. 'aur' wird nur angezeigt (unter Arch: AUR, sonst: Treiber
# des Herstellers). Paketnamen können sich ändern -> immer prüfen.
DRIVER_HINTS: dict[str, dict] = {
    "hp":      {"repo": ["hplip"], "aur": ["hplip-plugin"],
                "note": "HPLIP (hpcups). Einige Modelle brauchen das proprietäre Plugin (hp-plugin)."},
    "brother": {"repo": ["brlaser"], "aur": ["brother-<modell>"],
                "note": "brlaser deckt viele Brother-Laserdrucker ab; Tintenstrahler brauchen meist Treiber des Herstellers."},
    "epson":   {"repo": ["gutenprint"], "aur": ["epson-inkjet-printer-escpr", "epson-inkjet-printer-escpr2"],
                "note": "ESC/P-R-Treiber gibt es beim Hersteller (Arch: im AUR)."},
    "canon":   {"repo": ["gutenprint"], "aur": ["cnijfilter2"],
                "note": "Neuere PIXMA-Modelle laufen oft treiberlos; sonst Treiber des Herstellers (cnijfilter2)."},
    "samsung": {"repo": ["splix"], "aur": ["splix"], "note": "Ältere Samsung/Xerox-Laser: splix."},
    "xerox":   {"repo": ["splix"], "aur": ["splix"], "note": "Ältere Xerox-Laser: splix."},
}
GENERIC_REPO = ["gutenprint", "foomatic-db", "foomatic-db-engine", "foomatic-db-gutenprint-ppds"]


# ---- Datenmodell ------------------------------------------------------------
def parse_device_id(s: str) -> dict[str, str]:
    d: dict[str, str] = {}
    for part in s.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            d[k.strip().upper()] = v.strip()
    for long, short in (("MANUFACTURER", "MFG"), ("MODEL", "MDL"), ("COMMAND SET", "CMD")):
        if long in d and short not in d:
            d[short] = d[long]
    return d


@dataclass
class Device:
    uri: str
    info: str = ""
    make_model: str = ""
    device_id_raw: str = ""
    klass: str = ""
    device_id: dict[str, str] = field(default_factory=dict)
    name: str = ""                       # Dienstname im Netzwerk, z. B. "HP ENVY 7640 series [3A4B5C]"
    address: str = ""
    services: tuple[str, ...] = ()
    source: str = "cups"                 # "cups" | "avahi" | "cups+avahi"

    @property
    def is_network(self) -> bool:
        return self.uri.startswith(("ipp:", "ipps:", "dnssd:", "socket:", "lpd:", "http:", "https:")) \
            and not self.is_ippusb

    @property
    def mfg(self) -> str:
        return self.device_id.get("MFG") or (self.make_model.split() or [""])[0]

    @property
    def mdl(self) -> str:
        return self.device_id.get("MDL") or self.make_model or self.info

    @property
    def is_usb(self) -> bool:
        return self.uri.startswith(("usb:", "hp:/usb", "hpfax:/usb")) or "/usb/" in self.uri

    @property
    def is_ippusb(self) -> bool:
        return bool(re.match(r"ipps?://(localhost|127\.0\.0\.1):600\d\d", self.uri))

    @property
    def driverless(self) -> bool:
        cmd = self.device_id.get("CMD", "").upper()
        return self.is_ippusb or any(k in cmd for k in ("URF", "PWGRASTER", "APPLERASTER")) \
            or self.uri.startswith(("dnssd:", "ipp:", "ipps:"))


def parse_lpinfo(text: str) -> list[Device]:
    """Ausgabe von `lpinfo -l -v` -> Geräte (reine Backends ohne Ziel werden verworfen)."""
    devs: list[Device] = []
    cur: Device | None = None
    for line in text.splitlines():
        m = re.match(r"^Device:\s*uri\s*=\s*(.*)$", line)
        if m:
            cur = Device(uri=m[1].strip())
            devs.append(cur)
            continue
        m = re.match(r"^\s+([a-z-]+)\s*=\s*(.*)$", line)
        if m and cur:
            k, v = m[1], m[2].strip()
            if k == "info": cur.info = v
            elif k == "make-and-model": cur.make_model = v
            elif k == "class": cur.klass = v
            elif k == "device-id":
                cur.device_id_raw = v
                cur.device_id = parse_device_id(v)
    return [d for d in devs if ":" in d.uri and d.uri.split(":", 1)[1].strip("/") != ""]


@dataclass
class UsbPrinter:
    vid: str
    pid: str
    vendor: str
    product: str


def usb_printers(sysfs: Path = Path("/sys/bus/usb/devices")) -> list[UsbPrinter]:
    """Geräte mit USB-Schnittstellenklasse 7 (Drucker), ohne lsusb."""
    out: dict[str, UsbPrinter] = {}
    if not sysfs.is_dir():
        return []
    for iface in sysfs.glob("*:*"):
        try:
            if (iface / "bInterfaceClass").read_text().strip() != "07":
                continue
            dev = sysfs / iface.name.split(":")[0]
            rd = lambda n: (dev / n).read_text().strip() if (dev / n).exists() else ""
            vid, pid = rd("idVendor"), rd("idProduct")
            out[dev.name] = UsbPrinter(vid, pid, USB_VENDORS.get(vid, rd("manufacturer") or vid),
                                       rd("product"))
        except OSError:
            continue
    return list(out.values())


# ---- Netzwerksuche (DNS-SD / avahi-browse) -------------------------------------------
# Bevorzugte Dienste je Drucker: IPP zuerst (treiberlos), dann Raw-Socket, dann LPD.
SERVICE_TYPES = ("_ipp._tcp", "_ipps._tcp", "_pdl-datastream._tcp", "_printer._tcp")


@dataclass
class NetService:
    name: str
    stype: str
    iface: str
    proto: str
    host: str
    address: str
    port: int
    txt: dict[str, str]


@dataclass
class NetPrinter:
    name: str
    services: dict[str, NetService]      # Diensttyp -> bester Eintrag

    @property
    def best(self) -> NetService:
        return next(self.services[t] for t in SERVICE_TYPES if t in self.services)

    @property
    def txt(self) -> dict[str, str]:
        merged: dict[str, str] = {}
        for t in reversed(SERVICE_TYPES):            # IPP-Angaben haben Vorrang
            if t in self.services:
                merged.update(self.services[t].txt)
        return merged


def _unescape(s: str) -> str:
    """avahi-browse -p schreibt Sonderzeichen als Backslash plus 3 Dezimalziffern (Bytes!), z. B. 032 = Leerzeichen."""
    raw = s.encode("utf-8", "replace")
    raw = re.sub(rb"\\(\d{3})", lambda m: bytes([int(m[1]) & 255]), raw)
    return raw.decode("utf-8", "replace")


_TXT_ITEM = re.compile(r'"((?:[^"\\]|\\.)*)"')


def parse_avahi(text: str) -> list[NetService]:
    """Ausgabe von `avahi-browse -t -r -p TYP` -> aufgelöste Dienste ('='-Zeilen)."""
    out: list[NetService] = []
    for line in text.splitlines():
        if not line.startswith("="):
            continue
        f = line.split(";", 9)
        if len(f) < 9:
            continue
        txt: dict[str, str] = {}
        for item in _TXT_ITEM.findall(f[9] if len(f) > 9 else ""):
            k, _, v = _unescape(item).partition("=")
            if k:
                txt[k] = v
        try:
            port = int(f[8])
        except ValueError:
            continue
        out.append(NetService(_unescape(f[3]), f[4], f[1], f[2], f[6], f[7], port, txt))
    return out


def _is_local(sv: NetService) -> bool:
    # ipp-usb meldet lokal angeschlossene USB-Drucker zusätzlich auf Loopback an: nicht doppelt zählen
    return sv.iface == "lo" or sv.address in ("127.0.0.1", "::1") or sv.address.startswith("127.")


def _addr_rank(sv: NetService) -> int:
    if sv.proto == "IPv4":
        return 0
    return 2 if sv.address.lower().startswith("fe80") else 1


def group_services(services: list[NetService]) -> list[NetPrinter]:
    """Ein Eintrag pro physischem Drucker (Name), über Schnittstellen/IPv4/IPv6 hinweg zusammengefasst."""
    by_name: dict[str, NetPrinter] = {}
    for sv in services:
        # Nur die Diensttypen berücksichtigen, für die build_uri() eine
        # passende Drucker-URI erzeugen kann. Avahi kann auch andere
        # DNS-SD-Dienste liefern; diese dürfen die Erkennung nicht abbrechen.
        if sv.stype not in SERVICE_TYPES or _is_local(sv):
            continue
        np = by_name.setdefault(" ".join(sv.name.casefold().split()), NetPrinter(sv.name, {}))
        cur = np.services.get(sv.stype)
        if cur is None or _addr_rank(sv) < _addr_rank(cur):
            np.services[sv.stype] = sv
    return sorted(by_name.values(), key=lambda n: n.name.casefold())


def resolves(host: str, timeout: float = 2.0) -> bool:
    """Löst der Rechner den Namen (z. B. drucker.local) auf? Mit Zeitlimit, da mDNS hängen kann."""
    ok: list[bool] = []

    def work() -> None:
        try:
            socket.getaddrinfo(host.rstrip("."), None)
            ok.append(True)
        except OSError:
            pass

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    return bool(ok)


def _host_for_uri(sv: NetService, resolver) -> str:
    if sv.host and resolver(sv.host):
        return sv.host.rstrip(".")
    return f"[{sv.address}]" if ":" in sv.address else sv.address


def build_uri(sv: NetService, resolver=resolves) -> str:
    host = _host_for_uri(sv, resolver)
    rp = sv.txt.get("rp", "").lstrip("/")
    if sv.stype in ("_ipp._tcp", "_ipps._tcp"):
        scheme = "ipps" if sv.stype == "_ipps._tcp" else "ipp"
        return f"{scheme}://{host}:{sv.port}/{rp}"
    if sv.stype == "_pdl-datastream._tcp":
        return f"socket://{host}:{sv.port}"
    return f"lpd://{host}/{rp}"


def _txt_device_id(txt: dict[str, str]) -> str:
    ty = txt.get("ty") or re.sub(r"^\((.*)\)$", r"\1", txt.get("product", ""))
    mfg = txt.get("usb_MFG") or (ty.split()[0] if ty else "")
    mdl = txt.get("usb_MDL") or ty
    if not (mfg and mdl):
        return ""
    cmd = txt.get("usb_CMD", "")
    if not cmd:
        pdl = txt.get("pdl", "").lower()
        cmd = ",".join(n for key, n in (("image/urf", "URF"), ("image/pwg-raster", "PWGRaster"),
                                        ("application/pdf", "PDF")) if key in pdl)
        if "URF" not in cmd and txt.get("URF"):
            cmd = (cmd + ",URF").strip(",")
    return f"MFG:{mfg};MDL:{mdl};" + (f"CMD:{cmd};" if cmd else "")


def net_to_device(np: NetPrinter, resolver=resolves) -> Device:
    best, txt = np.best, np.txt
    raw = _txt_device_id(txt)
    model = txt.get("ty") or re.sub(r"^\((.*)\)$", r"\1", txt.get("product", "")) or np.name
    return Device(uri=build_uri(best, resolver), info=np.name, make_model=model,
                  device_id_raw=raw, klass="network", device_id=parse_device_id(raw),
                  name=np.name, address=best.address, services=tuple(np.services),
                  source="avahi")


def _norm(s: str) -> str:
    return " ".join(s.casefold().split())


def merge_network(devs: list[Device], nets: list[NetPrinter], resolver=resolves) -> list[Device]:
    """CUPS-Funde (dnssd://…) und avahi-Funde zusammenführen: gleicher Drucker nur einmal,
    CUPS-eigene URI bleibt erhalten, avahi liefert Namen, Adresse und Fähigkeiten."""
    for np in nets:
        new = net_to_device(np, resolver)
        match = next((d for d in devs if d.uri.startswith("dnssd:")
                      and _norm(np.name) in _norm(unquote(d.uri))), None)
        if match is None:
            devs.append(new)
            continue
        match.name = match.name or new.name
        match.address, match.services, match.source = new.address, new.services, "cups+avahi"
        if not match.device_id:
            match.device_id, match.device_id_raw = new.device_id, new.device_id_raw
        match.make_model = match.make_model or new.make_model
    return devs


def avahi_ready(ctx: Context, allow_setup: bool = True) -> bool:
    """Ist die Netzwerksuche möglich? Bietet bei Bedarf Installation/Aktivierung an."""
    sh = ctx.sh
    if not sh.have("avahi-browse"):
        ui.info("avahi-browse nicht installiert (Paket 'avahi') – Netzwerkdrucker nur über CUPS.")
        if allow_setup and distro.can_install(ctx) and sh.ensure_sudo(True):
            pkgs = distro.installable(ctx, ["avahi", "nss-mdns"])
            if pkgs and ctx.confirm(f"Pakete installieren: {' '.join(pkgs)}?"):
                distro.get_pm(ctx).install(pkgs)
                ui.info("Für Namen wie drucker.local muss in /etc/nsswitch.conf bei 'hosts:' "
                        "'mdns_minimal [NOTFOUND=return]' vor 'resolve' stehen (nicht automatisch geändert).")
        if not sh.have("avahi-browse") and not ctx.dry_run:
            return False
    ok = startup.ensure_running(ctx, ask=allow_setup)
    return ok or ctx.dry_run


def avahi_scan(ctx: Context) -> list[NetPrinter]:
    """Fragt alle Drucker-Diensttypen parallel ab (ca. 2–6 s)."""
    if not ctx.sh.have("avahi-browse"):
        return []

    def one(t: str):
        return ctx.sh.run(["avahi-browse", "-t", "-r", "-p", t], timeout=25)

    with ThreadPoolExecutor(len(SERVICE_TYPES)) as ex:
        results = list(ex.map(one, SERVICE_TYPES))
    if not any(r.ok for r in results):
        ui.warn(tr("avahi-browse schlug fehl: {msg}", msg=((results[0].err or "").strip().splitlines() or ["?"])[0]))
        return []
    svcs = [sv for r in results for sv in parse_avahi(r.out)]
    return group_services(svcs)


def scan(ctx: Context, network: bool = True) -> list[Device]:
    r = ctx.sh.run(["lpinfo", "-l", "-v"], timeout=60)
    seen, devs = set(), []
    for d in parse_lpinfo(r.out):
        key = (d.uri, d.device_id_raw)
        if key not in seen and d.klass != "file":
            seen.add(key)
            devs.append(d)
    if network:
        devs = merge_network(devs, avahi_scan(ctx))
    return devs


# ---- Treiberwahl ----------------------------------------------------------------
@dataclass
class Option:
    label: str
    ppd: str           # "everywhere" oder PPD-Name
    recommended: bool = False


def ppd_candidates(ctx: Context, dev: Device) -> list[Option]:
    cmd = ["lpinfo", "-m"]
    if dev.device_id_raw:
        cmd = ["lpinfo", "--device-id", dev.device_id_raw, "-m"]
    elif dev.make_model:
        cmd = ["lpinfo", "--make-and-model", dev.make_model, "-m"]
    r = ctx.sh.run(cmd, timeout=90)
    opts = []
    for line in r.lines:
        name, _, desc = line.partition(" ")
        if name and name != "everywhere" and not name.startswith("driverless"):
            opts.append(Option(desc.strip() or name, name))
    return opts[:10]


def build_options(ctx: Context, dev: Device) -> list[Option]:
    opts: list[Option] = []
    if dev.driverless:
        opts.append(Option("Treiberlos (IPP Everywhere)", "everywhere", recommended=True))
    for o in ppd_candidates(ctx, dev):
        opts.append(o)
    return opts


def suggest_packages(ctx: Context, dev: Device) -> tuple[list[str], list[str], str]:
    """(installierbare Pakete der Distribution, AUR-/Hersteller-Hinweise, Notiz)."""
    hint = DRIVER_HINTS.get(dev.mfg.lower().split()[0] if dev.mfg else "", None)
    repo = (hint or {}).get("repo") or GENERIC_REPO
    aur = (hint or {}).get("aur", [])
    note = (hint or {}).get("note", "Allgemeine Treiber (Gutenprint/Foomatic).")
    todo = distro.installable(ctx, list(repo))
    return todo, aur, note


def sanitize(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")[:40] or "Drucker"


# ---- Einrichtung ----------------------------------------------------------------
def ensure_ippusb(ctx: Context) -> str | None:
    if not distro.have_pkg(ctx, "ipp-usb"):
        if not ctx.confirm("Paket ipp-usb installieren (nötig für treiberlosen USB-Druck)?"):
            return None
        if not distro.install_keys(ctx, ["ipp-usb"]):
            ui.err("ipp-usb konnte nicht installiert werden (in den Paketquellen vorhanden? Paketlisten aktuell?).")
            return None
    sh = ctx.sh
    sh.run(["systemctl", "unmask", "ipp-usb.service"], sudo=True, mutating=True)
    sh.run(["systemctl", "enable", "--now", "ipp-usb.service"], sudo=True, mutating=True)
    if ctx.dry_run:
        return "ipp://localhost:60000/ipp/print"
    ui.info("Warte auf ipp-usb-Port (Drucker eingeschaltet und per USB verbunden?) ...")
    port = cupsutil.wait_ippusb_port(ctx)
    if not port:
        ui.warn("ipp-usb hat den Drucker noch nicht übernommen. Drucker aus-/einschalten und erneut versuchen.")
        return None
    return f"ipp://localhost:{port}/ipp/print"


def create_queue(ctx: Context, dev: Device, opt: Option) -> str | None:
    uri = dev.uri
    if opt.ppd == "everywhere" and dev.is_usb:
        uri = ensure_ippusb(ctx)
        if not uri:
            return None
    elif opt.ppd != "everywhere" and ctx.sh.run(["systemctl", "is-active", "ipp-usb.service"]).out.strip() == "active":
        ui.warn("ipp-usb läuft und kann mit dem PPD-Treiber (z. B. HPLIP) um den USB-Zugriff konkurrieren.")
        if ctx.confirm("ipp-usb deaktivieren?"):
            ctx.sh.run(["systemctl", "disable", "--now", "ipp-usb.service"], sudo=True, mutating=True)
    name = sanitize(dev.name or dev.mdl)
    if name in cupsutil.list_queues(ctx):
        if not ctx.confirm(tr("Queue '{name}' existiert schon – überschreiben?", name=name), default=False):
            return None
    r = ctx.sh.run(["lpadmin", "-p", name, "-E", "-v", uri, "-m", opt.ppd], sudo=True, mutating=True)
    if not r.ok:
        ui.err(tr('lpadmin fehlgeschlagen: {v1}', v1=r.err.strip()))
        return None
    ctx.sh.run(["lpadmin", "-p", name, "-o", "media=A4"], sudo=True, mutating=True)
    ui.ok(tr("Queue '{name}' angelegt ({v1})", name=name, v1=opt.label))
    if ctx.confirm(tr("'{name}' als Standarddrucker setzen?", name=name)):
        ctx.sh.run(["lpadmin", "-d", name], sudo=True, mutating=True)
    return name


def describe(d: Device) -> str:
    extra = []
    if d.address:
        extra.append(d.address)
    if d.driverless:
        extra.append("treiberlos möglich")
    return f"{d.name or d.make_model or d.info or d.uri}  [{d.uri}]" + (f"  ({', '.join(extra)})" if extra else "")


def run(ctx: Context, list_only: bool = False, network: bool = True) -> None:
    sh = ctx.sh
    if not sh.need("lpinfo", "lpadmin"):
        return
    print(f"{ui.BD}Druckererkennung{ui.N}")
    ui.sec("1. USB-Bus")
    usb = usb_printers()
    if usb:
        for u in usb:
            ui.ok(tr('{v1} {v2}  (USB-ID {v3}:{v4})', v1=u.vendor, v2=u.product, v3=u.vid, v4=u.pid))
    else:
        ui.info("Kein USB-Drucker am Bus gefunden (Netzwerkdrucker werden unten über CUPS gesucht).")

    ui.sec(tr("2. Geräte (CUPS + Netzwerksuche über avahi; kann einige Sekunden dauern)") if network
               else tr("2. Geräte (CUPS; kann einige Sekunden dauern)"))
    if network and not avahi_ready(ctx, allow_setup=not list_only):
        network = False
        ui.info("Netzwerksuche übersprungen.")
    devs = scan(ctx, network)
    if not devs:
        ui.warn("CUPS findet keine Geräte.")
        if usb:
            ui.info("Drucker per USB vorhanden, aber unbekannt für CUPS: ipp-usb bzw. hplip installieren und neu scannen.")
            if not list_only and ctx.confirm("Zusätzliche Pakete installieren (ipp-usb)?"):
                ensure_ippusb(ctx)
                devs = scan(ctx, network)
        if not devs:
            return
    labels = [describe(d) for d in devs]
    if list_only:
        for l in labels:
            print("   " + l)
        return
    i = ui.choose("Welchen Drucker einrichten?", labels)
    if i is None:
        return
    dev = devs[i]

    ui.sec("3. Treiber")
    opts = build_options(ctx, dev)
    if not opts:
        ui.warn("Kein passender Treiber gefunden.")
        todo, aur, note = suggest_packages(ctx, dev)
        ui.info(note)
        if todo and ctx.confirm(f"Pakete installieren: {' '.join(todo)}?"):
            if distro.get_pm(ctx).install(todo):
                devs = scan(ctx, network)
                dev = next((d for d in devs if d.device_id.get("MDL") == dev.device_id.get("MDL")), dev)
                opts = build_options(ctx, dev)
        if not opts and aur:
            if distro.get_pm(ctx).family == distro.ARCH:
                ui.info(tr("Aus dem AUR (selbst prüfen und bauen, wird nicht automatisch installiert): {names}", names=", ".join(aur)))
            else:
                ui.info(tr("Treiber des Herstellers (von dessen Webseite, als .deb/.rpm; wird nicht automatisch "
                       "installiert): {names}", names=", ".join(aur)))
            return
        if not opts:
            ui.err("Weiterhin kein Treiber. 'lpinfo -m | grep -i <modell>' zeigt verfügbare PPDs.")
            return
    labels = [o.label + ("  <- empfohlen" if o.recommended else "") for o in opts]
    j = ui.choose("Treiber wählen", labels, allow_skip=False)
    opt = opts[j] if j is not None else opts[0]

    ui.sec("4. Queue anlegen")
    if not sh.ensure_sudo(True):
        return
    q = create_queue(ctx, dev, opt)
    if q and ctx.confirm("Filtertest (ohne Papier) für die neue Queue ausführen?"):
        from . import filtertest
        ctx.queue = q
        filtertest.run(ctx, swap=False)
