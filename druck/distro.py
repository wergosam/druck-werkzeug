"""Distributionen und Paketverwaltung: ein Programm für Arch-, Debian-, Fedora- und openSUSE-Familien.

- `detect_distro()` liest /etc/os-release (ID und ID_LIKE) und ordnet die Distribution einer Familie zu.
- `get_pm(ctx)` liefert den passenden Paketmanager (pacman, apt, dnf, zypper) mit einheitlicher Schnittstelle.
- `PKGMAP` übersetzt „logische“ Pakete (z. B. cups-ipptool-Funktion) in die Paketnamen der jeweiligen Familie.
  Mehrere Kandidaten pro Familie sind erlaubt: Installiert wird nur, was in den Paketquellen existiert.
- Systeme mit unveränderlichem Root-Dateisystem (Silverblue, MicroOS …) werden erkannt; dort wird nichts
  automatisch installiert.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import ui

ARCH, DEBIAN, FEDORA, SUSE, UNKNOWN = "arch", "debian", "fedora", "suse", "unknown"

# ID bzw. ID_LIKE aus /etc/os-release -> Familie
_FAMILY_IDS = {
    ARCH: {"arch", "manjaro", "endeavouros", "garuda", "cachyos", "artix", "arcolinux", "steamos"},
    DEBIAN: {"debian", "ubuntu", "linuxmint", "pop", "raspbian", "kali", "zorin", "elementary", "neon",
             "mx", "devuan", "lmde", "tuxedo"},
    FEDORA: {"fedora", "rhel", "centos", "rocky", "almalinux", "ol", "nobara", "bazzite", "amzn", "mageia"},
    SUSE: {"opensuse", "opensuse-leap", "opensuse-tumbleweed", "suse", "sles", "sled", "opensuse-microos",
           "opensuse-aeon", "opensuse-kalpa"},
}
_IMMUTABLE_IDS = {"opensuse-microos", "opensuse-aeon", "opensuse-kalpa"}
_IMMUTABLE_VARIANTS = {"silverblue", "kinoite", "sericea", "onyx", "coreos", "iot", "cosmic-atomic"}
_FAMILY_LABEL = {ARCH: "Arch-Familie", DEBIAN: "Debian-Familie", FEDORA: "Fedora-Familie",
                 SUSE: "openSUSE-Familie", UNKNOWN: "unbekannte Distribution"}


@dataclass(frozen=True)
class Distro:
    id: str = ""
    name: str = ""                  # PRETTY_NAME, z. B. „Manjaro Linux“
    family: str = UNKNOWN
    immutable: bool = False         # unveränderliches System: keine Paketinstallation mit dem Paketmanager

    @property
    def label(self) -> str:
        base = self.name or self.id or "Linux"
        return f"{base} ({_FAMILY_LABEL[self.family]})"


def parse_os_release(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def family_of(osr: dict[str, str]) -> str:
    ids = [osr.get("ID", "").lower()] + osr.get("ID_LIKE", "").lower().split()
    for fam, known in _FAMILY_IDS.items():
        if any(i in known for i in ids):
            return fam
    return UNKNOWN


def detect_distro(text: str | None = None, immutable: bool | None = None) -> Distro:
    """Distribution erkennen. `text`/`immutable` nur für Tests; sonst /etc/os-release und /run/ostree-booted."""
    if text is None:
        for p in ("/etc/os-release", "/usr/lib/os-release"):
            try:
                text = Path(p).read_text(encoding="utf-8")
                break
            except OSError:
                continue
        text = text or ""
    osr = parse_os_release(text)
    if immutable is None:
        immutable = Path("/run/ostree-booted").exists()
    immutable = bool(immutable) or osr.get("ID", "").lower() in _IMMUTABLE_IDS \
        or osr.get("VARIANT_ID", "").lower() in _IMMUTABLE_VARIANTS
    return Distro(osr.get("ID", "").lower(), osr.get("PRETTY_NAME") or osr.get("NAME", ""), family_of(osr), immutable)


# ---------------------------------------------------------------- Paketnamen je Familie
# Schlüssel = Arch-Name (so heißt das Paket intern im Programm). Mehrere Kandidaten pro Familie sind erlaubt;
# installiert wird nur, was `available()` bestätigt. Fehlt eine Familie, gilt der Schlüssel selbst.
PKGMAP: dict[str, dict[str, list[str]]] = {
    "tk":           {DEBIAN: ["python3-tk"], FEDORA: ["python3-tkinter"], SUSE: ["python3-tk"]},
    "cups":         {DEBIAN: ["cups", "cups-client", "cups-ipp-utils"],
                     FEDORA: ["cups", "cups-client", "cups-ipptool"],
                     SUSE: ["cups", "cups-client"]},
    "cups-filters": {},
    "poppler":      {DEBIAN: ["poppler-utils"], FEDORA: ["poppler-utils"], SUSE: ["poppler-tools"]},
    "avahi":        {DEBIAN: ["avahi-daemon", "avahi-utils"], FEDORA: ["avahi", "avahi-tools"],
                     SUSE: ["avahi", "avahi-utils"]},
    "nss-mdns":     {DEBIAN: ["libnss-mdns"]},
    "ipp-usb":      {},
    "usbutils":     {},
    "hplip":        {},
    "gutenprint":   {DEBIAN: ["printer-driver-gutenprint"], FEDORA: ["gutenprint-cups"]},
    "brlaser":      {DEBIAN: ["printer-driver-brlaser"]},
    "splix":        {DEBIAN: ["printer-driver-splix"], FEDORA: [], SUSE: []},
    "foomatic-db":  {},
    "foomatic-db-engine":   {DEBIAN: ["foomatic-db-engine"], FEDORA: ["foomatic"], SUSE: ["foomatic-db-engine"]},
    "foomatic-db-gutenprint-ppds": {DEBIAN: [], FEDORA: [], SUSE: []},
    # nur für die Paketliste der Diagnose (Bibliotheken/Anwendungen, die am Drucken beteiligt sind)
    "libcupsfilters": {DEBIAN: ["libcupsfilters2t64", "libcupsfilters2", "libcupsfilters1"], FEDORA: ["libcupsfilters"],
                       SUSE: ["libcupsfilters2"]},
    "libppd":         {DEBIAN: ["libppd2t64", "libppd2"], FEDORA: ["libppd"], SUSE: ["libppd2"]},
    "libreoffice-fresh": {DEBIAN: ["libreoffice-core"], FEDORA: ["libreoffice-core"], SUSE: ["libreoffice"]},
    "libreoffice-still": {DEBIAN: [], FEDORA: [], SUSE: []},
    "manjaro-printer": {DEBIAN: [], FEDORA: [], SUSE: []},
    "qt6-base":       {DEBIAN: ["libqt6core6t64", "libqt6core6"], FEDORA: ["qt6-qtbase"], SUSE: ["libQt6Core6"]},
    "qt5-base":       {DEBIAN: ["libqt5core5t64", "libqt5core5a"], FEDORA: ["qt5-qtbase"], SUSE: ["libQt5Core5"]},
    "gtk3":           {DEBIAN: ["libgtk-3-0t64", "libgtk-3-0"], FEDORA: ["gtk3"], SUSE: ["libgtk-3-0"]},
    "gtk4":           {DEBIAN: ["libgtk-4-1"], FEDORA: ["gtk4"], SUSE: ["libgtk-4-1"]},
    "cups-pk-helper": {},
    "okular":         {},
    "system-config-printer": {},
}


def pkgs_for(family: str, key: str) -> list[str]:
    """Paketnamen (Kandidaten) für ein logisches Paket in dieser Familie."""
    entry = PKGMAP.get(key, {})
    return list(entry[family]) if family in entry else [key]


# ---------------------------------------------------------------- Paketmanager


class PackageManager:
    """Einheitliche Schnittstelle. Unterklassen setzen nur die Befehle."""
    family = UNKNOWN
    tool = ""                       # Haupt-Programm, z. B. „apt-get“
    supports_hold = False           # festhalten/freigeben und Downgrade über den Paketmanager selbst
    supports_versions = False

    def __init__(self, sh, distro: Distro | None = None):
        self.sh = sh
        self.distro = distro or Distro(family=self.family)

    # --- Abfragen
    def installed(self, pkg: str) -> str | None:
        return None

    def installed_any(self, pkgs: list[str]) -> str | None:
        """Version des ersten installierten Pakets der Liste (z. B. Kandidaten einer Familie)."""
        for p in pkgs:
            v = self.installed(p)
            if v:
                return v
        return None

    def available(self, pkg: str) -> bool:
        return False

    def list_installed(self, pattern: str) -> list[str]:
        """Zeilen „name version“ aller installierten Pakete, deren Name auf `pattern` (Regex) passt."""
        return []

    # --- Aktionen
    def install_cmd(self, pkgs: list[str]) -> list[str]:
        raise NotImplementedError

    def install(self, pkgs: list[str]) -> bool:
        return self.sh.run_live(self.install_cmd(pkgs), sudo=True) == 0

    def install_hint(self, pkgs: list[str]) -> str:
        """Befehl zum Anzeigen/Nachinstallieren von Hand, z. B. „sudo apt-get install cups“."""
        return "sudo " + " ".join(self.install_cmd(pkgs))

    # --- Festhalten / Versionen (nicht für alle verfügbar)
    def hold(self, pkg: str) -> bool:
        return False

    def unhold(self, pkg: str) -> bool:
        return False

    def is_held(self, pkg: str) -> bool:
        return False

    def versions(self, pkg: str) -> list[str]:
        return []

    def install_version(self, pkg: str, version: str) -> bool:
        return False

    # --- Protokoll der Paketänderungen
    def log_path(self) -> Path | None:
        return None

    def log_pattern(self, names: list[str]) -> re.Pattern | None:
        return None


class Pacman(PackageManager):
    family, tool = ARCH, "pacman"

    def installed(self, pkg):
        r = self.sh.run(["pacman", "-Q", pkg])
        parts = r.out.split()
        return parts[1] if r.ok and len(parts) >= 2 else None

    def available(self, pkg):
        return self.sh.run(["pacman", "-Si", pkg]).ok

    def list_installed(self, pattern):
        return [l for l in self.sh.run(["pacman", "-Q"], timeout=20).lines if re.match(rf"^({pattern}) ", l)]

    def install_cmd(self, pkgs):
        return ["pacman", "-S", "--needed", *pkgs]

    def log_path(self):
        return Path("/var/log/pacman.log")

    def log_pattern(self, names):
        return re.compile(r"\[ALPM\] (installed|upgraded|downgraded|removed) (" + "|".join(map(re.escape, names)) + r") ")


class Apt(PackageManager):
    family, tool = DEBIAN, "apt-get"
    supports_hold = supports_versions = True

    def installed(self, pkg):
        r = self.sh.run(["dpkg-query", "-W", "-f=${db:Status-Abbrev}|${Version}\n", pkg])
        for line in r.lines:
            status, _, ver = line.partition("|")
            # Status-Abbrev: 1. Zeichen = Wunsch (i/h/r …), 2. = Zustand: „i“ = installiert.
            # Festgehaltene Pakete stehen als „hi“, nicht als „ii“ – auch sie sind installiert.
            if len(status) >= 2 and status[1] == "i" and ver:
                return ver.strip()
        return None

    def available(self, pkg):
        r = self.sh.run(["apt-cache", "policy", pkg])
        m = re.search(r"^\s*Candidate:\s*(\S+)", r.out, re.M)
        return bool(m) and m[1] != "(none)"

    def list_installed(self, pattern):
        r = self.sh.run(["dpkg-query", "-W", "-f=${Package} ${Version}\n"], timeout=30)
        return [l for l in r.lines if re.match(rf"^({pattern})(:\w+)? ", l)]

    def install_cmd(self, pkgs):
        return ["apt-get", "install", *pkgs]

    def install(self, pkgs):
        if self.sh.run_live(self.install_cmd(pkgs), sudo=True) == 0:
            return True
        ui.info("Installation fehlgeschlagen – aktualisiere die Paketlisten (apt-get update) und versuche es erneut.")
        if self.sh.run_live(["apt-get", "update"], sudo=True) != 0:
            return False
        return self.sh.run_live(self.install_cmd(pkgs), sudo=True) == 0

    def hold(self, pkg):
        return self.sh.run(["apt-mark", "hold", pkg], sudo=True, mutating=True).ok

    def unhold(self, pkg):
        return self.sh.run(["apt-mark", "unhold", pkg], sudo=True, mutating=True).ok

    def is_held(self, pkg):
        return pkg in self.sh.run(["apt-mark", "showhold"]).lines

    def versions(self, pkg):
        out = []
        for line in self.sh.run(["apt-cache", "madison", pkg]).lines:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 2 and parts[0] == pkg and parts[1] not in out:
                out.append(parts[1])
        return out

    def install_version(self, pkg, version):
        return self.sh.run_live(["apt-get", "install", "--allow-downgrades", f"{pkg}={version}"], sudo=True) == 0

    def log_path(self):
        return Path("/var/log/dpkg.log")

    def log_pattern(self, names):
        return re.compile(r" (install|upgrade|remove|purge) (" + "|".join(map(re.escape, names)) + r")(:\w+)? ")


class _Rpm(PackageManager):
    """Gemeinsames für Fedora (dnf) und openSUSE (zypper): Abfragen über rpm."""
    supports_hold = supports_versions = True

    def installed(self, pkg):
        r = self.sh.run(["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}\n", pkg])
        return r.out.strip().splitlines()[0] if r.ok and r.out.strip() else None

    def list_installed(self, pattern):
        r = self.sh.run(["rpm", "-qa", "--qf", "%{NAME} %{VERSION}-%{RELEASE}\n"], timeout=30)
        return [l for l in r.lines if re.match(rf"^({pattern}) ", l)]


class Dnf(_Rpm):
    family, tool = FEDORA, "dnf"

    def available(self, pkg):
        return self.sh.run(["dnf", "-q", "list", pkg], timeout=60).ok

    def install_cmd(self, pkgs):
        return ["dnf", "install", *pkgs]

    def hold(self, pkg):
        r = self.sh.run(["dnf", "versionlock", "add", pkg], sudo=True, mutating=True)
        if not r.ok and re.search(r"[Nn]o such command|Unknown (argument|command)|versionlock", r.err + r.out):
            ui.warn("Zum Festhalten wird das dnf-Plugin „versionlock“ gebraucht (Paket python3-dnf-plugin-versionlock "
                    "bzw. dnf5-plugins).")
        return r.ok

    def unhold(self, pkg):
        return self.sh.run(["dnf", "versionlock", "delete", pkg], sudo=True, mutating=True).ok

    def is_held(self, pkg):
        return any(l.startswith(pkg + "-") or l.startswith(pkg + " ") for l in
                   self.sh.run(["dnf", "versionlock", "list"]).lines)

    def versions(self, pkg):
        out = []
        for line in self.sh.run(["dnf", "-q", "list", "--showduplicates", pkg], timeout=90).lines:
            parts = line.split()
            if len(parts) >= 3 and parts[0].split(".")[0] == pkg and parts[1] not in out:
                out.append(parts[1])
        return out

    def install_version(self, pkg, version):
        return self.sh.run_live(["dnf", "downgrade", f"{pkg}-{version}"], sudo=True) == 0

    def log_path(self):
        return Path("/var/log/dnf.rpm.log")

    def log_pattern(self, names):
        return re.compile(r"(Installed|Upgraded|Erased|Downgrade|Upgrade|Install|Erase): (" + "|".join(map(re.escape, names)) + r")-\d")


class Zypper(_Rpm):
    family, tool = SUSE, "zypper"

    def available(self, pkg):
        return self.sh.run(["zypper", "-n", "-q", "info", pkg], timeout=60).ok

    def install_cmd(self, pkgs):
        return ["zypper", "install", *pkgs]

    def hold(self, pkg):
        return self.sh.run(["zypper", "-n", "addlock", pkg], sudo=True, mutating=True).ok

    def unhold(self, pkg):
        return self.sh.run(["zypper", "-n", "removelock", pkg], sudo=True, mutating=True).ok

    def is_held(self, pkg):
        return any(re.search(rf"\b{re.escape(pkg)}\b", l) for l in self.sh.run(["zypper", "-n", "locks"]).lines)

    def versions(self, pkg):
        out = []
        for line in self.sh.run(["zypper", "-n", "-q", "search", "-s", "--match-exact", pkg], timeout=90).lines:
            cols = [c.strip() for c in line.split("|")]
            if len(cols) >= 4 and cols[1] == pkg and cols[3] not in out:
                out.append(cols[3])
        return out

    def install_version(self, pkg, version):
        return self.sh.run_live(["zypper", "install", "--oldpackage", f"{pkg}={version}"], sudo=True) == 0

    def log_path(self):
        return Path("/var/log/zypp/history")

    def log_pattern(self, names):
        return re.compile(r"\|(install|remove)\|(" + "|".join(map(re.escape, names)) + r")\|")


_BACKENDS = {ARCH: (Pacman, "pacman"), DEBIAN: (Apt, "apt-get"), FEDORA: (Dnf, "dnf"), SUSE: (Zypper, "zypper")}


def make_pm(sh, distro: Distro | None = None) -> PackageManager:
    """Paketmanager wählen: nach Familie laut os-release; fehlt dessen Programm, nach vorhandenem Programm."""
    distro = distro or detect_distro()
    cls, tool = _BACKENDS.get(distro.family, (None, ""))
    if cls is None or not sh.have(tool):
        for fam, (c, t) in _BACKENDS.items():
            if sh.have(t):
                cls, distro = c, Distro(distro.id, distro.name, fam, distro.immutable)
                break
        else:
            return PackageManager(sh, distro)          # unbekannt: nur melden, nicht installieren
    return cls(sh, distro)


def get_pm(ctx) -> PackageManager:
    """Paketmanager des Kontexts (einmal erzeugt und am Kontext gemerkt; `ctx.distro` überschreibt die Erkennung)."""
    pm = getattr(ctx, "_pm", None)
    if pm is None:
        pm = make_pm(ctx.sh, getattr(ctx, "distro", None))
        try:
            ctx._pm = pm
        except AttributeError:
            pass
    return pm


def can_install(ctx) -> bool:
    """Darf/kann das Programm Pakete mit dem Paketmanager installieren?"""
    pm = get_pm(ctx)
    return pm.family != UNKNOWN and not pm.distro.immutable


def have_pkg(ctx, key: str) -> bool:
    """Ist das logische Paket (eines seiner Kandidaten) installiert?"""
    pm = get_pm(ctx)
    return bool(pm.installed_any(pkgs_for(pm.family, key)))


def installable(ctx, keys: list[str]) -> list[str]:
    """Konkrete Paketnamen für die Distribution: noch nicht installiert und in den Paketquellen vorhanden."""
    pm = get_pm(ctx)
    out: list[str] = []
    for key in keys:
        for name in pkgs_for(pm.family, key):
            if name not in out and not pm.installed(name) and pm.available(name):
                out.append(name)
    return out


def install_keys(ctx, keys: list[str]) -> bool:
    """Logische Pakete installieren (nur Vorhandenes). True, wenn die Installation lief."""
    pm = get_pm(ctx)
    pkgs = installable(ctx, keys)
    if not pkgs:
        return False
    return pm.install(pkgs)
