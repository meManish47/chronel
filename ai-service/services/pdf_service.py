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
def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text)   # collapse spaces
    text = re.sub(r"\n+", " ", text)   # remove newlines
    return text.strip()


# ─── PDF Extraction (Advanced pdfminer) ────────────────────────────
def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    output = io.StringIO()
    laparams = LAParams()

    extract_text_to_fp(
        io.BytesIO(pdf_bytes),
        output,
        laparams=laparams
    )
    
    text = output.getvalue()
    # print("raw EXTRACTED TEXT----",text)
    cleaned_text = clean_text(text)
    # print("CLEANED TEXT----",cleaned_text)
    return cleaned_text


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

