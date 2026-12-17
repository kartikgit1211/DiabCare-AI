"""Digital PDF text/table extraction and 300 DPI page rasterization."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np
import pdfplumber


@dataclass
class ExtractedPdfContent:
    """Structured content extracted from a PDF file."""

    page_count: int
    is_scanned: bool
    lines: list[str]
    tables: list[list[list[str]]]
    rasterized_pages_rgb: list[np.ndarray]


def validate_pdf_bytes(raw_bytes: bytes, max_pages: int = 10) -> int:
    """Validate PDF magic header, structure, and page limit."""
    if not raw_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF signature.")
    try:
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"Corrupt or unreadable PDF: {exc}") from exc
    page_count = doc.page_count
    doc.close()
    if page_count == 0:
        raise ValueError("PDF contains zero pages.")
    if page_count > max_pages:
        raise ValueError(f"PDF exceeds maximum allowed limit of {max_pages} pages.")
    return page_count


def extract_pdf_content(
    source: bytes | str | Path,
    max_pages: int = 10,
    raster_dpi: int = 300,
) -> ExtractedPdfContent:
    """
    Extract text and tables from digital PDFs using pdfplumber with PyMuPDF fallback.

    Rasterizes pages at 300 DPI whenever selectable text is sparse/absent (scanned PDF),
    and also provides page images for verification crops when needed.
    """
    raw_bytes = Path(source).read_bytes() if isinstance(source, (str, Path)) else bytes(source)
    page_count = validate_pdf_bytes(raw_bytes, max_pages=max_pages)

    lines: list[str] = []
    tables: list[list[list[str]]] = []

    try:
        with pdfplumber.open(BytesIO(raw_bytes)) as pdf:
            for page in pdf.pages[:max_pages]:
                txt = page.extract_text() or ""
                if txt.strip():
                    lines.extend([ln.strip() for ln in txt.splitlines() if ln.strip()])
                for tbl in page.extract_tables() or []:
                    cleaned_rows = [
                        [(cell or "").strip() for cell in row] for row in tbl if row
                    ]
                    if cleaned_rows:
                        tables.append(cleaned_rows)
    except Exception:
        lines = []

    # Fallback to PyMuPDF text extraction if pdfplumber yielded nothing
    doc = fitz.open(stream=raw_bytes, filetype="pdf")
    if not lines:
        for page in doc:
            txt = page.get_text("text") or ""
            if txt.strip():
                lines.extend([ln.strip() for ln in txt.splitlines() if ln.strip()])

    is_scanned = len(" ".join(lines).strip()) < 40
    rasterized: list[np.ndarray] = []
    scale = raster_dpi / 72.0
    mat = fitz.Matrix(scale, scale)
    for page in doc:
        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        rasterized.append(arr.copy())
    doc.close()

    return ExtractedPdfContent(
        page_count=page_count,
        is_scanned=is_scanned,
        lines=lines,
        tables=tables,
        rasterized_pages_rgb=rasterized,
    )
