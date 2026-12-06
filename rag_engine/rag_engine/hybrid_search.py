from typing import Any, Iterable

def _key(item: dict[str, Any]) -> str:
    return str(item.get("chunk_id") or item.get("id") or
               f"{item.get('document_id')}:{item.get('page')}:{item.get('text', '')[:80]}")

def hybrid_search(vector_results: Iterable[dict[str, Any]],
                  keyword_results: Iterable[dict[str, Any]], *,
                  rrf_k: int = 60, vector_weight: float = 1.0,
                  keyword_weight: float = 1.0, limit: int = 5) -> list[dict[str, Any]]:
    """Fuse vector and PostgreSQL full-text ranked lists using Reciprocal Rank Fusion."""
    if rrf_k <= 0 or limit <= 0:
        raise ValueError("rrf_k and limit must be positive")
    scores, merged = {}, {}
    for weight, results in ((vector_weight, vector_results), (keyword_weight, keyword_results)):
        for rank, item in enumerate(results, start=1):
            key = _key(item)
            scores[key] = scores.get(key, 0.0) + weight / (rrf_k + rank)
            merged.setdefault(key, dict(item))
    ranked = sorted(merged, key=lambda key: scores[key], reverse=True)
    output = []
    for key in ranked[:limit]:
        row = merged[key]
        row["rrf_score"] = scores[key]
        output.append(row)
    return output

def build_grounded_prompt(question: str, passages: list[dict[str, Any]]) -> str:
    """Build a strict context-only prompt. Page metadata must come from stored chunks."""
    if not passages:
        return ("You are a document Q&A assistant. No relevant passages were retrieved. "
                "Tell the user the answer was not found in the selected documents. "
                "Do not use outside knowledge.")
    context = "\n\n".join(
        f"[Source {i} | document_id={p.get('document_id')} | "
        f"filename={p.get('filename', 'Document')} | page={p.get('page', 'unknown')}]\n"
        f"{p.get('text', '')}" for i, p in enumerate(passages, start=1))
    return ("You are an evidence-grounded document assistant. Answer using ONLY the source "
            "passages below. If the answer is absent, say you could not find it in the selected "
            "documents. Do not invent facts, page numbers, quotations or sources. Cite factual "
            "claims as [filename, page N].\\n\\nQUESTION:\\n" + question +
            "\n\nSOURCE PASSAGES:\n" + context + "\n\nANSWER:")
