"""Filterkette ohne Papier testen: Kopien + Querformat-Drehung (cupsfilter)."""
from __future__ import annotations

import re

import shutil
from dataclasses import dataclass
from pathlib import Path

from .. import cupsutil, distro, pacman, testpdf, ui
from ..context import Context
from ..i18n import tr


@dataclass
class FilterResult:
    copies_ok: bool | None = None
    landscape_ok: bool | None = None
    orient_ok: bool | None = None

    @property
    def verdict(self) -> str:
        if self.copies_ok and self.landscape_ok:
            return "gut"
        if self.copies_ok is None and self.landscape_ok is None:
            return "unbekannt"
        return "schlecht"


def _cf(ctx: Context, ppdargs: list[str], mime: str, src: Path, out: Path, *extra: str):
    return ctx.sh.run(["cupsfilter", *ppdargs, "-m", mime, "-o", "media=A4", *extra, src],
                      timeout=180, stdout_file=out)


def _head(text: str, n: int = 5) -> None:
    ui.indent("\n".join(text.splitlines()[:n]))


def measure(ctx: Context, ppdargs: list[str], quer: Path, hoch: Path) -> FilterResult:
    res = FilterResult()
    d = ctx.workdir("ft")

    ui.sec("2. Kopien (PDF-Stufe, copies=2)")
    r = _cf(ctx, ppdargs, "application/vnd.cups-pdf", hoch, d / "c.pdf", "-n", "2")
    if (d / "c.pdf").stat().st_size:
        pages = testpdf.pdf_pages(ctx, d / "c.pdf")
        ui.info(tr('Ausgabe von pdftopdf: {v1} Seite(n) bei 1 Eingabeseite und copies=2', v1=pages or '?'))
        if pages == 2:
            res.copies_ok = True
            ui.ok("Kopien werden in der Filterkette korrekt erzeugt")
        elif pages == 1:
            res.copies_ok = False
            ui.err("pdftopdf erzeugt trotz copies=2 nur 1 Seite")
        else:
            ui.warn("Seitenzahl nicht ermittelbar")
    else:
        ui.warn("PDF-Stufe lieferte keine Ausgabe:")
        _head(r.err)
    r = _cf(ctx, ppdargs, "application/vnd.cups-raster", hoch, d / "c.ras", "-n", "2")
    if (d / "c.ras").stat().st_size:
        ui.info("Raster-Header der ersten Seite (copies=2):")
        for k, v in testpdf.raster_header(d / "c.ras").items():
            print(f"        {k}={v}")
    else:
        ui.warn("Raster-Stufe lieferte keine Ausgabe:")
        _head(r.err)

    ui.sec("3. Querformat (PDF-Stufe, ohne Zusatzoptionen)")
    r = _cf(ctx, ppdargs, "application/vnd.cups-pdf", quer, d / "q.pdf")
    if (d / "q.pdf").stat().st_size:
        s = testpdf.shape(ctx, d / "q.pdf")
        ui.info(tr('Gemessene Form des Rahmens im Ergebnis: {s}', s=s))
        if s == "hoch":
            res.landscape_ok = True
            ui.ok("Querformat-Inhalt wurde auf das Hochformat-Blatt gedreht")
        elif s == "quer":
            res.landscape_ok = False
            ui.err("Querformat-Inhalt wurde NICHT gedreht (Rahmen bleibt quer, wird klein eingepasst)")
        else:
            ui.warn("Rahmen nicht messbar")
    else:
        ui.warn("PDF-Stufe lieferte keine Ausgabe:")
        _head(r.err)

    ui.sec("4. Gegenprobe: Hochformat mit orientation-requested=4")
    r = _cf(ctx, ppdargs, "application/vnd.cups-pdf", hoch, d / "o.pdf", "-o", "orientation-requested=4")
    if (d / "o.pdf").stat().st_size:
        s = testpdf.shape(ctx, d / "o.pdf")
        if s == "quer":
            res.orient_ok = True
            ui.ok("Explizite Drehung funktioniert")
        elif s == "hoch":
            res.orient_ok = False
            ui.err("Auch explizite Drehung wirkt nicht")
        else:
            ui.warn("Rahmen nicht messbar")
    else:
        ui.warn("PDF-Stufe lieferte keine Ausgabe:")
        _head(r.err)
    return res


