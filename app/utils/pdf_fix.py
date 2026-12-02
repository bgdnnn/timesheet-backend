"""Repair construction drawing PDFs whose visible page does not match the drawing.

Two families of broken PDFs reach us:

1. Revit / ProSheets A1 sheets "printed" through Ghostscript onto portrait Letter
   (612x792) with a NEGATIVE vertical shift: the bottom/left of the sheet is clipped off.
   Fixed by the original fast path (`_fix_revit_letter_page`), unchanged.

2. Any other document "printed" through Ghostscript onto portrait Letter with the page
   scaled down and placed somewhere inside 612x792 (Word/InDesign/MicroStation exports
   seen on 2026-11-24: Quelfire, Mandik, Nullifire, Rockwool, BDP sketches...). These
   usually keep a scaled CropBox that was never moved with the content, so viewers show
   only part of the drawing, or the drawing sits small in a mostly blank page.
   Also pages whose CropBox simply sits inside the MediaBox and hides part of the drawing.
   Fixed by the "deep" path: render the page (all boxes removed), find where ink actually
   is, and make that (plus a small margin) the page's MediaBox/CropBox.

The deep path needs `pdftoppm` (poppler-utils) and Pillow; without them it is skipped.
Every fix is idempotent: a repaired page no longer matches any of the detections.
"""
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile

import pypdf
from pypdf.generic import DecodedStreamObject, NameObject, RectangleObject

logger = logging.getLogger(__name__)

# q 0 0 612 792 re W* n <a> 0 0 <a> <e> <f> cm   (Ghostscript fit-to-Letter prologue)
_GS_LETTER_RE = re.compile(
    rb"q\s+0\s+0\s+612\s+792\s+re\s+W\*\s+n\s+([0-9.\-]+)\s+([0-9.\-]+)\s+([0-9.\-]+)\s+"
    rb"([0-9.\-]+)\s+([0-9.\-]+)\s+([0-9.\-]+)\s+cm"
)
_GS_CLIP = b"0 0 612 792 re W* n"
_EXTRA_BOXES = ("/CropBox", "/BleedBox", "/TrimBox", "/ArtBox")

RENDER_DPI = 50          # ~1.5 pt per pixel: plenty to find the drawing's edges
INK_THRESHOLD = 245      # grey value below this counts as ink
MARGIN_PT = 6.0          # white margin kept around the drawing
MIN_GAIN_PT = 4.0        # ignore box changes smaller than this (rounding noise)


def _page_stream(page) -> bytes | None:
    contents = page.get_contents()
    if contents is None:
        return None
    if isinstance(contents, list):
        return b"".join(c.get_data() for c in contents)
    return contents.get_data()


def _set_single_stream(page, data: bytes):
    # ONE new stream holding the whole (joined) content. Writing joined data back into only
    # the first stream of an array would draw the rest twice (2026-11-23 bug).
    stream = DecodedStreamObject()
    stream.set_data(data)
    page[NameObject("/Contents")] = stream


def _box(page, name):
    return [float(v) for v in page[name]] if name in page else None


def _fix_revit_letter_page(page, stream: bytes, f: float):
    """Original fast path for the Revit A1 -> Letter case (negative shift)."""
    y_min = int(f - 2)
    y_max = int(792 + f + 2)
    _set_single_stream(page, stream.replace(_GS_CLIP, b" " * len(_GS_CLIP)))
    page.mediabox = RectangleObject([0, y_min, 565, y_max])
    page.cropbox = RectangleObject([0, y_min, 565, y_max])


def _have_deep_tools() -> bool:
    if not shutil.which("pdftoppm"):
        return False
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def _ink_boxes(pages_media: list[list[float]], pdf_bytes: bytes) -> list[list[float] | None]:
    """Render every page of pdf_bytes and return the ink bbox of each in PDF user space.

    pages_media[i] is the MediaBox of page i (the rendered area, no rotation, no CropBox).
    """
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="pdffix-") as tmp:
        src = os.path.join(tmp, "in.pdf")
        with open(src, "wb") as fh:
            fh.write(pdf_bytes)
        subprocess.run(
            ["pdftoppm", "-gray", "-r", str(RENDER_DPI), src, os.path.join(tmp, "p")],
            check=True, capture_output=True, timeout=300,
        )
        renders = sorted(
            (n for n in os.listdir(tmp) if n.startswith("p-") and n.endswith(".pgm")),
            key=lambda n: int(n[2:-4]),
        )
        if len(renders) != len(pages_media):
            raise RuntimeError(f"rendered {len(renders)} pages, expected {len(pages_media)}")
        out = []
        scale = 72.0 / RENDER_DPI
        for name, mb in zip(renders, pages_media):
            with Image.open(os.path.join(tmp, name)) as im:
                ink = im.convert("L").point(lambda v: 255 if v < INK_THRESHOLD else 0)
                bb = ink.getbbox()
            if not bb:
                out.append(None)
                continue
            px0, py0, px1, py1 = bb
            x0, _, x1, y1 = mb
            out.append([x0 + px0 * scale, y1 - py1 * scale, x0 + px1 * scale, y1 - py0 * scale])
        return out


