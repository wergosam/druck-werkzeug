"""A/B-Test: pdftopdf × libcupsfilters-Version, ohne das System zu verändern."""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .. import archive, cupsutil, distro, pacman, testpdf, ui
from ..context import Context
from ..i18n import tr


@dataclass
class Combo:
    label: str
    filter: Path
    libdir: Path | None


@dataclass
class ComboResult:
    label: str
    pages: int = 0
    auto_rotated: bool = False      # Querformat-Test: Ergebnis steht hochkant
    orient_ok: bool = False         # orientation-requested=4 liefert quer
    stderr: list[str] = field(default_factory=list)

    @property
    def good(self) -> bool:
        return self.pages == 2 and self.auto_rotated and self.orient_ok


def _run_filter(ctx: Context, combo: Combo, ppd: Path, queue: str, out: Path,
                copies: int, opts: str, src: Path):
    env = {"PPD": str(ppd), "CONTENT_TYPE": "application/pdf",
           "FINAL_CONTENT_TYPE": "application/vnd.cups-pdf", "PRINTER": queue}
    if combo.libdir:
        env["LD_LIBRARY_PATH"] = str(combo.libdir)
    return ctx.sh.run([combo.filter, "1", ctx.user, "test", str(copies), opts, src],
                      env=env, timeout=120, stdout_file=out)


def run_combo(ctx: Context, combo: Combo, ppd: Path, queue: str, quer: Path, hoch: Path) -> ComboResult:
    d = ctx.workdir("mx_" + str(abs(hash(combo.label))))
    res = ComboResult(combo.label)
    r1 = _run_filter(ctx, combo, ppd, queue, d / "c.pdf", 2, "copies=2 media=A4", hoch)
    res.pages = testpdf.pdf_pages(ctx, d / "c.pdf") or 0
    _run_filter(ctx, combo, ppd, queue, d / "q.pdf", 1, "media=A4", quer)
    res.auto_rotated = testpdf.shape(ctx, d / "q.pdf") == "hoch"
    _run_filter(ctx, combo, ppd, queue, d / "o.pdf", 1, "orientation-requested=4 media=A4", hoch)
    res.orient_ok = testpdf.shape(ctx, d / "o.pdf") == "quer"
    keys = ("error", "warn", "copies", "orient", "rotat", "fail", "unsupported")
    res.stderr = [l for l in r1.err.splitlines() if any(k in l.lower() for k in keys)][:4]
    c1 = f"{ui.G}2 Seiten{ui.N}" if res.pages == 2 else f"{ui.R}{res.pages} Seite(n){ui.N}"
    c2 = f"{ui.G}{tr('gedreht')}{ui.N}" if res.auto_rotated else f"{ui.R}{tr('nicht gedreht')}{ui.N}"
    c3 = f"{ui.G}ok{ui.N}" if res.orient_ok else f"{ui.R}{tr('wirkt nicht')}{ui.N}"
    print(f"   {combo.label}")
    print(f"        Kopien (copies=2): {c1} | Querformat automatisch: {c2} | orientation-requested=4: {c3}")
    if res.stderr:
        print("        stderr (Auszug):")
        ui.indent("\n".join(res.stderr), 10)
    return res


