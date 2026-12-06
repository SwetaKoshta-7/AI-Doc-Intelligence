from rag_engine.hybrid_search import hybrid_search, build_grounded_prompt
from rag_engine.evaluation import hit_rate_at_k, reciprocal_rank, mean_reciprocal_rank

def c(cid, page, text):
    return {"chunk_id":cid,"document_id":"doc-1","page":page,"text":text}

def test_rrf_combines_and_deduplicates():
    result=hybrid_search([c("a",1,"a"),c("b",2,"b")],[c("b",2,"b"),c("c",3,"c")],limit=3)
    assert len(result)==3 and result[0]["chunk_id"]=="b"

def test_prompt_contains_page_and_grounding_rules():
    prompt=build_grounded_prompt("What?",[c("a",7,"Answer passage")])
    assert "ONLY" in prompt and "page=7" in prompt and "Do not invent" in prompt

def test_empty_context():
    assert "not found" in build_grounded_prompt("What?",[])

def test_metrics():
    assert hit_rate_at_k(["x","b"],{"b"},2)==1.0
    assert reciprocal_rank(["x","b"],{"b"})==0.5
    assert mean_reciprocal_rank([["x","b"],["a"]],[{"b"},{"z"}])==0.25
