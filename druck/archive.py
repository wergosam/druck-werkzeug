"""Arch Linux Archive: Paketlisten lesen und Pakete laden (nur Standardbibliothek)."""
from __future__ import annotations

import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from .pacman import version_key

BASE = "https://archive.archlinux.org/packages"


@dataclass
class Entry:
    filename: str
    version: str
    date: str


def pkg_url(pkg: str) -> str:
    return f"{BASE}/{pkg[0]}/{pkg}/"


def parse_listing(pkg: str, html: str) -> list[Entry]:
    pat = re.compile(
        rf'href="(?P<f>{re.escape(pkg)}-(?P<v>[0-9][^"/]*?)-(?:x86_64|any)\.pkg\.tar\.(?:zst|xz))"')
    date_pat = re.compile(r"\d{2}-\w{3}-\d{4} \d{2}:\d{2}")
    seen: dict[str, Entry] = {}
    for line in html.splitlines():
        m = pat.search(line)
        if not m:
            continue
        d = date_pat.search(line)
        name = unquote(m["f"])
        seen[name] = Entry(name, unquote(m["v"]), d[0] if d else "")
    return sorted(seen.values(), key=lambda e: version_key(e.version))


def list_versions(pkg: str, timeout: float = 30) -> list[Entry]:
    with urllib.request.urlopen(pkg_url(pkg), timeout=timeout) as r:
        html = r.read().decode("utf-8", "replace")
    return parse_listing(pkg, html)


def download(pkg: str, entry: Entry, dest_dir: Path, timeout: float = 60) -> Path:
    """Lädt Paket und (falls vorhanden) .sig. pacman -U prüft die Signatur selbst."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    url = pkg_url(pkg) + entry.filename
    target = dest_dir / entry.filename
    _fetch(url, target, timeout)
    try:
        _fetch(url + ".sig", Path(str(target) + ".sig"), timeout)
    except OSError:
        pass
    return target


def _fetch(url: str, target: Path, timeout: float) -> None:
    tmp = Path(str(target) + ".part")
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as fh:
        while chunk := r.read(1 << 16):
            fh.write(chunk)
    tmp.replace(target)
