"""Synchronous converters run in a bounded worker thread, never on webhook event loop."""
import io
from pathlib import Path
import re
from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter

MAX_PDF_PAGES = 100
MAX_PIXELS = 24_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

class ProcessingError(Exception):
    pass

def sniff(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image"
    raise ProcessingError("Unsupported file. Please send a PDF, JPG, PNG or WebP.")

def _reader(raw: bytes) -> PdfReader:
    if sniff(raw) != "pdf":
        raise ProcessingError("Expected a PDF file.")
    try:
        r = PdfReader(io.BytesIO(raw), strict=True)
        if r.is_encrypted:
            raise ProcessingError("Password-protected PDFs are not supported yet.")
        if len(r.pages) > MAX_PDF_PAGES:
            raise ProcessingError("PDF has too many pages for this version.")
        return r
    except ProcessingError:
        raise
    except Exception as exc:
        raise ProcessingError("The PDF could not be read.") from exc

def pdf_merge(chunks: list[bytes]) -> bytes:
    if not 2 <= len(chunks) <= 5:
        raise ProcessingError("Merge needs 2 to 5 PDF documents.")
    writer = PdfWriter()
    total_pages = 0
    for chunk in chunks:
        r = _reader(chunk)
        total_pages += len(r.pages)
        if total_pages > MAX_PDF_PAGES:
            raise ProcessingError("Combined PDF exceeds the page limit.")
        for page in r.pages:
            writer.add_page(page)
    target = io.BytesIO()
    writer.write(target)
    return target.getvalue()

def pdf_rotate(raw: bytes) -> bytes:
    r = _reader(raw)
    writer = PdfWriter()
    for p in r.pages:
        p.rotate(90)
        writer.add_page(p)
    target = io.BytesIO()
    writer.write(target)
    return target.getvalue()

def pdf_split(raw: bytes) -> list[bytes]:
    r = _reader(raw)
    if len(r.pages) > 10:
        raise ProcessingError("Split supports at most 10 pages on the free service.")
    outputs = []
    for page in r.pages:
        w = PdfWriter()
        w.add_page(page)
        stream = io.BytesIO()
        w.write(stream)
        outputs.append(stream.getvalue())
    return outputs

def pdf_extract_text(raw: bytes) -> bytes:
    """Extract existing selectable text; scanned pages need OCR (not yet supported)."""
    reader = _reader(raw)
    blocks = []
    total = 0
    for number, page in enumerate(reader.pages, 1):
        content = page.extract_text() or ""
        if content.strip():
            total += len(content)
            if total > 1_000_000:
                raise ProcessingError("Extracted text exceeds the size limit.")
            blocks.append(f"--- Page {number} ---\n{content.strip()}")
    if not blocks:
        raise ProcessingError("No selectable text found. Scanned PDFs require OCR.")
    return "\n\n".join(blocks).encode("utf-8")

def image_convert(raw: bytes, target: str) -> tuple[bytes, str]:
    if sniff(raw) != "image":
        raise ProcessingError("Expected a JPG, PNG or WebP image.")
    if target not in {"jpg", "png", "webp", "pdf"}:
        raise ProcessingError("Invalid image output format.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            if im.width * im.height > MAX_PIXELS:
                raise ProcessingError("Image dimensions are too large.")
            if target in {"jpg", "pdf"}:
                # Flatten transparency on white to preserve appearance.
                canvas = Image.new("RGB", im.size, "white")
                if "A" in im.getbands():
                    canvas.paste(im.convert("RGBA"), mask=im.convert("RGBA").getchannel("A"))
                else:
                    canvas.paste(im.convert("RGB"))
                im = canvas
            else:
                im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
            out = io.BytesIO()
            if target == "jpg":
                im.save(out, format="JPEG", quality=87, optimize=True)
            elif target == "png":
                im.save(out, format="PNG", optimize=True)
            elif target == "webp":
                im.save(out, format="WEBP", quality=85, method=3)
            else:
                im.save(out, format="PDF")
            return out.getvalue(), target
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ProcessingError("The image could not be processed.") from exc


def file_details(raw: bytes) -> tuple[str, str, str]:
    kind = sniff(raw)
    if kind == "pdf":
        return kind, "PDF", f"Pages: {len(_reader(raw).pages)}"
    try:
        with Image.open(io.BytesIO(raw)) as im:
            width, height = im.size
            if width * height > MAX_PIXELS:
                raise ProcessingError("Image dimensions are too large.")
            fmt = im.format
            im.verify()
            return kind, fmt, f"Dimensions: {width} × {height} px"
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ProcessingError("The image could not be read.") from exc


def safe_filename(name: str, ext: str) -> str:
    stem = name.replace("\\", "/").split("/")[-1].rsplit(".", 1)[0]
    stem = re.sub(r"[^\w .-]", "_", stem).strip(" .")[:80]
    return f"{stem or 'file'}.{ext.lower()}"


def pdf_compress(raw: bytes) -> bytes:
    writer = PdfWriter(clone_from=_reader(raw))
    for page in writer.pages:
        page.compress_content_streams()
    writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    target = io.BytesIO()
    writer.write(target)
    result = target.getvalue()
    return result if len(result) < len(raw) else raw


def pdf_to_docx(raw: bytes) -> bytes:
    """Text-only Word export; no layout preservation."""
    from docx import Document
    text = pdf_extract_text(raw).decode("utf-8")
    document = Document()
    for line in text.splitlines():
        clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", line)
        document.add_paragraph(clean)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def pdf_to_images(raw: bytes) -> list[bytes]:
    import pypdfium2 as pdfium
    if len(_reader(raw).pages) > 10:
        raise ProcessingError("PDF to images supports up to 10 pages.")
    images = []
    total = 0
    pdf = pdfium.PdfDocument(raw)
    try:
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                width, height = page.get_size()
                if width <= 0 or height <= 0:
                    raise ProcessingError("Invalid PDF page dimensions.")
                bitmap = page.render(scale=min(1.5, 2000 / max(width, height)))
                try:
                    output = io.BytesIO()
                    image = bitmap.to_pil()
                    try:
                        image.save(output, format="PNG")
                    finally:
                        image.close()
                    data = output.getvalue()
                finally:
                    bitmap.close()
                total += len(data)
                if total > 30 * 1024 * 1024:
                    raise ProcessingError("Combined rendered images exceed 30 MB.")
                images.append(data)
            finally:
                page.close()
    finally:
        pdf.close()
    return images
