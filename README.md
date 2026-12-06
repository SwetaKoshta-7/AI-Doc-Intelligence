# Team 7 – Soniya Module

Project: **AI Document Intelligence Platform (Chat with PDFs)**

Soniya owns the React frontend, RAG/hybrid search and evaluation. Sweta owns backend APIs, Celery processing, OCR and multi-tenancy. This folder keeps those responsibilities separate and defines the integration contract.

## Run the frontend
Requirements: Node.js 20+.

```bash
cd frontend
npm install
```

Create `frontend/.env`:
```env
VITE_API_BASE_URL=http://localhost:8000
VITE_USE_MOCK_DATA=true
```
Then run `npm run dev`. Mock mode lets you preview the interface before Sweta's backend is ready. Set `VITE_USE_MOCK_DATA=false` after API integration.

## Run RAG utility tests
```bash
cd rag_engine
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
pytest
```

## Suggested shared repository
```text
team7-ai-document-intelligence/
├── frontend/       # Soniya: React UI
├── rag_engine/     # Soniya: RAG, hybrid search, evaluation
├── backend/        # Sweta: API, auth, Celery, OCR, database
└── docs/           # API contract and integration guide
```
Do not commit `.env`, passwords, API keys or uploaded private documents.

## Login / signup / logout
The frontend now includes login, registration and logout screens. For a UI-only preview, keep `VITE_USE_MOCK_DATA=true`: create a demo account with any email and a password of at least 8 characters. This does not create a real account. For real user accounts, Sweta must implement the `/api/auth/register`, `/api/auth/login`, `/api/auth/me` and `/api/auth/logout` endpoints in `docs/API_CONTRACT.md`; then set `VITE_USE_MOCK_DATA=false` in `frontend/.env` and restart Vite.
