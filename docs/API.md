---
tags:
  - REST API
  - WebSocket
  - FastAPI
  - JWT Auth
  - Endpoints
---

# REST & WebSocket API Reference

The FastAPI backend (`app/api.py`) exposes REST and WebSocket endpoints on `http://localhost:8000` (interactive Swagger UI available at `http://localhost:8000/docs`).

!!! info "Bearer & WebSocket Authentication"
    All protected REST endpoints require an `Authorization: Bearer <jwt_token>` header obtained from `/auth/login` or `/auth/signup`. The live voice WebSocket (`WS /ws/voice`) authenticates via `?token=<jwt_token>`.

!!! warning "Cascade Deletion Permanence"
    `DELETE /documents/{document_id}` and `DELETE /documents` atomically purge records from both **Neon PostgreSQL** and **Neo4j AuraDB**. Deleted chunks and orphaned graph entities cannot be recovered without re-ingesting.

---

## Endpoint Quick Reference

| Group | Method & Path | Auth | Purpose |
|-------|---------------|------|---------|
| **Health** | `GET /health` | Public | Server liveness & version check |
| **Auth** | `POST /auth/signup`, `POST /auth/login`, `GET /auth/me` | Public / JWT | Neon user registration & `HS256` JWT issuance |
| **Ingestion** | `GET /ingest/status`, `GET /ingest/progress`, `GET /ingest/preview/page/{id}/{n}`, `POST /documents/upload` | JWT | 5-step dual ingestion, 450ms telemetry & live page PNGs |
| **Observability** | `POST /logs/client`, `GET /logs/recent` | Public / JWT | Frontend error bridge & `X-Request-ID` JSONL log query |
| **Documents** | `GET /documents`, `GET /documents/{id}/preview`, `DELETE /documents/{id}` | JWT | Workspace document listing, preview & cascade delete |
| **Graph** | `GET /graph`, `GET /graph/entity/{entity_name}` | JWT | Neo4j entity topology & 1-hop neighborhood |
| **Chat & Memory** | `POST /chat`, `GET /chat/sessions`, `GET /memories`, `POST /memories` | JWT | 5-tool ADK chat, persistent sessions & memories |
| **Voice Live** | `WS /ws/voice?token=<jwt>&session_id=<uuid>` | JWT Query | Bidirectional `16kHz`→`24kHz` Gemini Live audio |
| **Settings & Evals** | `GET/POST /settings/env`, `POST /evals/generate-dataset`, `POST /evals/run` | JWT | Runtime `.env` overrides & 5-metric RAG evaluation |

---

## 1. Health Check

### `GET /health`
Returns server liveness status.

```bash
curl http://localhost:8000/health
```

**Response (`200 OK`)**:
```json
{
  "status": "ok",
  "service": "ADK Agentic RAG + Knowledge Graph API"
}
```

---

## 2. Authentication Endpoints (Neon PostgreSQL)

### `POST /auth/signup`
Creates a new user account in the Neon PostgreSQL `users` table and returns a signed `HS256` JWT Bearer token.

```bash
curl -X POST http://localhost:8000/auth/signup \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Alice Morgan",
    "email": "alice@company.com",
    "password": "securepassword123"
  }'
```

**Response (`200 OK`)**:
```json
{
  "status": "success",
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "user": {
    "user_id": "user_9f8e7d6c5b4a3210",
    "email": "alice@company.com",
    "name": "Alice Morgan",
    "created_at": "2026-11-06T18:30:00+00:00"
  }
}
```

---

### `POST /auth/login`
Authenticates an existing user by email and password against Neon PostgreSQL.

```bash
curl -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "email": "alice@company.com",
    "password": "securepassword123"
  }'
```

**Response (`200 OK`)**: Same structure as `/auth/signup`.

---

### `GET /auth/me`
Verifies the Bearer JWT token and returns the active user profile.

```bash
curl http://localhost:8000/auth/me \
  -H "Authorization: Bearer <TOKEN>"
```

---

## 3. Ingestion Pipeline & Status Endpoints

### `GET /ingest/status`
Returns database connectivity and aggregate counts across Neon PostgreSQL (`pgvector`) and Neo4j for the authenticated user.

```bash
curl http://localhost:8000/ingest/status \
  -H "Authorization: Bearer <TOKEN>"
```

**Response (`200 OK`)**:
```json
{
  "status": "ready",
  "vector_db": "Neon PostgreSQL (pgvector + FTS)",
  "vector_db_connected": true,
  "graph_db": "Neo4j Knowledge Graph",
  "graph_db_connected": true,
  "embedding_model": "gemini-embedding-001",
  "agent_model": "gemini-2.5-pro",
  "graph_extraction_model": "gemini-2.5-flash",
  "total_documents": 2,
  "total_chunks_in_db": 28,
  "total_entities_in_graph": 34,
  "total_relationships_in_graph": 41,
  "supported_file_types": [".csv", ".docx", ".htm", ".html", ".json", ".log", ".md", ".pdf", ".pptx", ".txt", ".xls", ".xlsx", ".xml"]
}
```

