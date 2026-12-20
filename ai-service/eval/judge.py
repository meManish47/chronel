"""LLM judge: faithfulness (claim by claim), refusals and correctness.

Faithfulness follows Ragas: split the answer into atomic claims, check each
against the retrieved context, score = supported / total. The judge is a
different model family from the generator to avoid self-preference bias.
"""
import json
import re

JUDGE_PROMPT = """You are a strict evaluator for a question-answering system that must answer ONLY from the given context.

CONTEXT:
<<<
{context}
>>>

QUESTION: {question}

REFERENCE ANSWER (written by a human; "Not stated" means the context cannot answer it): {reference}

ANSWER TO EVALUATE:
<<<
{answer}
>>>

Do three things:
1. Split the ANSWER into short, atomic factual claims. Skip formatting, greetings, and statements that information is missing.
2. For each claim, set "supported" to true ONLY if the CONTEXT states it or it follows directly from the CONTEXT. Background knowledge does not count, even if true.
3. Set "refused" to true if the ANSWER says the context does not contain the answer or declines to answer the question. Set "correctness" by comparing with the REFERENCE ANSWER: "correct", "partial", "incorrect", or "n/a" if the reference says it is not stated.

Return ONLY a JSON object:
{{"claims": [{{"text": "...", "supported": true}}], "refused": false, "correctness": "correct"}}"""

CORRECTNESS = {"correct", "partial", "incorrect", "n/a"}


def build_judge_messages(context: str, question: str, reference: str, answer: str) -> list[dict]:
    return [{"role": "user", "content": JUDGE_PROMPT.format(
        context=context, question=question, reference=reference, answer=answer)}]


def parse_verdict(text: str) -> dict:
    """Pull the JSON object out of the judge's reply and validate it."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text)  # reasoning models
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("judge returned no JSON object")
    v = json.loads(text[start:end + 1])
    claims = v.get("claims")
    if not isinstance(claims, list) or not all(
            isinstance(c, dict) and isinstance(c.get("supported"), bool) for c in claims):
        raise ValueError("judge returned malformed claims")
    if not isinstance(v.get("refused"), bool) or v.get("correctness") not in CORRECTNESS:
        raise ValueError("judge returned malformed refused/correctness")
    return {"claims": [{"text": str(c.get("text", "")), "supported": c["supported"]}
                       for c in claims],
            "refused": v["refused"], "correctness": v["correctness"]}


def score_verdict(verdict: dict, answerable: bool) -> dict:
    claims = verdict["claims"]
    supported = sum(c["supported"] for c in claims)
    return {
        # None when the answer makes no claims (e.g. a clean refusal)
        "faithfulness": supported / len(claims) if claims else None,
        "n_claims": len(claims),
        "unsupported_claims": [c["text"] for c in claims if not c["supported"]],
        "refused": verdict["refused"],
        "correctness": verdict["correctness"],
        # unanswerable: refusing is right; answerable: refusing is a miss
        "refusal_ok": verdict["refused"] != answerable,
    }
