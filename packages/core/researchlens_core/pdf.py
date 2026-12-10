"""Cheap PDF inspection: is it a PDF, how many pages, what is it called.

Used at upload time (validation) and by the parse stage. Real layout parsing
arrives in a later phase behind the Extractor/OCR components.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import BinaryIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

PDF_MAGIC = b"%PDF-"

# pypdf logs every recoverable oddity in a malformed file at WARNING.
logging.getLogger("pypdf").setLevel(logging.ERROR)


class InvalidPdfError(ValueError):
    """The bytes are not a PDF we can open."""


@dataclass(frozen=True)
class PdfInfo:
    num_pages: int
    title: str | None


def looks_like_pdf(head: bytes) -> bool:
    # The spec allows up to 1 KiB of junk before the header; real files rarely
    # use it, but tolerating it costs nothing.
    return PDF_MAGIC in head[:1024]


def inspect_pdf(stream: BinaryIO) -> PdfInfo:
    """Open the PDF in ``stream`` and report page count and title.

    Raises :class:`InvalidPdfError` for anything unreadable, including
    password-protected files (they cannot be parsed downstream either).
    """
    stream.seek(0)
    if not looks_like_pdf(stream.read(1024)):
        raise InvalidPdfError("The file is not a PDF.")
    stream.seek(0)
    try:
        reader = PdfReader(stream)
        if reader.is_encrypted and not reader.decrypt(""):
            raise InvalidPdfError("Password-protected PDFs are not supported.")
        num_pages = len(reader.pages)
        title = _clean_title(reader.metadata.title if reader.metadata else None)
    except InvalidPdfError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
        raise InvalidPdfError("The PDF could not be read; it may be damaged.") from exc
    finally:
        stream.seek(0)
    if num_pages < 1:
        raise InvalidPdfError("The PDF has no pages.")
    return PdfInfo(num_pages=num_pages, title=title)


def _clean_title(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    title = " ".join(raw.split())
    return title[:500] or None
