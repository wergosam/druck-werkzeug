"""Schnellcheck: Filtertest, bei Fehlern Matrix anbieten."""
from __future__ import annotations

from .. import distro, ui
from ..context import Context
from . import diagnose, filtertest, matrix


def run(ctx: Context) -> None:
    res = filtertest.run(ctx, swap=False)
    print()
    if res.verdict == "gut":
        ui.ok("Schnellcheck: Filterkette arbeitet korrekt.")
        print("   Sind echte Ausdrucke trotzdem falsch, hilft die vollständige Diagnose.")
        if ctx.confirm("Vollständige Diagnose jetzt starten?"):
            diagnose.run(ctx)
    elif res.verdict == "schlecht":
        ui.err("Schnellcheck: Kopien und/oder Drehung gehen in der Filterkette verloren.")
        if distro.get_pm(ctx).family == distro.ARCH:
            print("   Der Matrix-Test prüft eine ältere libcupsfilters, ohne das System zu verändern.")
            if ctx.confirm("Matrix-Test jetzt starten?"):
                matrix.run(ctx)
        else:
            print("   Nächster Schritt: vollständige Diagnose; ggf. Menü „Pakete → Downgrade“ (ältere Paketversion).")
            if ctx.confirm("Vollständige Diagnose jetzt starten?"):
                diagnose.run(ctx)
    else:
        ui.warn("Schnellcheck: Ergebnis nicht eindeutig.")
        if ctx.confirm("Vollständige Diagnose jetzt starten?"):
            diagnose.run(ctx)
