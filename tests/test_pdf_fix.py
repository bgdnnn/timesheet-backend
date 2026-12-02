import io
import shutil
import unittest

import pypdf
from pypdf.generic import DecodedStreamObject, NameObject, RectangleObject

from app.utils.pdf_fix import fix_pdf_cad_clipping


def make_pdf(content: bytes, media=(0, 0, 612, 792), crop=None) -> bytes:
    w = pypdf.PdfWriter()
    page = w.add_blank_page(width=media[2] - media[0], height=media[3] - media[1])
    page.mediabox = RectangleObject(media)
    if crop:
        page.cropbox = RectangleObject(crop)
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[NameObject("/Contents")] = w._add_object(stream)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def boxes(pdf: bytes):
    p = pypdf.PdfReader(io.BytesIO(pdf)).pages[0]
    return [round(float(v)) for v in p.mediabox], [round(float(v)) for v in p.cropbox]


# A landscape sheet scaled 0.5 into the Letter page (Ghostscript prologue), drawn at
# x 50..350, y 350..500 of the Letter page, with a stale CropBox that hides most of it.
GS_INSIDE = b"q 0 0 612 792 re W* n .5 0 0 .5 0 300 cm 0 0 0 rg 100 100 600 300 re f Q"


@unittest.skipUnless(shutil.which("pdftoppm"), "pdftoppm not installed")
class PdfFixTests(unittest.TestCase):
    def test_letter_page_is_fitted_to_the_drawing(self):
        src = make_pdf(GS_INSIDE, crop=(0, 0, 612, 400))
        fixed = fix_pdf_cad_clipping(src)
        media, crop = boxes(fixed)
        self.assertEqual(media, crop)
        x0, y0, x1, y1 = crop
        self.assertTrue(40 <= x0 <= 50 and 340 <= y0 <= 350, crop)
        self.assertTrue(350 <= x1 <= 360 and 500 <= y1 <= 510, crop)
        self.assertNotIn(b"612 792 re W* n", pypdf.PdfReader(io.BytesIO(fixed)).pages[0].get_contents().get_data())

    def test_fix_is_idempotent(self):
        fixed = fix_pdf_cad_clipping(make_pdf(GS_INSIDE, crop=(0, 0, 612, 400)))
        self.assertEqual(fix_pdf_cad_clipping(fixed), fixed)

    def test_view_path_leaves_letter_pages_alone(self):
        src = make_pdf(GS_INSIDE, crop=(0, 0, 612, 400))
        self.assertEqual(fix_pdf_cad_clipping(src, deep=False), src)

    def test_cropbox_hiding_ink_grows(self):
        src = make_pdf(b"0 0 0 rg 100 100 300 300 re f", crop=(0, 0, 250, 250))
        _, crop = boxes(fix_pdf_cad_clipping(src))
        self.assertLessEqual(crop[0], 0)
        self.assertGreaterEqual(crop[2], 400)
        self.assertGreaterEqual(crop[3], 400)

    def test_cropbox_with_everything_visible_is_untouched(self):
        src = make_pdf(b"0 0 0 rg 100 100 50 50 re f", crop=(50, 50, 300, 300))
        self.assertEqual(fix_pdf_cad_clipping(src), src)

    def test_plain_pdf_is_untouched(self):
        src = make_pdf(b"0 0 0 rg 100 100 50 50 re f")
        self.assertEqual(fix_pdf_cad_clipping(src), src)

    def test_revit_negative_shift_fast_path_unchanged(self):
        src = make_pdf(b"q 0 0 612 792 re W* n .33221477 0 0 .33221477 0 -120.201355 cm 0 0 0 rg 0 0 100 100 re f Q")
        for deep in (True, False):
            media, crop = boxes(fix_pdf_cad_clipping(src, deep=deep))
            self.assertEqual(media, [0, -122, 565, 673])
            self.assertEqual(crop, media)

    def test_non_pdf_bytes_returned_as_is(self):
        self.assertEqual(fix_pdf_cad_clipping(b"hello"), b"hello")


if __name__ == "__main__":
    unittest.main()
