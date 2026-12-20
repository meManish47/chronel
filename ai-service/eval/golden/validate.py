"""Check the golden set: schema, unique ids, and that every evidence quote
really appears in the text our pipeline extracts from the PDF.

Run from ai-service/:  python eval/golden/validate.py
Exit code 0 means the set is valid.
"""
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from services.pdf_service import extract_text_from_pdf_bytes  # noqa: E402

HERE = Path(__file__).parent
PDF_DIR = HERE.parent / "corpus" / "pdf"
TYPES = {"lookup", "multi", "table", "unanswerable"}
REVIEW = {"draft", "approved"}
FIELDS = {"id", "doc", "type", "question", "reference_answer", "evidence", "notes", "review"}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def load_questions(path: Path = HERE / "questions.jsonl") -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@lru_cache(maxsize=None)
def doc_texts(doc: str) -> tuple[str, ...]:
    """Normalized text in both cleaning modes, so gold works for either."""
    pdf = (PDF_DIR / f"{doc}.pdf").read_bytes()
    return tuple(normalize(extract_text_from_pdf_bytes(pdf, mode)) for mode in (True, False))


def validate(questions: list[dict]) -> list[str]:
    errors, seen = [], set()
    for q in questions:
        qid = q.get("id", "?")
        if set(q) != FIELDS:
            errors.append(f"{qid}: fields {sorted(set(q) ^ FIELDS)} missing or unexpected")
            continue
        if qid in seen:
            errors.append(f"{qid}: duplicate id")
        seen.add(qid)
        if q["type"] not in TYPES:
            errors.append(f"{qid}: bad type {q['type']!r}")
        if q["review"] not in REVIEW:
            errors.append(f"{qid}: bad review status {q['review']!r}")
        if not (PDF_DIR / f"{q['doc']}.pdf").exists():
            errors.append(f"{qid}: unknown doc {q['doc']!r}")
            continue
        if (q["type"] == "unanswerable") != (not q["evidence"]):
            errors.append(f"{qid}: unanswerable questions, and only they, have no evidence")
        texts = doc_texts(q["doc"])
        for quote in q["evidence"]:
            if not all(normalize(quote) in t for t in texts):
                errors.append(f"{qid}: evidence not found in {q['doc']}: {quote[:70]!r}")
    return errors


if __name__ == "__main__":
    questions = load_questions()
    errors = validate(questions)
    for e in errors:
        print("ERROR", e)
    print(f"{len(questions)} questions, {len(errors)} errors")
    sys.exit(1 if errors else 0)