def run(ctx: Context, libpkg: Path | None = None) -> None:
    if distro.get_pm(ctx).family != distro.ARCH:
        ui.err("Der Matrix-Test funktioniert nur unter Arch/Manjaro: Er entpackt ältere Pakete aus dem "
               "pacman-Cache bzw. dem Arch Linux Archive.")
        ui.info("Alternative auf anderen Distributionen: Menü „Pakete → Downgrade“ (ältere Version aus den "
                "Paketquellen installieren) und danach den Filtertest wiederholen.")
        return
    sh = ctx.sh
    if not sh.need("pdfinfo", "pdftoppm", "ldd", "lpstat") or not sh.ensure_sudo(True):
        return
    q = cupsutil.pick_queue(ctx)
    if not q:
        ui.err("Keine Warteschlange gefunden")
        return
    ppd = ctx.tmp / "q.ppd"
    if not cupsutil.read_ppd(ctx, q, ppd):
        ui.err(tr('PPD /etc/cups/ppd/{q}.ppd nicht lesbar', q=q))
        return
    print(f"{ui.BD}{tr('Matrix-Test  Queue: {q}', q=q)}{ui.N}")
    quer, hoch = testpdf.make_test_pdfs(ctx.workdir("pdfs"))
    shutil.copy(quer, ctx.keep / "quer.pdf")
    shutil.copy(hoch, ctx.keep / "hoch.pdf")

    ui.sec("1. Pakete bereitstellen")
    fdir = cupsutil.filter_dir()
    cur_filter = fdir / "pdftopdf" if fdir else None
    if not cur_filter or not cur_filter.exists():
        ui.err("pdftopdf nicht gefunden")
        return
    cf_ver = pacman.installed(ctx, "cups-filters")
    lib_ver = pacman.installed(ctx, "libcupsfilters")
    ui.info(tr('Installiert: cups-filters {cf_ver} / libcupsfilters {lib_ver} / qpdf {v1}', cf_ver=cf_ver, lib_ver=lib_ver, v1=pacman.installed(ctx, 'qpdf')))

    # älteres cups-filters aus dem Cache (nur temporär entpackt)
    cf_old: Path | None = None
    cands = [c for c in pacman.cache_versions("cups-filters") if c.version != cf_ver]
    if cands:
        old = cands[-1]
        dest = ctx.workdir("cf_old")
        if pacman.extract(ctx, old.path, dest) and (dest / "usr/lib/cups/filter/pdftopdf").exists():
            cf_old = dest / "usr/lib/cups/filter/pdftopdf"
            ui.ok(tr('cups-filters {v1} aus dem Cache entpackt (nur temporär)', v1=old.version))
    else:
        ui.info("Keine andere cups-filters-Version im Cache – diese Kombination entfällt")

    # ältere libcupsfilters
    lib_pkg = libpkg
    if lib_pkg is None:
        ui.info("Suche libcupsfilters 2.1.1 im Arch Linux Archive (HTTPS) ...")
        try:
            entries = [e for e in archive.list_versions("libcupsfilters") if e.version.startswith("2.1.1-")]
            if entries:
                lib_pkg = archive.download("libcupsfilters", entries[-1], ctx.keep)
                ui.ok(tr('Heruntergeladen: {v1} (gespeichert in {v2})', v1=lib_pkg.name, v2=ctx.keep))
            else:
                ui.warn("Keine Version 2.1.1-* im Archiv gefunden")
        except OSError as e:
            ui.warn(tr('Archiv nicht erreichbar: {e}', e=e))
    oldlib: Path | None = None
    needs_build = False
    if lib_pkg and lib_pkg.is_file():
        dest = ctx.workdir("lib_old")
        pacman.extract(ctx, lib_pkg, dest)
        so = dest / "usr/lib/libcupsfilters.so.2"
        if so.exists():
            miss = pacman.missing_libs(ctx, so)
            if miss:
                ui.warn("Die alte Bibliothek findet Abhängigkeiten nicht (andere Poppler-/qpdf-Version):")
                ui.indent("\n".join(miss))
                needs_build = True
            else:
                oldlib = dest / "usr/lib"
                ui.ok("Alte libcupsfilters ist mit den installierten Bibliotheken ladbar")
        else:
            ui.warn("libcupsfilters.so.2 im Paket nicht gefunden")
    else:
        ui.warn("Kein älteres libcupsfilters-Paket verfügbar (Download von Hand + Option -l).")

    ui.sec("2. Matrix: Filter × Bibliothek")
    cur_label = f"cups-filters {cf_ver} (installiert) + libcupsfilters {lib_ver} (installiert)"
    combos = [Combo(cur_label, cur_filter, None)]
    old_label = tr('cups-filters {cf_ver} (installiert) + libcupsfilters 2.1.1 (alt, temporär)', cf_ver=cf_ver)
    if oldlib:
        combos.append(Combo(old_label, cur_filter, oldlib))
    if cf_old:
        combos.append(Combo("cups-filters (alt, temporär) + libcupsfilters installiert", cf_old, None))
        if oldlib:
            combos.append(Combo("cups-filters (alt, temporär) + libcupsfilters 2.1.1 (alt, temporär)", cf_old, oldlib))
    results = {c.label: run_combo(ctx, c, ppd, q, quer, hoch) for c in combos}

    ui.sec("3. Auswertung")
    if results[cur_label].good:
        ui.ok("Schon die installierte Kombination arbeitet in diesem direkten Test korrekt.")
        print("   → Der Fehler liegt nicht im pdftopdf-Aufruf, sondern in dem, was CUPS/Programme übergeben,")
        print("     oder hinter der Filterstufe. Hilfreich: Diagnose mit Debug-Log eines echten Auftrags.")
        return
    ui.err("Die installierte Kombination macht Kopien/Drehung falsch.")
    if oldlib and results[old_label].good:
        ui.ok("Mit der alten libcupsfilters 2.1.1 funktioniert alles → Ursache ist die neuere Bibliothek.")
        print(tr('   Installation per pacman (Signaturprüfung): {lib_pkg}', lib_pkg=lib_pkg))
        print("   Rückweg: sudo pacman -U auf das neuere Paket im Cache.")
        if ctx.confirm("libcupsfilters jetzt auf 2.1.1 zurücksetzen?"):
            if pacman.install_file(ctx, lib_pkg):
                ui.ok("Installiert. Echte Ausdrucke testen:")
                print(f"   lp -d {q} -o media=A4 ~/druck-test/quer.pdf")
                print(f"   lp -d {q} -o media=A4 -n 2 ~/druck-test/hoch.pdf")
                print("   Update-Schutz: Menü 'hold' (IgnorePkg = libcupsfilters).")
            else:
                ui.err("pacman -U fehlgeschlagen (Signatur/Schlüssel?). Meldung oben ansehen.")
    elif needs_build:
        ui.warn("Die alte Bibliothek passt nicht zu den aktuellen Poppler-/qpdf-Versionen und muss neu gebaut werden:")
        print("     sudo pacman -S --needed base-devel git")
        print("     git clone https://gitlab.archlinux.org/archlinux/packaging/packages/libcupsfilters.git")
        print("     cd libcupsfilters && git tag | tail    # Tag 2.1.1-4 suchen")
        print("     git checkout 2.1.1-4 && makepkg -si")
    elif not lib_pkg:
        ui.warn("Ohne älteres Bibliothekspaket lässt sich die Hypothese nicht prüfen.")
    else:
        ui.warn("Auch die alte Bibliothek behebt es nicht – libcupsfilters ist wohl nicht (allein) die Ursache.")
