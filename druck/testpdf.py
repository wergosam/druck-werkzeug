"""Test-PDFs erzeugen, Rahmen messen, Raster-Header lesen."""
from __future__ import annotations

import re
import struct
import tempfile
from pathlib import Path

from .context import Context


def _pdf(path: Path, w: int, h: int, lines: list[tuple[int, int, int, str]]) -> None:
    c = "".join(f"BT /F1 {s} Tf {x} {y} Td ({t}) Tj ET\n" for s, x, y, t in lines)
    c += f"3 w 20 20 {w - 40} {h - 40} re S\n"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(c)} >>\nstream\n{c}endstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(out.encode("latin-1"))


def make_test_pdfs(d: Path) -> tuple[Path, Path]:
    """(quer.pdf, hoch.pdf) – A4 quer bzw. hoch, mit Rahmen."""
    quer, hoch = d / "quer.pdf", d / "hoch.pdf"
    _pdf(quer, 842, 595, [
        (44, 60, 480, "TEST QUERFORMAT (A4 quer)"),
        (28, 60, 400, "Dieser Text muss waagrecht entlang der LANGEN Kante laufen"),
        (28, 60, 350, "und die Seite fuellen. Rahmen rundum sichtbar."),
        (20, 330, 540, "OBEN"),
        (20, 340, 40, "UNTEN"),
    ])
    _pdf(hoch, 595, 842, [
        (44, 60, 740, "TEST HOCHFORMAT"),
        (24, 60, 680, "A4 hoch, 1 Seite"),
        (24, 60, 640, "Rahmen rundum sichtbar."),
        (20, 260, 800, "OBEN"),
    ])
    return quer, hoch


def frame_size(pgm: bytes, threshold: int = 160) -> tuple[int, int, int, int]:
    """Bounding-Box der dunklen Pixel einer PGM (P5): (breite, höhe, W, H).
    (0, 0, 0, 0) bei ungültiger Datei; (0, 0, W, H) bei leerer Seite."""
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+(\d+)\s", pgm)
    if not m:
        return 0, 0, 0, 0
    W, H = int(m[1]), int(m[2])
    px = pgm[m.end():]
    x0, y0, x1, y1 = W, H, -1, -1
    for y in range(H):
        row = px[y * W:(y + 1) * W]
        dark = [x for x, v in enumerate(row) if v < threshold]
        if dark:
            x0, x1 = min(x0, dark[0]), max(x1, dark[-1])
            y0, y1 = min(y0, y), max(y1, y)
    if x1 < 0:
        return 0, 0, W, H
    return x1 - x0 + 1, y1 - y0 + 1, W, H


def shape(ctx: Context, pdf: Path) -> str:
    """Form des gemessenen Rahmens der ersten Seite: 'quer' | 'hoch' | '?'."""
    with tempfile.TemporaryDirectory(dir=ctx.tmp) as td:
        base = Path(td) / "pg"
        ctx.sh.run(["pdftoppm", "-r", "30", "-gray", "-f", "1", "-l", "1", pdf, base])
        files = sorted(Path(td).glob("pg*.pgm"))
        if not files:
            return "?"
        bw, bh, _, _ = frame_size(files[0].read_bytes())
    if bw == 0:
        return "?"
    return "quer" if bw > bh else "hoch"


def pdf_pages(ctx: Context, pdf: Path) -> int | None:
    r = ctx.sh.run(["pdfinfo", pdf])
    m = re.search(r"^Pages:\s+(\d+)", r.out, re.M)
    return int(m[1]) if m else None


def raster_header(path: Path) -> dict[str, str]:
    """Erste Seite einer CUPS-Raster-Datei (v2/v3)."""
    data = path.read_bytes()[:2000]
    if len(data) < 1800:
        return {"raster": "leer"}
    sync = data[:4]
    if sync in (b"RaS2", b"RaS3"):
        e = ">"
    elif sync in (b"2SaR", b"3SaR"):
        e = "<"
    else:
        return {"raster": f"unbekannt({sync!r})"}
    h = data[4:]

    def u(off: int) -> int:
        return struct.unpack_from(e + "I", h, off)[0]

    return {
        "NumCopies": str(u(340)),
        "Orientation": str(u(344)),
        "PageSize": f"{u(352)}x{u(356)}",
        "Pixel": f"{u(372)}x{u(376)}",
        "Aufloesung": f"{u(276)}x{u(280)}",
    }