---

### `GET /ingest/progress`
Returns real-time step-by-step execution status (`pending`, `running`, `completed`, `error`) for each of the 5 ingestion stages for the authenticated user.

```bash
curl http://localhost:8000/ingest/progress \
  -H "Authorization: Bearer <TOKEN>"
```

---

### `POST /documents/upload`
Uploads a file and runs the 5-step dual ingestion pipeline into Neon PostgreSQL and Neo4j. Accepts optional `doc_index` and `total_docs` query parameters for multi-document batch telemetry in `GET /ingest/progress`. Automatically detects redundant uploads (`unchanged`, `duplicate_content`) and atomically replaces prior versions when an updated file with the same filename is uploaded (`updated`).

```bash
curl -X POST "http://localhost:8000/documents/upload?doc_index=1&total_docs=2" \
  -H "Authorization: Bearer <TOKEN>" \
  -F "file=@/path/to/document.pdf"
```

**Response (`200 OK`)**:
```json
{
  "success": true,
  "message": "Indexed new document 'document.pdf' into Neon PostgreSQL and Neo4j.",
  "result": {
    "document_id": "52e1a9d0-8c1a-4f3b-9b12-0192837465ab",
    "filename": "document.pdf",
    "chunks_created": 14,
    "entities_extracted": 18,
    "relationships_extracted": 22,
    "characters_extracted": 15240,
    "ingest_action": "created",
    "content_hash": "9f86d081884c7d65",
    "action_detail": "Indexed new document 'document.pdf' into Neon PostgreSQL and Neo4j."
  }
}
```

---

## 4. Document Management Endpoints

### `GET /documents`
Lists all ingested documents belonging to the authenticated user.

```bash
curl http://localhost:8000/documents \
  -H "Authorization: Bearer <TOKEN>"
```

---

### `GET /documents/{document_id}/preview` (`v2.4.1`)
Returns the reconstructed extracted text (`full_text`), ordered indexed chunks (`chunk_list`), and metadata for a specific document belonging to the authenticated user.

```bash
curl http://localhost:8000/documents/<DOCUMENT_ID>/preview \
  -H "Authorization: Bearer <TOKEN>"
```

**Response (`200 OK`)**:
```json
{
  "success": true,
  "document": {
    "document_id": "52e1a9d0-8c1a-4f3b-9b12-0192837465ab",
    "filename": "document.pdf",
    "chunks": 3,
    "entities": 18,
    "relationships": 22,
    "characters": 3420,
    "created_at": "2026-11-13T11:54:00+00:00",
    "full_text": "...",
    "chunk_list": [
      { "chunk_index": 0, "content": "...", "char_count": 1140 }
    ]
  }
}
```

---

### `DELETE /documents/{document_id}`
Cascade-deletes a document and all of its chunks from Neon PostgreSQL and removes its relationships, document node, and orphaned entities from Neo4j.

```bash
curl -X DELETE http://localhost:8000/documents/52e1a9d0-8c1a-4f3b-9b12-0192837465ab \
  -H "Authorization: Bearer <TOKEN>"
```

---

### `DELETE /documents`
Bulk-deletes **all** documents, vector chunks, and Neo4j Knowledge Graph entities/relationships belonging to the authenticated user (`v2.3.3`).

```bash
curl -X DELETE http://localhost:8000/documents \
  -H "Authorization: Bearer <TOKEN>"
```

**Response (`200 OK`)**:
```json
{
  "success": true,
  "deleted_documents": 3,
  "deleted_chunks": 13,
  "deleted_entities": 119,
  "deleted_relationships": 116
}
```

---

## 5. Knowledge Graph Endpoints (Neo4j)

### `GET /graph`
Returns the user's Neo4j knowledge graph (`nodes`, `edges`, and `stats`) for visualization in the **Knowledge Graph** tab.

```bash
curl "http://localhost:8000/graph?limit=150" \
  -H "Authorization: Bearer <TOKEN>"
```

---

### `GET /graph/entity/{entity_name}`
Returns the 1-hop incoming and outgoing relationships for a specific entity in Neo4j.

```bash
curl "http://localhost:8000/graph/entity/PostgreSQL?depth=1" \
  -H "Authorization: Bearer <TOKEN>"
```

---

## 6. Agentic Chat & Persistent Session Endpoints

### `POST /chat`
Sends a question to the Google ADK `LlmAgent` equipped with `hybrid_search`, `vector_search`, `graph_search`, `get_entity_relationships`, and `load_memory` (long-term user memory). Conversations are persisted in Neon PostgreSQL (`chat_sessions` & `chat_events`), and durable user preferences/facts are distilled asynchronously into `user_memories`.

