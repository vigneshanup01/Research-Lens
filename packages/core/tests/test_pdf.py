import io

import pytest
from researchlens_core.pdf import InvalidPdfError, inspect_pdf, looks_like_pdf
from researchlens_core.storage import document_key, safe_filename


def test_inspects_page_count_and_title(make_pdf):
    info = inspect_pdf(io.BytesIO(make_pdf(pages=3, title="  Attention   Is All ")))
    assert info.num_pages == 3
    assert info.title == "Attention Is All"


def test_untitled_pdfs_have_no_title(make_pdf):
    assert inspect_pdf(io.BytesIO(make_pdf(title=None))).title is None


def test_rejects_non_pdf_bytes():
    assert not looks_like_pdf(b"PK\x03\x04 a zip file")
    with pytest.raises(InvalidPdfError, match="not a PDF"):
        inspect_pdf(io.BytesIO(b"hello world"))


def test_rejects_a_damaged_pdf(make_pdf):
    damaged = make_pdf()[:40]
    with pytest.raises(InvalidPdfError):
        inspect_pdf(io.BytesIO(damaged))


def test_rejects_encrypted_pdfs(make_pdf):
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf())))
    writer.encrypt(user_password="secret", owner_password="owner")
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(InvalidPdfError, match="Password"):
        inspect_pdf(io.BytesIO(buffer.getvalue()))


def test_inspection_rewinds_the_stream(make_pdf):
    stream = io.BytesIO(make_pdf())
    inspect_pdf(stream)
    assert stream.tell() == 0


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ("paper.pdf", "paper.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\My Paper (final).pdf", "My_Paper_final_.pdf"),
        ("...", "document.pdf"),
    ],
)
def test_filenames_are_made_safe_for_object_keys(raw, safe):
    assert safe_filename(raw) == safe


def test_document_keys_stay_under_the_document_prefix():
    import uuid

    doc_id = uuid.uuid4()
    assert document_key(doc_id, "../x.pdf") == f"documents/{doc_id}/source/x.pdf"
