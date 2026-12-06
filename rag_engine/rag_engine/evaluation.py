from collections.abc import Iterable, Sequence

def hit_rate_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int = 5) -> float:
    relevant = set(relevant_ids)
    return float(bool(relevant) and any(x in relevant for x in retrieved_ids[:k]))

def reciprocal_rank(retrieved_ids: Sequence[str], relevant_ids: Iterable[str]) -> float:
    relevant = set(relevant_ids)
    for rank, item in enumerate(retrieved_ids, start=1):
        if item in relevant:
            return 1.0 / rank
    return 0.0

def mean_reciprocal_rank(result_lists: Sequence[Sequence[str]],
                         relevant_lists: Sequence[Iterable[str]]) -> float:
    if len(result_lists) != len(relevant_lists):
        raise ValueError("Each query needs one relevant-id list")
    if not result_lists:
        return 0.0
    return sum(reciprocal_rank(r, rel) for r, rel in zip(result_lists, relevant_lists)) / len(result_lists)