```bash
curl -X POST http://localhost:8000/chat \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "How are entities extracted and connected across my documents?",
    "session_id": "session_demo_1"
  }'
```

**Response (`200 OK`)**:
```json
{
  "answer": "Entities are extracted using Gemini Structured Outputs and stored in Neo4j...",
  "session_id": "session_demo_1",
  "tools_used": ["hybrid_search", "graph_search"]
}
```

### `GET /chat/sessions`
Lists persistent chat sessions belonging to the authenticated user (`session_id`, `title`, `last_update_time`, `created_at`, `message_count`).

### `GET /chat/sessions/{session_id}/messages`
Returns ordered user and assistant turns (including `tools` used) for a persisted chat session.

### `DELETE /chat/sessions/{session_id}`
Deletes a persisted chat session and all of its stored events.

---

## 7. Environment & Connection Settings Endpoints (`v2.3.0`)

### `GET /settings/env`
Returns all 12 connection environment variables, their active source (`"default"` vs. `"custom"`), masked default fallback previews, documentation deep-link URLs (`doc_url`), and live connection statuses (`gemini`, `postgres`, `neo4j`).

```bash
curl http://localhost:8000/settings/env
```

---

### `POST /settings/env`
Updates connection environment variables at runtime (and optionally persists non-empty values to `.env` when `persist_to_env: true`). Any variable omitted or submitted as an empty string (`""`) automatically falls back to its default value and reloads database/LLM clients.

```bash
curl -X POST http://localhost:8000/settings/env \
  -H "Content-Type: application/json" \
  -d '{
    "values": {
      "AGENT_MODEL": "gemini-2.5-pro",
      "TOP_K": "8"
    },
    "persist_to_env": false
  }'
```

---

### `POST /settings/env/reset`
Clears all runtime overrides and restores every environment variable to its default `.env` / built-in system value.

```bash
curl -X POST http://localhost:8000/settings/env/reset
```

---

## 8. RAG Evaluation & LangSmith Endpoints (`v2.4.0`)

All evaluation endpoints require a valid `Authorization: Bearer <token>` header.

### `POST /evals/generate-dataset`
Synthesizes a Golden Dataset of grounded Q&A test cases from the authenticated user's indexed Neon `pgvector` chunks and Neo4j Knowledge Graph triples using **Gemini 2.5 Flash**.

```bash
curl -X POST http://localhost:8000/evals/generate-dataset \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"num_questions": 5}'
```

### `POST /evals/run`
Executes the Google ADK Agent on each test case, scores responses across 5 metrics (`faithfulness`, `context_relevance`, `answer_correctness`, `tool_routing`, `citation_compliance`) using **Gemini 2.5 Flash**, and syncs datasets/experiments to **LangSmith** when configured.

### `GET /evals/runs`
Returns LangSmith connection status (`langsmith_configured`, `tracing_enabled`, `project`) and recent evaluation runs for the authenticated user.

---

## 9. Long-Term Memory & Raw Preview Endpoints (`v2.5.0`)

### `GET /memories`
Lists all long-term semantic memories (`memory_id`, `memory_type`, `content`, `session_id`, `created_at`) stored in Neon PostgreSQL (`user_memories`) for the authenticated user.

### `POST /memories`
Manually saves a persistent user preference, fact, or summary memory and embeds it with `gemini-embedding-001` (`768`-dim).

```bash
curl -X POST http://localhost:8000/memories \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "content": "Always summarize technical metrics in concise bullet points.",
    "memory_type": "preference"
  }'
```

### `DELETE /memories/{memory_id}` & `DELETE /memories`
Deletes a single memory by ID or clears all long-term memories for the authenticated user.

### `POST /documents/preview-raw`
Extracts fast, zero-LLM raw preview text (headings, paragraphs, and Markdown tables) for queued `.docx`, `.xlsx`/`.xls`, `.pptx`, or `.pdf` files before ingestion.

---

## 10. Conversational Voice WebSocket (`v2.6.0`)

### `WS /ws/voice?token=<jwt>&session_id=<uuid>`
Establishes a real-time bidirectional Gemini Live audio session (`gemini-3.1-flash-live-preview`) via Google ADK `Runner.run_live` (`StreamingMode.BIDI`) with full RAG, Knowledge Graph, Persistent Session, and Long-Term Memory parity.

- **Authentication**: Validated via `token` query parameter (`decode_access_token`) with `user_id` scoped to the user's `email`.
- **Client -> Server**:
  - **Binary frames**: Raw 16 kHz mono Int16 PCM microphone audio chunks.
  - **JSON text frames**: `{"type": "text", "text": "..."}` or `{"type": "close"}`.
- **Server -> Client**:
  - **Binary frames**: Raw 24 kHz mono Int16 PCM synthesized agent audio.
  - **JSON text frames**: `ready`, `input_transcript`, `output_transcript`, `tool_call`, `interrupted` (barge-in), `turn_complete`, and `error`.
