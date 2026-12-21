import io
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from app.processing import sniff, pdf_merge, pdf_rotate, pdf_split, image_convert, ProcessingError

def make_pdf():
    w = PdfWriter()
    w.add_blank_page(width=200, height=300)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()

def make_image():
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(buf, "PNG")
    return buf.getvalue()

def test_pdf_detection_and_actions():
    a = make_pdf()
    assert sniff(a) == "pdf"
    assert len(PdfReader(io.BytesIO(pdf_merge([a, a]))).pages) == 2
    assert len(PdfReader(io.BytesIO(pdf_split(a)[0])).pages) == 1
    assert PdfReader(io.BytesIO(pdf_rotate(a))).pages[0].get("/Rotate") == 90

def test_images():
    raw = make_image()
    for typ in ("jpg", "png", "webp", "pdf"):
        data, extension = image_convert(raw, typ)
        assert data and extension == typ
        if typ == "pdf":
            assert sniff(data) == "pdf"
        else:
            assert sniff(data) == "image"

def test_invalid_files():
    with pytest.raises(ProcessingError):
        sniff(b"invalid")
    with pytest.raises(ProcessingError):
        pdf_merge([make_pdf()])
    with pytest.raises(ProcessingError):
        image_convert(make_pdf(), "jpg")
