# Team 7 – AI Document Intelligence Platform

**Project:** AI Document Intelligence Platform (Chat with PDFs)

A document intelligence platform designed to let users upload PDF documents, process their contents, and interact with them through intelligent document search and chat.

## Team Responsibilities

| Team Member | Responsibilities |
|---|---|
| Soniya | React frontend, RAG engine, hybrid search and evaluation |
| Sweta | Backend APIs, authentication, Celery processing, OCR and multi-tenancy |

The project is organized into separate modules to maintain clear ownership and simplify integration.

## Project Structure

```text
team7-ai-document-intelligence/
├── frontend/       # Soniya: React UI
├── rag_engine/     # Soniya: RAG, hybrid search and evaluation
├── backend/        # Sweta: Backend APIs, authentication, Celery, OCR and database
└── docs/           # API contract and integration guide
```

## Frontend Setup

**Requirements:** Node.js 20+

```bash
cd frontend
npm install
```

Create `frontend/.env`:

```env
VITE_API_BASE_URL=http://localhost:8000
VITE_USE_MOCK_DATA=true
```

Start the frontend:

```bash
npm run dev
```

Mock mode allows the interface to be previewed without connecting to the backend. Set `VITE_USE_MOCK_DATA=false` after the required backend endpoints are implemented and integrated.

## Backend – Sweta

**Technology stack:**
- Python 3.12
- FastAPI
- PostgreSQL with pgvector
- SQLAlchemy
- Alembic
- Redis
- Docker Compose
- Argon2id password hashing

### Implemented so far

**1. Backend Foundation**
- FastAPI application setup.
- PostgreSQL and pgvector integration.
- Redis service setup using Docker Compose.
- SQLAlchemy database configuration.
- Alembic database migrations.
- Health and readiness endpoints.

**2. Authentication and Security**
- User registration API: `POST /api/auth/register`
- User login API: `POST /api/auth/login`
- Secure password hashing using Argon2id.
- Database-backed session management foundations.
- Secure, HTTP-only session cookies.
- Session token hashing before database storage.
- Origin/Referer validation.
- CORS configuration and centralized error handling.
- No-store response headers for authentication endpoints.

**Testing status:** 279 tests passed, with no failures, at the completion of the registration and login module.

### Pending backend modules

- Current-user endpoint: `GET /api/auth/me`
- Logout endpoint: `POST /api/auth/logout`
- Login attempt protection and account lockout.
- Celery task processing pipeline.
- OCR and document text extraction.
- Multi-tenancy and workspace-level data isolation.
- Remaining backend and frontend integration.

## Backend Setup

Open a terminal in the `backend` directory.

Start PostgreSQL and Redis:

```bash
docker compose up -d
```

Create and activate the Python virtual environment:

```bash
python -m venv .venv
.venv\Scripts\activate
```

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Configure the local environment using `backend/.env.example` as a reference. Create `backend/.env` with your local configuration.

Apply database migrations:

```bash
python -m alembic upgrade head
```

Run backend tests:

```bash
python -m pytest -v
```

Start the backend server:

```bash
python -m uvicorn app.main:app --reload --port 8000
```

Backend API documentation is available at:

```text
http://localhost:8000/docs
```

## RAG Utility Tests

```bash
cd rag_engine
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
```

## Authentication Integration

The frontend includes login, registration and logout screens.

For a UI-only preview, keep:

```env
VITE_USE_MOCK_DATA=true
```

Mock mode allows users to create a demo account without creating an actual backend account.

The backend currently supports real user registration and login through:

- `POST /api/auth/register`
- `POST /api/auth/login`

The following endpoints are still pending:

- `GET /api/auth/me`
- `POST /api/auth/logout`

Switch to real API integration only after the required endpoints are implemented and the frontend integration has been verified:

```env
VITE_USE_MOCK_DATA=false
```

Restart the Vite development server after changing the environment variable.

## Security Guidelines

- Never commit `.env` files.
- Do not expose database passwords, secret keys or API credentials.
- Do not commit uploaded private documents or sensitive user data.
- Use `.env.example` to document required environment variables without exposing actual secrets.

## Development and Integration

Each team member should work within their assigned module and coordinate API contracts before integrating components.

The `docs/` directory contains the API contract and integration documentation shared between the frontend, backend and RAG modules.y