def verify_files(ctx: Context) -> list[str] | None:
    """Dateien der Filter-Pakete gegen die Paketdatenbank prüfen. Liste der Abweichungen; None = nicht möglich.

    Konfigurationsdateien (von Hand angepasst, normal) werden nicht gemeldet.
    """
    pm = distro.get_pm(ctx)
    names = [n for key in ("cups-filters", "libcupsfilters") for n in distro.pkgs_for(pm.family, key) if pm.installed(n)]
    if not names:
        return []
    if pm.family == distro.ARCH:
        chk = ctx.sh.run(["pacman", "-Qkk", *names])                       # rc != 0 ist normal
        return [l for l in (chk.out + chk.err).splitlines() if l.strip() and " 0 altered files" not in l]
    if pm.family == distro.DEBIAN and ctx.sh.have("dpkg"):
        chk = ctx.sh.run(["dpkg", "--verify", *names])
    elif pm.family in (distro.FEDORA, distro.SUSE) and ctx.sh.have("rpm"):
        chk = ctx.sh.run(["rpm", "-V", *names])
    else:
        return None
    return [l for l in (chk.out + chk.err).splitlines() if l.strip() and not re.search(r"\sc\s+/", l)]


def _offer_swap(ctx: Context, pkg: str) -> tuple[bool, str | None]:
    """Cache-Version testweise installieren. Rückgabe: (installiert?, vorherige Datei)."""
    cur = pacman.installed(ctx, pkg)
    versions = pacman.cache_versions(pkg)
    if not cur or len(versions) < 2:
        ui.info(tr('Im Paket-Cache gibt es keine zweite Version von {pkg}', pkg=pkg))
        return False, None
    prev = next((v for v in versions if v.version == cur), None)
    labels = [f"{v.path.name}{'   <- installiert' if v is prev else ''}" for v in versions]
    i = ui.choose("Nummer wählen", labels)
    if i is None:
        return False, None
    if not pacman.install_file(ctx, versions[i].path):
        return False, None
    return True, str(prev.path) if prev else None