def _deep_fix(writer: pypdf.PdfWriter, candidates: list[tuple[int, bool]]) -> int:
    """Fit the boxes of the candidate pages to their drawn content. Returns pages changed.

    candidates: (page index, fit) — fit=True (Ghostscript Letter pages): the page becomes the
    drawing's box. fit=False (CropBox inside MediaBox): the CropBox only grows, and only when
    ink is hidden outside it, so correct pages are never trimmed.
    """
    probe = pypdf.PdfWriter()
    medias = []
    for idx, _ in candidates:
        src = writer.pages[idx]
        mb = [float(v) for v in src.mediabox]
        medias.append(mb)
        p = probe.add_page(src)
        for k in _EXTRA_BOXES + ("/Rotate",):
            if k in p:
                del p[NameObject(k)]
        p.mediabox = RectangleObject(mb)
    buf = io.BytesIO()
    probe.write(buf)
    boxes = _ink_boxes(medias, buf.getvalue())

    changed = 0
    for (idx, fit), mb, ink in zip(candidates, medias, boxes):
        if ink is None:
            continue  # blank page: nothing to show, leave it
        page = writer.pages[idx]
        new = [
            max(mb[0], ink[0] - MARGIN_PT),
            max(mb[1], ink[1] - MARGIN_PT),
            min(mb[2], ink[2] + MARGIN_PT),
            min(mb[3], ink[3] + MARGIN_PT),
        ]
        old = [float(v) for v in page.cropbox]
        if not fit:
            hidden = (old[0] - ink[0], old[1] - ink[1], ink[2] - old[2], ink[3] - old[3])
            if max(hidden) < MIN_GAIN_PT:
                continue  # everything drawn is already visible
            new = [min(old[0], new[0]), min(old[1], new[1]), max(old[2], new[2]), max(old[3], new[3])]
        if all(abs(a - b) < MIN_GAIN_PT for a, b in zip(new, old)):
            continue
        for k in _EXTRA_BOXES:
            if k in page:
                del page[NameObject(k)]
        page.mediabox = RectangleObject(new)
        page.cropbox = RectangleObject(new)
        changed += 1
    return changed


def fix_pdf_cad_clipping(pdf_bytes: bytes, deep: bool = True) -> bytes:
    """Return a copy of pdf_bytes where every page shows its whole drawing.

    deep=False only runs the cheap Revit fix (safe for every file view); deep=True also
    renders suspicious pages to fit the page to the drawing (used on upload / repair).
    Returns the input unchanged when nothing needs fixing or anything goes wrong.
    """
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        return pdf_bytes
    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        writer = pypdf.PdfWriter()
        modified = False
        deep_candidates = []
        deep = deep and _have_deep_tools()

        for page in reader.pages:
            stream = _page_stream(page)
            m = _GS_LETTER_RE.search(stream[:600]) if stream is not None else None
            if m and float(m.group(6)) < -1.0:
                _fix_revit_letter_page(page, stream, float(m.group(6)))
                out = writer.add_page(page)
                try:
                    out.compress_content_streams()
                except Exception:
                    pass
                modified = True
                continue

            if m and deep:
                # Scaled into the Letter page: drop the (harmless) Letter clip so the page is
                # not re-detected, then fit the boxes to the drawing below.
                _set_single_stream(page, stream.replace(_GS_CLIP, b" " * len(_GS_CLIP), 1))
                out = writer.add_page(page)
                try:
                    out.compress_content_streams()
                except Exception:
                    pass
                modified = True
                deep_candidates.append((len(writer.pages) - 1, True))
                continue

            out = writer.add_page(page)
            mb, cb = _box(page, "/MediaBox"), _box(page, "/CropBox")
            if not m and mb and cb and any(abs(a - b) >= MIN_GAIN_PT for a, b in zip(mb, cb)):
                # CropBox hides part of the MediaBox: check nothing drawn is hidden by it
                deep_candidates.append((len(writer.pages) - 1, False))

        if deep_candidates and deep:
            try:
                if _deep_fix(writer, deep_candidates):
                    modified = True
            except Exception as e:
                # Never store a half-fixed page (Letter clip removed, boxes not fitted):
                # fall back to the fast path only.
                logger.warning(f"fix_pdf_cad_clipping deep pass failed: {e}")
                return fix_pdf_cad_clipping(pdf_bytes, deep=False)

        if modified:
            out_io = io.BytesIO()
            writer.write(out_io)
            return out_io.getvalue()
        return pdf_bytes
    except Exception as e:
        logger.warning(f"fix_pdf_cad_clipping error: {e}")
        return pdf_bytes
