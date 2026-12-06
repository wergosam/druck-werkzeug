"""pacman-Abfragen, Versionsvergleich (Port von alpm_pkg_vercmp), Paket-Cache."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cmp_to_key
from pathlib import Path
from urllib.parse import unquote

from .context import Context

CACHE = Path("/var/cache/pacman/pkg")


# ---- Versionsvergleich ------------------------------------------------------
def _rpmvercmp(a: str, b: str) -> int:
    if a == b:
        return 0
    i = j = 0
    la, lb = len(a), len(b)
    while i < la and j < lb:
        oi, oj = i, j
        while i < la and not a[i].isalnum():
            i += 1
        while j < lb and not b[j].isalnum():
            j += 1
        if i >= la or j >= lb:
            break
        if (i - oi) != (j - oj):
            return -1 if (i - oi) < (j - oj) else 1
        si, sj = i, j
        isnum = a[i].isdigit()
        test = str.isdigit if isnum else str.isalpha
        while i < la and test(a[i]):
            i += 1
        while j < lb and test(b[j]):
            j += 1
        s1, s2 = a[si:i], b[sj:j]
        if not s2:
            return 1 if isnum else -1
        if isnum:
            s1, s2 = s1.lstrip("0"), s2.lstrip("0")
            if len(s1) != len(s2):
                return 1 if len(s1) > len(s2) else -1
        if s1 != s2:
            return 1 if s1 > s2 else -1
    if i >= la and j >= lb:
        return 0
    rest_a = a[i:i + 1]
    rest_b = b[j:j + 1]
    if (not rest_a and not rest_b.isalpha()) or rest_a.isalpha():
        return -1
    return 1


def _parse_evr(v: str) -> tuple[str, str, str]:
    epoch = "0"
    m = re.match(r"^(\d+):(.*)$", v)
    if m:
        epoch, v = m[1], m[2]
    rel = ""
    if "-" in v:
        v, rel = v.rsplit("-", 1)
    return epoch, v, rel


def vercmp(a: str, b: str) -> int:
    ea, va, ra = _parse_evr(a)
    eb, vb, rb = _parse_evr(b)
    c = _rpmvercmp(ea, eb) or _rpmvercmp(va, vb)
    if c == 0 and ra and rb:
        c = _rpmvercmp(ra, rb)
    return c


version_key = cmp_to_key(vercmp)


# ---- Abfragen ----------------------------------------------------------------
def installed(ctx: Context, pkg: str) -> str | None:
    r = ctx.sh.run(["pacman", "-Q", pkg])
    parts = r.out.split()
    return parts[1] if r.ok and len(parts) >= 2 else None


def in_repo(ctx: Context, pkg: str) -> bool:
    return ctx.sh.run(["pacman", "-Si", pkg]).ok


def install_repo(ctx: Context, pkgs: list[str]) -> bool:
    return ctx.sh.run_live(["pacman", "-S", "--needed", *pkgs], sudo=True) == 0


def install_file(ctx: Context, path: Path) -> bool:
    """pacman -U (prüft die Signatur, wenn <datei>.sig daneben liegt)."""
    return ctx.sh.run_live(["pacman", "-U", path], sudo=True) == 0


@dataclass
class CachedPkg:
    path: Path
    version: str


def cache_versions(pkg: str, cache: Path = CACHE) -> list[CachedPkg]:
    pat = re.compile(rf"^{re.escape(pkg)}-(?P<ver>[0-9][^-]*-[^-]+)-(?:x86_64|any)\.pkg\.tar\.(?:zst|xz)$")
    found = []
    if cache.is_dir():
        for p in cache.iterdir():
            m = pat.match(unquote(p.name))
            if m:
                found.append(CachedPkg(p, m["ver"]))
    return sorted(found, key=lambda c: version_key(c.version))


def extract(ctx: Context, pkgfile: Path, dest: Path) -> bool:
    dest.mkdir(parents=True, exist_ok=True)
    if ctx.sh.have("bsdtar"):
        cmd = ["bsdtar", "-xf", pkgfile, "-C", dest]
    elif pkgfile.name.endswith(".zst"):
        cmd = ["tar", "--zstd", "-xf", pkgfile, "-C", dest]
    else:
        cmd = ["tar", "-xf", pkgfile, "-C", dest]
    return ctx.sh.run(cmd).ok


def missing_libs(ctx: Context, so: Path) -> list[str]:
    r = ctx.sh.run(["ldd", so])
    return [l.strip() for l in r.lines if "not found" in l]
