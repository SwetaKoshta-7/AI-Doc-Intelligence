# API Contract – Frontend/RAG ↔ Backend

Proposed local base URL: `http://localhost:8000`. Agree on these shapes together before wiring the frontend.

## Authentication (required before workspace routes)

The React app expects cookie-based authentication:

- `POST /api/auth/register` request: `{"full_name":"Alex User","email":"alex@example.com","password":"at-least-8-characters"}`
- `POST /api/auth/login` request: `{"email":"alex@example.com","password":"..."}`
- `GET /api/auth/me` returns `{"user":{"id":"user_1","full_name":"Alex User","email":"alex@example.com"}}`
- `POST /api/auth/logout` clears the server session/cookie.

Login and registration should return the same `user` object shape, for example:

```json
{"user":{"id":"user_1","full_name":"Alex User","email":"alex@example.com"}}
```

Set an HttpOnly, Secure (in production), SameSite cookie on successful login/register. The backend must validate passwords, hash stored passwords (for example with Argon2 or bcrypt), and never return password hashes. Configure CORS for the exact Vite frontend origin and allow credentials. The frontend uses Axios `withCredentials: true`.

The frontend currently defaults to `VITE_USE_MOCK_DATA=true` for a local UI preview. In that mode sign-up/login are simulated in the browser only and do NOT create real accounts. When Sweta's auth routes are ready, set `VITE_USE_MOCK_DATA=false` in `frontend/.env` and restart Vite.

## Upload
`POST /api/documents/upload` as multipart form field `file`.
```json
{"id":"doc_123","filename":"report.pdf","status":"queued","message":"Document queued"}
```
The backend validates/stores the file and starts the Celery extraction/OCR/chunking/embedding task.

## List documents
`GET /api/documents`
```json
{"documents":[{"id":"doc_123","filename":"report.pdf","status":"ready","page_count":12,"created_at":"2026-12-03T10:00:00Z"}]}
```
Statuses: queued, processing, ready, failed.

## Chat
`POST /api/chat`
```json
{"question":"What are the objectives?","document_ids":["doc_123"]}
```
Response:
```json
{"answer":"The objectives are ... [report.pdf, page 2].","not_found":false,"citations":[{"document_id":"doc_123","filename":"report.pdf","page":2,"chunk_id":"chunk_456","snippet":"The objectives are ..."}]}
```
The backend should check workspace permissions, query pgvector and PostgreSQL full-text search, call the RRF ranking utility, build the grounded prompt, call the configured LLM and return source citations from retrieved chunk metadata. If evidence is missing, return `not_found: true`; never fabricate citations.

## History and processing status
`GET /api/conversations` returns `{"conversations":[{"id":"c1","title":"Objectives","first_question":"What are the objectives?","updated_at":"..."}]}`.
Optional `GET /api/documents/{document_id}` returns status, progress, page_count and error.

## Security
Derive user/workspace from the authenticated session. Verify workspace membership server-side. Never trust a browser-supplied workspace ID. Filter every document/chunk query by authorized workspace. Keep secrets in backend environment variables, never in React. Protect mutating cookie-authenticated routes against CSRF and enforce sensible password and rate-limit policies.
