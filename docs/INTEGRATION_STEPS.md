# Soniya + Sweta integration plan

| Component | Owner |
|---|---|
| React UI, document library, chat, animations | Soniya |
| RAG prompt, hybrid RRF ranking, evaluation | Soniya |
| API, authentication and workspace isolation | Sweta |
| File validation/storage, Celery, Redis, OCR | Sweta |
| PostgreSQL schema, pgvector and full-text indexes | Sweta (agree chunk metadata with Soniya) |
| Integration and end-to-end tests | Both |

## Shared chunk fields
Each indexed chunk should include `chunk_id`, `document_id`, `workspace_id`, `page`, `text`, `embedding`, and ideally `filename`. The original PDF page number must be preserved through extraction and chunking.

## Connect the RAG code
Sweta imports Soniya's utilities in the backend chat route:
```python
from rag_engine.hybrid_search import hybrid_search, build_grounded_prompt

# Both lists are already ranked best-first by their database queries.
passages = hybrid_search(vector_results, keyword_results, limit=5)
prompt = build_grounded_prompt(question, passages)
# Send prompt to the configured LLM and return answer + citations.
```

## Integration order
1. Create one GitHub repository for Team 7.
2. Add Soniya's `frontend/`, `rag_engine/`, and `docs/` folders.
3. Sweta creates a separate `backend/` folder; do not mix backend files into React `src/`.
4. Agree on chunk metadata and the API response contract.
5. Sweta completes upload → Celery → text extraction/OCR → chunking/embeddings → database.
6. Soniya connects upload and document listing endpoints.
7. Sweta calls Soniya's RRF/prompt utilities from `POST /api/chat`.
8. Soniya connects the chat endpoint and citation display.
9. Test one text PDF and one scanned PDF; verify exact page citations.
10. Build 30–50 labelled questions and compare vector-only vs hybrid retrieval.

## Git workflow
Use `main`, `soniya-frontend-rag`, and `sweta-backend-ocr` branches. Merge changes with pull requests and avoid editing the same file simultaneously.
