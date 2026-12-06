"""Beliebige Version eines Pakets aus dem Arch-Archiv wählen und installieren."""
from __future__ import annotations

from .. import archive, distro, pacman, ui
from ..context import Context
from . import filtertest, hold
from ..i18n import tr


def run_generic(ctx: Context, pm, key: str) -> None:
    """Ältere Version aus den Paketquellen installieren (Debian: apt, Fedora: dnf, openSUSE: zypper)."""
    if pm.family == distro.UNKNOWN or not pm.supports_versions:
        ui.err("Für diese Distribution kann das Programm keine Paketversionen wechseln.")
        return
    names = distro.pkgs_for(pm.family, key)
    name = next((n for n in names if pm.installed(n)), None)
    if name is None:
        ui.err(tr('{key} ist nicht installiert (gesucht: {v1})', key=key, v1=', '.join(names)))
        return
    if not ctx.sh.ensure_sudo(True):
        return
    cur = pm.installed(name)
    print(f"{ui.BD}{tr('Versionen von {name}', name=name)}{ui.N}  {tr('(installiert: {cur})', cur=cur)}")
    versions = pm.versions(name)
    others = [v for v in versions if v != cur]
    if not others:
        ui.err("Keine andere Version in den Paketquellen gefunden. Viele Distributionen bewahren nur die aktuelle "
               "Version auf; ältere gibt es dann nur bei Archiven bzw. Snapshots der Distribution.")
        return
    labels = [f"{v:<30}" + ("  <- installiert" if v == cur else "") for v in versions]
    i = ui.choose("Nummer wählen", labels)
    if i is None:
        print("Abgebrochen.")
        return
    ver = versions[i]
    if ver == cur:
        ui.info("Diese Version ist bereits installiert.")
        return
    if not ctx.confirm(tr('{name} jetzt auf {ver} setzen? (Rückweg: dieselbe Funktion mit der bisherigen '
        'Version {cur})', name=name, ver=ver, cur=cur)):
        print("Abgebrochen.")
        return
    if not pm.install_version(name, ver):
        ui.err("Installation fehlgeschlagen (Abhängigkeitskonflikt? Version in den Paketquellen vorhanden?).")
        return
    if ctx.dry_run:
        ui.ok("Trockenlauf: nichts wurde wirklich installiert")
        return
    ui.ok(tr('{name} auf {ver} gesetzt.', name=name, ver=ver))
    if ctx.confirm("Filtertest jetzt ausführen (ohne Papier)?"):
        res = filtertest.run(ctx, swap=False)
        if res.verdict == "gut" and pm.supports_hold and ctx.confirm(tr('{name} jetzt festhalten (keine automatische Aktualisierung)?', name=name)):
            hold.run(ctx, key)


def run(ctx: Context, pkg: str = "libcupsfilters") -> None:
    pm = distro.get_pm(ctx)
    if pm.family != distro.ARCH:
        return run_generic(ctx, pm, pkg)
    sh = ctx.sh
    if not sh.ensure_sudo(True):
        return
    cur = pacman.installed(ctx, pkg)
    if not cur:
        ui.err(tr('{pkg} ist nicht installiert', pkg=pkg))
        return
    print(f"{ui.BD}{tr('Versionen von {pkg}', pkg=pkg)}{ui.N}  {tr('(installiert: {cur})', cur=cur)}")
    try:
        entries = archive.list_versions(pkg)
    except OSError as e:
        ui.err(tr('Liste konnte nicht geladen werden: {e}', e=e))
        ui.info(tr('Alternativ im Browser: {v1}', v1=archive.pkg_url(pkg)))
        return
    if not entries:
        ui.err("Keine Paketdateien in der Archivliste gefunden (Format geändert?)")
        return
    cached = {c.path.name for c in pacman.cache_versions(pkg)}
    labels = []
    for e in entries:
        note = "  <- installiert" if e.version == cur else ""
        note += " [im Cache]" if e.filename in cached else ""
        labels.append(f"{e.version:<22} {e.date:<18}{note}")
    i = ui.choose("Nummer wählen", labels)
    if i is None:
        print("Abgebrochen.")
        return
    entry = entries[i]
    file = pacman.CACHE / entry.filename
    if not file.is_file():
        ui.info(tr('Lade {v1} ...', v1=entry.filename))
        try:
            file = archive.download(pkg, entry, ctx.keep)
        except OSError as e:
            ui.err(tr('Download fehlgeschlagen: {e}', e=e))
            return
    ui.ok(tr('Paketdatei: {file}', file=file))

    dest = ctx.workdir("dg_check")
    pacman.extract(ctx, file, dest)
    libs = sorted((dest / "usr/lib").glob("lib*.so.[0-9]*")) if (dest / "usr/lib").is_dir() else []
    if libs:
        ui.info(tr('Bibliothek im Paket: {v1}', v1=libs[0].name))
        if pkg == "libcupsfilters" and not (dest / "usr/lib/libcupsfilters.so.2").exists():
            ui.err("Andere Bibliotheks-Hauptversion als libcupsfilters.so.2 – inkompatibel zu cups-filters.")
            return
        miss = [m for so in libs for m in pacman.missing_libs(ctx, so)]
        if miss:
            ui.warn("Diese Version findet Abhängigkeiten nicht (andere poppler-/qpdf-Version):")
            ui.indent("\n".join(miss))
            print("   → Installation würde die Filter unbrauchbar machen. Besser neu bauen (siehe 'matrix').")
            if not ctx.confirm("Trotzdem installieren? (nicht empfohlen)", default=False):
                print("Abgebrochen.")
                return
        else:
            ui.ok("Alle Bibliotheks-Abhängigkeiten auf deinem System auflösbar")

    if not ctx.confirm(tr('{pkg} jetzt auf {v1} setzen? (Rückweg: pacman -U auf das bisherige Paket im '
        'Cache)', pkg=pkg, v1=entry.version)):
        print("Abgebrochen.")
        return
    if not pacman.install_file(ctx, file):
        ui.err("pacman -U fehlgeschlagen (Signatur/Schlüssel, Abhängigkeitskonflikt?).")
        return
    ui.ok(tr('{pkg} installiert.', pkg=pkg))
    if ctx.confirm("Filtertest jetzt ausführen (ohne Papier)?"):
        res = filtertest.run(ctx, swap=False)
        if res.verdict == "gut" and ctx.confirm(tr('{pkg} jetzt in IgnorePkg festhalten?', pkg=pkg)):
            hold.run(ctx, pkg)
