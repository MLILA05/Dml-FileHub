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

def test_pdf_text_extraction():
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    from app.processing import pdf_extract_text
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=300)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 50 Td (Dml FileHub) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    assert b"Dml FileHub" in pdf_extract_text(out.getvalue())
    from app.processing import pdf_to_docx
    from docx import Document
    doc = Document(io.BytesIO(pdf_to_docx(out.getvalue())))
    assert any("Dml FileHub" in para.text for para in doc.paragraphs)
    with pytest.raises(ProcessingError, match="OCR"):
        pdf_extract_text(make_pdf())


def test_pdf_metadata_compress_and_render():
    from app.processing import file_details, pdf_compress, pdf_to_images, safe_filename
    raw = make_pdf()
    assert file_details(raw) == ("pdf", "PDF", "Pages: 1")
    compressed = pdf_compress(raw)
    assert len(compressed) <= len(raw)
    assert len(PdfReader(io.BytesIO(compressed)).pages) == 1
    pages = pdf_to_images(raw)
    assert len(pages) == 1
    assert Image.open(io.BytesIO(pages[0])).format == "PNG"
    assert safe_filename("../hello.pdf", "pdf") == "hello.pdf"
    assert "Dimensions:" in file_details(make_image())[2]