def run(ctx: Context, swap: bool = True) -> FilterResult:
    sh = ctx.sh
    if not sh.need("cupsfilter", "pdfinfo", "pdftoppm", "lpstat"):
        ui.info("Tipp: „Pakete → Abhängigkeiten prüfen …“ (bzw. `druck deps`) installiert Fehlendes.")
        return FilterResult()
    if not sh.ensure_sudo(True):
        return FilterResult()
    q = cupsutil.pick_queue(ctx)
    if not q:
        ui.err("Keine Warteschlange gefunden")
        return FilterResult()
    print(f"{ui.BD}{tr('Filter-Test  Queue: {q}', q=q)}{ui.N}")
    ppd = ctx.tmp / "q.ppd"
    if cupsutil.read_ppd(ctx, q, ppd):
        ppdargs = ["-p", str(ppd)]
        ui.info(tr('PPD: /etc/cups/ppd/{q}.ppd', q=q))
    else:
        ppdargs = ["-d", q]
        ui.info("Keine PPD-Datei – verwende Queue-Einstellungen von CUPS")
    quer, hoch = testpdf.make_test_pdfs(ctx.workdir("pdfs"))

    ui.sec("1. Paketstand der Filterkette")
    pm = distro.get_pm(ctx)
    for key in ("cups", "cups-filters", "libcupsfilters", "libppd", "qpdf", "ghostscript", "poppler", "hplip"):
        for name in distro.pkgs_for(pm.family, key):
            v = pm.installed(name)
            if v:
                ui.info(tr('{name} {v}', name=name, v=v))
    fdir = cupsutil.filter_dir()
    if fdir and (fdir / "pdftopdf").exists():
        ldd = sh.run(["ldd", fdir / "pdftopdf"])
        miss = [l.strip() for l in ldd.lines if "not found" in l]
        if miss:
            ui.err("pdftopdf: fehlende Bibliotheken:")
            ui.indent("\n".join(miss))
        else:
            ui.ok("pdftopdf: alle Bibliotheken auflösbar")
        for l in ldd.lines:
            if any(k in l for k in ("qpdf", "cupsfilters", "ppd")):
                print("        " + l.strip())
    else:
        ui.warn(tr('pdftopdf nicht gefunden in {fdir}', fdir=fdir))
    bad = verify_files(ctx)
    if bad is None:
        ui.info("Dateiprüfung der Pakete: für diese Distribution nicht verfügbar")
    elif bad:
        ui.warn("Paketdateien verändert/fehlend:")
        ui.indent("\n".join(bad[:12]))
    else:
        ui.ok("cups-filters/libcupsfilters: Dateien unverändert")

    res = measure(ctx, ppdargs, quer, hoch)

    ui.sec("ERGEBNIS")
    if res.verdict == "gut":
        ui.ok("Die Filterkette bis zum Raster arbeitet korrekt (Kopien + Drehung).")
        print("   → Sind echte Ausdrucke trotzdem falsch, liegt es hinter dieser Stufe (hpcups/Backend/Drucker).")
    else:
        if res.copies_ok is False:
            ui.err("Kopien gehen in der Filterkette verloren.")
        if res.landscape_ok is False:
            ui.err("Querformat wird in der Filterkette nicht gedreht.")
        print("   → Diese Fehler entstehen in pdftopdf (cups-filters/libcupsfilters/qpdf), VOR dem Druckertreiber.")
        print("     Darum ändert ein Treiberwechsel (ipp-usb ↔ HPLIP) nichts.")
        if swap and distro.get_pm(ctx).family != distro.ARCH:
            ui.info("Ältere Paketversionen testen: über „Downgrade“ (Menü Pakete) eine frühere Version installieren und "
                    "danach den Filtertest wiederholen. (Der Paket-Cache-Test gibt es nur unter Arch.)")
        elif swap:
            ui.info("Ältere Paketversionen aus dem Cache testen (jeweils rückgängig machbar).")
            ui.info("Eine ältere libcupsfilters liegt meist nicht im Cache – dafür gibt es 'matrix'.")
            for pkg in ("cups-filters", "libcupsfilters", "qpdf"):
                if not ctx.confirm(tr('Andere Version von {pkg} testen?', pkg=pkg), default=False):
                    continue
                done, prev = _offer_swap(ctx, pkg)
                if not done:
                    continue
                res = measure(ctx, ppdargs, quer, hoch)
                if res.verdict == "gut":
                    ui.sec("TREFFER")
                    ui.ok(tr('Mit dieser Version von {pkg} funktionieren Kopien und Drehung.', pkg=pkg))
                    print(tr("   Update-Schutz: Menü 'hold' (trägt {pkg} in IgnorePkg ein).", pkg=pkg))
                    break
                ui.warn(tr('Keine Besserung mit dieser Version von {pkg}.', pkg=pkg))
                if prev and ctx.confirm("Ursprüngliche Version wiederherstellen?"):
                    pacman.install_file(ctx, Path(prev))

    shutil.copy(quer, ctx.keep / "quer.pdf")
    shutil.copy(hoch, ctx.keep / "hoch.pdf")
    ui.info("Test-PDFs für echte Papier-Tests: ~/druck-test/quer.pdf und hoch.pdf")
    print(tr('\nPapier-Test von Hand:\n  lp -d {q} -o media=A4 ~/druck-test/quer.pdf\n  lp -d '
        '{q} -o media=A4 -n 2 ~/druck-test/hoch.pdf', q=q))
    return res
