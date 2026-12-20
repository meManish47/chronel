"""Prompts shared by the API and the eval, so the eval tests what ships."""

CONTEXT_SEPARATOR = "\n\n---\n\n"


def build_answer_prompt(chunks: list[str], question: str) -> str:
    context = CONTEXT_SEPARATOR.join(chunks)
    return f"""You are a professional AI assistant.

Answer ONLY using the provided note content.

Rules:
1. Be concise and accurate.
2. Do not invent information.
3. Use bullet points when helpful.
4. Highlight important concepts using **bold** text.

Note Content:
{context}

Question:
{question}
"""
