"""CUPS-Helfer: Queue, PPD, IPP-Attribute, Aufträge, ipp-usb."""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import ui
from .context import Context
from .i18n import tr


def default_queue(ctx: Context) -> str | None:
    r = ctx.sh.run(["lpstat", "-d"])
    m = re.search(r"system default destination:\s*(\S+)", r.out)
    return m[1] if m else None


def list_queues(ctx: Context) -> list[str]:
    r = ctx.sh.run(["lpstat", "-p"])
    return re.findall(r"^printer (\S+)", r.out, re.M)


def pick_queue(ctx: Context) -> str | None:
    if ctx.queue:
        return ctx.queue
    q = default_queue(ctx)
    if q:
        return q
    qs = list_queues(ctx)
    return qs[0] if qs else None


def queue_uri(ctx: Context, q: str) -> str:
    r = ctx.sh.run(["lpstat", "-v", q])
    m = re.search(r"device for [^:]+:\s*(\S+)", r.out)
    return m[1] if m else ""


def read_ppd(ctx: Context, q: str, dest: Path) -> bool:
    r = ctx.sh.run(["cat", f"/etc/cups/ppd/{q}.ppd"], sudo=True)
    if not r.ok or not r.out.strip():
        return False
    dest.write_text(r.out)
    return True


def filter_dir() -> Path | None:
    for d in ("/usr/lib/cups/filter", "/usr/libexec/cups/filter"):
        if Path(d).is_dir():
            return Path(d)
    return None


_ATTR = re.compile(r"^\s*([a-z0-9-]+) \(([^)]*)\) = (.*)$")


def parse_ipp_attrs(text: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for line in text.splitlines():
        m = _ATTR.match(line)
        if m:
            attrs[m[1]] = m[3].strip()
    return attrs


def ipp_attrs(ctx: Context, uri: str) -> dict[str, str]:
    tf = "get-printer-attributes.test"
    full = Path("/usr/share/cups/ipptool") / tf
    r = ctx.sh.run(["ipptool", "-tv", uri, full if full.exists() else tf], timeout=25)
    return parse_ipp_attrs(r.out + r.err)


def copies_upper(attrs: dict[str, str]) -> int | None:
    v = attrs.get("copies-supported", "")
    m = re.search(r"(\d+)\s*$", v)
    return int(m[1]) if m else None


def ippusb_port(ctx: Context) -> int | None:
    r = ctx.sh.run(["ss", "-ltnH"])
    for line in r.lines:
        cols = line.split()
        if len(cols) >= 4:
            m = re.search(r":(600\d\d)$", cols[3])
            if m:
                return int(m[1])
    return None


def wait_ippusb_port(ctx: Context, tries: int = 20, delay: float = 1.5) -> int | None:
    for _ in range(tries):
        p = ippusb_port(ctx)
        if p:
            return p
        time.sleep(delay)
    return None


def wait_job(ctx: Context, q: str, job: str, timeout: int = 90) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        r = ctx.sh.run(["lpstat", "-W", "not-completed", "-o", q])
        if not re.search(rf"^{re.escape(job)}\s", r.out, re.M):
            return True
        time.sleep(2)
    ui.warn(tr('Auftrag {job} nach {timeout} s noch nicht fertig', job=job, timeout=timeout))
    return False
