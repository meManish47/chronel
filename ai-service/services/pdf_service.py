from fastapi import HTTPException
from pydantic import BaseModel
import requests
import io
import re

from pdfminer.high_level import extract_text_to_fp
from pdfminer.layout import LAParams

# ─── Request Schema ────────────────────────────────────────────────
class PDFRequest(BaseModel):
    file_url: str
    note_id: int
    clerk_id: str


# ─── Text Cleaning ─────────────────────────────────────────────────
def clean_text(text: str, preserve_paragraphs: bool) -> str:
    if not preserve_paragraphs:
        return re.sub(r"\s+", " ", text).strip()

    # pdfminer separates text blocks with blank lines and pages with form feeds.
    # A single newline is just a line wrap, so it becomes a space.
    text = re.sub(r"\r\n?", "\n", text).replace("\f", "\n\n")
    blocks = re.split(r"\n\s*\n", text)
    blocks = (re.sub(r"\s+", " ", block).strip() for block in blocks)
    return "\n\n".join(block for block in blocks if block)


# ─── PDF Extraction (Advanced pdfminer) ────────────────────────────
def extract_text_from_pdf_bytes(pdf_bytes: bytes, preserve_paragraphs: bool) -> str:
    output = io.StringIO()
    laparams = LAParams()

    extract_text_to_fp(
        io.BytesIO(pdf_bytes),
        output,
        laparams=laparams
    )
    
    text = output.getvalue()
    return clean_text(text, preserve_paragraphs)


# ─── Scanned PDF Detection ─────────────────────────────────────────
def is_scanned_pdf(text: str) -> bool:
    return len(text.strip()) < 50


# ─── Download PDF (Safe) ───────────────────────────────────────────
def download_pdf(url: str) -> bytes:
    try:
        response = requests.get(url, timeout=10)  # ⏱ timeout added
        response.raise_for_status()
        return response.content
    except requests.exceptions.RequestException as e:
        # Don't echo str(e): it contains the presigned URL, which grants file access.
        status = getattr(e.response, "status_code", None)
        reason = f"HTTP {status}" if status else type(e).__name__
        # "from None" also keeps the URL out of logged tracebacks.
        raise HTTPException(status_code=502, detail=f"Download failed: {reason}") from None

