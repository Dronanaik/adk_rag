---
tags:
  - Release Notes
  - v2.7.0
  - v2.6.0
  - v2.5.0
  - Voice Agent
  - Changelog
---

# Release Notes — `v2.7.0`

**Release Title:** Dual-Pane Live Extraction Showcase & Full-Stack Structured Logging (`v2.7.0`)  
**Tag:** `v2.7.0`  
**Previous Tag:** `v2.6.0`

!!! info "Release Summary"
    Real-time **Dual-Pane Document Extraction Showcase** (synchronized document bounding-box highlights + live extracted page text) paired with **full-stack structured JSONL logging** and `X-Request-ID` correlation.

## Release History Overview

| Version | Release Focus | Key Capabilities |
|---------|--------------|------------------|
| **`v2.7.0`** | **Live Extraction Showcase & Logging** | Dual-Pane `ExtractionShowcase`, `GET /ingest/preview/page/{id}/{n}`, `app/logging_config.py`, `GET /logs/recent` |
| **`v2.6.0`** | **Conversational Voice Agent** | `WS /ws/voice`, `gemini-3.1-flash-live-preview` (`Aoede`), Big Speaker Orb, async RAG/Graph tools |
| **`v2.5.0`** | **Persistent History & Memory** | `NeonSessionService`, `NeonMemoryService`, History & Memory drawer, raw pre-upload preview |
| **`v2.4.0`** | **RAG Eval & LangSmith** | Synthetic golden dataset generator & 5-metric Gemini 2.5 Flash LLM-as-a-Judge |
| **`v2.3.0`** | **In-App Settings & Bulk Delete** | Minimalist runtime `.env` editor with `ⓘ` docs links & type-to-confirm bulk deletion |
| **`v2.0.0`** | **Bioluminescent Platform Launch** | Neon `pgvector` HNSW + GIN hybrid search, Neo4j Knowledge Graph, 5-step dual ingestion |

---

## What's New in `v2.7.0`

### 1. Dual-Pane Real-Time Extraction Showcase (`ExtractionShowcase.jsx`, `app/parsers.py`, `app/ingest.py`)
- **Two-Stage Page Streaming**: During Step 1, `extract_from_pdf(..., on_page_update=...)` streams `144 DPI` PyMuPDF page PNGs and normalized `[0..1]` bounding boxes (`text`, `table`, `image`) page-by-page before refining each page's Markdown once Docling and Gemini Vision complete. Non-PDF formats stream as virtual pages.
- **Authenticated Page Image Endpoint (`app/api.py`)**: Added `GET /ingest/preview/page/{document_id}/{page_num}` scoped to the owning JWT user.
- **Synchronized Two-Pane Inspector (`IngestionTab.jsx`)**:
  - **Left Pane (`Document Highlight`)**: Renders the page image with color-coded SVG bounding-box overlays, animated live scan beam, and clickable regions.
  - **Right Pane (`Extracted Page Text`)**: Streams the extracted page text/Markdown with character/region counts, `Prev / Next` controls, `Auto-follow`, `Copy`, and click-to-highlight sync.

![Dual-Pane Live Extraction Showcase](assets/screenshots/04-ingestion-dual-pane-live-v270.png)

### 2. Full-Stack Structured JSONL Logging & Diagnostics (`app/logging_config.py`, `frontend/src/utils/logger.js`)
- **Correlated Rotating JSONL Logs**: `logs/app.jsonl` and `logs/errors.jsonl` capture every HTTP request (`X-Request-ID`, `duration_ms`), ADK tool call, Voice WebSocket lifecycle, and ingestion run with automatic secret redaction.
- **Frontend Error Bridge**: Global `window.onerror` / `unhandledrejection`, `apiFetch` HTTP/network failures, and `useVoiceAgent` WebSocket/mic errors report to `POST /logs/client` and are queryable via `GET /logs/recent`.

---

# Release Notes — `v2.6.0`

## What's New in `v2.6.0`

### 1. Real-Time Conversational Voice Agent (`WS /ws/voice`)
- **Google ADK Live Bidirectional Audio (`app/voice.py`, `app/api.py`)**: Added `@app.websocket("/ws/voice")` powered by `Runner.run_live`, `LiveRequestQueue`, and `StreamingMode.BIDI` using `gemini-3.1-flash-live-preview` (`VOICE_MODEL`) and `Aoede` (`VOICE_NAME`), with server-side VAD (`AutomaticActivityDetection(silence_duration_ms=450)`) and instant barge-in interruption.
- **Full RAG, Knowledge Graph, Session & Memory Parity (`app/agent.py`)**: Converted `vector_search`, `hybrid_search`, `graph_search`, and `get_entity_relationships` to non-blocking `async def` tools (`asyncio.to_thread`) so Neon pgvector and Neo4j queries run concurrently without stalling live audio, scoped by JWT `email` `user_id` and persisted in `NeonSessionService` + `NeonMemoryService`.
- **Exception-Safe LangSmith Tracing (`app/tracing.py`)**: Fixed `ls_trace` context-manager exception propagation so transient DB/network errors return clean tool error payloads without crashing live streams.

### 2. Big Audio-Reactive Round Speaker Orb UI
- **Low-Latency `AudioWorklet` Pipeline (`frontend/public/pcm-processor.js`, `frontend/src/hooks/useVoiceAgent.js`)**: Streams 16 kHz Int16 PCM microphone audio and plays 24 kHz PCM agent speech with instant ring-buffer flush on barge-in and whitespace-normalized live captions.
- **Big Round Speaker Orb (`frontend/src/components/VoiceOverlay.jsx`, `ChatTab.jsx`)**: Added a **Voice** toggle inside `ChatTab` launching an audio-reactive glowing orb with concentric shockwave rings that dynamically expand with live voice energy, alongside **Mute/Unmute**, **Interrupt**, **End Call**, and **Text Chat** switching on the same persisted session.

---

## Previous Release: `v2.5.0`

### 1. Persistent Chat Sessions & History Sidebar (`NeonSessionService`)
- **Neon PostgreSQL Session Persistence (`app/memory_store.py`, `app/database.py`)**: Replaced ADK's `InMemorySessionService` with `NeonSessionService(BaseSessionService)` backed by `chat_sessions` and `chat_events` tables, preserving conversation history, tool calls, and auto-derived titles across server restarts and reloads.
- **Session REST API (`app/api.py`)**: Added `GET /chat/sessions`, `GET /chat/sessions/{session_id}/messages`, and `DELETE /chat/sessions/{session_id}` strictly scoped by `user_id`.
- **Chat History Sidebar (`frontend/src/components/ChatTab.jsx`)**: Added a collapsible **History** sidebar to browse, resume, create, or delete persisted conversations.

### 2. Long-Term Semantic User Memory (`NeonMemoryService` + `load_memory`)
- **Neon `pgvector` Memory Store (`user_memories` table)**: Implemented `NeonMemoryService(BaseMemoryService)` with `gemini-embedding-001` (`768`-dim) HNSW + GIN full-text search and `gemini-2.5-flash` background distillation with cosine deduplication (`>= 0.88`).
- **ADK `load_memory` Tool (`app/agent.py`)**: Equipped `root_agent` with ADK's `load_memory` tool alongside `hybrid_search`, `vector_search`, `graph_search`, and `get_entity_relationships`.
- **Memory Manager UI & REST API**: Added `GET /memories`, `POST /memories`, `DELETE /memories/{memory_id}`, and `DELETE /memories` plus an interactive **Long-Term Semantic Memory Modal** in `ChatTab.jsx` to inspect, add, or forget memories.

### 3. `.docx` & Office Raw File Preview in Upload Tab (`v2.5.0`)
- **`POST /documents/preview-raw` (`app/parsers.py`, `app/api.py`)**: Added fast, zero-LLM `extract_preview_text` extraction so queued `.docx`, `.xlsx`/`.xls`, `.pptx`, and `.pdf` files render their real headings, paragraphs, tables, sheets, and slides in `UploadTab.jsx` before ingestion.

---

## Previous Release: `v2.4.1`

### 1. Uploaded Document Preview Endpoint (`app/rag_store.py`, `app/api.py`)
- **`GET /documents/{document_id}/preview`**: Added a multi-tenant, JWT-authenticated endpoint backed by `get_document_preview(user_id, document_id)` in `app/rag_store.py`.
- Returns document metadata (`filename`, `chunks`, `entities`, `relationships`, `characters`, `created_at`), reconstructed `full_text`, and the ordered `chunk_list` (`chunk_index`, `content`, `char_count`) strictly scoped to the authenticated `user_id`.

### 2. Document Preview Modals in Both Upload & Documents Tabs (`frontend/src/components/`)
- **Raw File Preview in Upload Tab (`UploadTab.jsx`)**:
  - Added a **Preview** button (`#upload-preview-<idx>`) and clickable filename on every queued file before ingestion.
  - Opens a client-side **Raw File Preview Modal** (`#raw-file-preview-modal`) supporting instant raw text rendering + **Copy Raw** (`.txt`, `.md`, `.csv`, `.json`, `.xml`, `.html`, `.htm`, `.log`), embedded PDF viewing via `URL.createObjectURL` (`.pdf`), and metadata notices for binary Office formats (`.docx`, `.xlsx`, `.pptx`).
- **Indexed Document Preview in Documents Tab (`DocumentsTab.jsx`, `frontend/src/api.js`)**:
  - Added a **Preview** button (`#preview-<document_id>`) next to **Delete** on every document card in the **Documents** tab (and made each document filename clickable to open the preview).
  - Interactive **Document Preview Modal (`#document-preview-modal`)** lets you toggle between **Extracted Text** (`full_text`) and **Indexed Chunks (`N`)** (`chunk_list`) with per-chunk character counts and one-click **Copy Text**.

### 3. Documentation & Full E2E Demo Refresh
- Updated `docs/API.md`, `docs/FRONTEND.md`, and `docs/USER_GUIDE.md` with `GET /documents/{document_id}/preview` and the Document Preview modal walkthrough.
- Re-recorded the full end-to-end demo video (`docs/adk_rag.mp4`), GIF (`docs/assets/adk_rag_demo.gif`), and screenshot suite including `08c-documents-preview-modal.png`.

---

# Release Notes — `v2.4.0`

**Release Title:** RAG Evaluation & Observability with LangSmith and Gemini 2.5 Flash LLM-as-a-Judge (`v2.4.0`)  
**Tag:** `v2.4.0`  
**Previous Tag:** `v2.3.3`

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## What's New in `v2.4.0`

### 1. LangSmith Observability & Tracing (`app/tracing.py`, `app/agent.py`, `app/api.py`, `app/config.py`)
- **Zero-Overhead Opt-In Tracing**: Added `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, and `LANGSMITH_ENDPOINT` to runtime configuration and `.env.example`.
- **End-to-End Trace Spans**: Wrapped `/chat` in `ls_trace(..., run_type="chain")` and instrumented `vector_search`, `hybrid_search`, `graph_search`, and `get_entity_relationships` with `ls_trace(..., run_type="retriever")` without altering Google ADK tool signatures.

### 2. RAG Evaluation Pipeline with Gemini 2.5 Flash LLM-as-a-Judge (`app/evals/`)
- **Synthetic Golden Dataset Generator (`app/evals/dataset.py`)**: Generates grounded Q&A test cases directly from the authenticated user's indexed Neon pgvector chunks and Neo4j Knowledge Graph triples, with optional LangSmith Dataset sync.
- **5-Metric Evaluation Suite (`app/evals/evaluators.py`)**:
  - **Faithfulness** (Gemini 2.5 Flash LLM-as-a-Judge)
  - **Context Relevance** (Gemini 2.5 Flash LLM-as-a-Judge)
  - **Answer Correctness** (Gemini 2.5 Flash LLM-as-a-Judge)
  - **Tool Routing** (deterministic check on ADK tool selection)
  - **Citation Compliance** (deterministic `[Source: ...]` / `[Graph: ...]` check)
- **Evaluation Runner & API (`app/evals/runner.py`, `app/api.py`)**: Added `POST /evals/generate-dataset`, `POST /evals/run`, `GET /evals/runs`, and CLI support (`python -m app.evals.runner`).

### 3. Interactive Evaluation UI Tab (`frontend/src/components/EvaluationTab.jsx`)
- Added the **Evaluation** tab to the React dashboard with dataset generation, inline test case editing, 5 color-coded aggregate metric cards, direct **Open in LangSmith** links, and expandable per-question Gemini 2.5 Flash judge reasoning.

---

# Release Notes — `v2.3.3`

**Release Title:** Delete All Documents Confirmation Modal, Multimodal Figure/Image Extraction & Chat UI Refinements (`v2.3.3`)  
**Tag:** `v2.3.3`  
**Previous Tag:** `v2.3.0`

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## What's New & Fixed in `v2.3.3`

### 1. "Delete All" Documents with Type-to-Confirm Modal (`app/rag_store.py`, `app/graph_store.py`, `app/api.py`, `frontend/src/components/DocumentsTab.jsx`)
- **Bulk Document & Knowledge Graph Deletion (`DELETE /documents`)**: Added `delete_all_user_documents` and `delete_all_user_documents_from_graph` to atomically delete all documents, vector chunks (`document_chunks`), and Neo4j Knowledge Graph entities/relationships (`Entity`, `Document`, `RELATES_TO`) scoped to the authenticated user.
- **Type-to-Confirm Popup (`Delete`)**: Clicking **Delete All** in the **Documents** tab opens a confirmation modal requiring the user to type `Delete` before the deletion can be executed.

### 2. Zero Visual Content Loss — Replacing Docling `<!-- image -->` Placeholders (`app/parsers.py`)
- **Docling Picture Traversal & Image Cropping**: Configured `DocumentConverter` with `PdfPipelineOptions(do_ocr=True, do_table_structure=True, generate_picture_images=True, images_scale=2.0)` and `export_to_markdown(traverse_pictures=True)`.
- **Multimodal Gemini Vision Figure & Diagram Transcription**: Embedded images, charts, flowcharts, and architecture diagrams across `.pdf`, `.docx`, and `.pptx` files are automatically transcribed via Gemini 2.5 Flash Vision (`_transcribe_image_with_gemini`) and substituted in-place for every `<!-- image -->` placeholder so no visual or diagram content is lost.

### 3. Minimalist Icon-Only Chat Send Button (`frontend/src/components/ChatTab.jsx`)
- Removed the `"Send"` text label from the chat submission button, keeping a clean icon-only `<Send />` button.

---

# Release Notes — `v2.3.0`

**Release Title:** Interactive Environment Variables & Connection Settings UI with Documentation Deep-Links & Default Fallback (`v2.3.0`)  
**Tag:** `v2.3.0`  
**Previous Tag:** `v2.2.0`

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## What's New in `v2.3.0`

### 1. Interactive Environment Variables & Connection Settings Page (`frontend/src/components/SettingsTab.jsx`, `frontend/src/components/UserIdModal.jsx`, `frontend/src/components/Tabs.jsx`)
- **Dedicated `Settings` (`Env & Connections`) Workspace Tab & Pre-Login Access**: Users can now manually enter or override all 12 connection and runtime environment variables across **Google Gemini & ADK Models** (`GOOGLE_API_KEY`, `AGENT_MODEL`, `GRAPH_EXTRACTION_MODEL`, `EMBEDDING_MODEL`), **Neon Console PostgreSQL** (`DATABASE_URL`, `JWT_SECRET_KEY`, `JWT_EXPIRE_HOURS`), **Neo4j Knowledge Graph** (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`), and **Hybrid Retrieval Tuning** (`TOP_K`)—both from the main navigation bar and directly from the Sign In / Create Account screen.
- **Per-Variable `ⓘ How to get?` Documentation Deep-Links**: Every variable card includes a clickable **`ⓘ How to get?`** info icon that navigates directly to the exact step-by-step instructions for obtaining that credential in `https://dronanaik.github.io/adk_rag/INSTALLATION/#...`.
- **Automatic Fallback to Default Values (`app/config.py`)**: If a user leaves any environment variable field blank (or clicks **Use Default** / **Reset All to Defaults**), the platform automatically falls back to the default configuration in `.env` or built-in system defaults (`gemini-2.5-pro`, `gemini-2.5-flash`, `gemini-embedding-001`, `neo4j`, `TOP_K=5`, `JWT_EXPIRE_HOURS=168`).
- **Live Connection Pool Reloading (`app/api.py`, `app/database.py`, `app/embeddings.py`, `app/graph_store.py`)**: Added `GET /settings/env`, `POST /settings/env`, and `POST /settings/env/reset` endpoints that dynamically refresh the Google GenAI client, Neon PostgreSQL connection pool, Neo4j driver, and ADK agent model without restarting the server.

---

# Release Notes — `v2.2.0`

**Release Title:** Lossless Document & Table Extraction with IBM Docling (`v2.2.0`)  
**Tag:** `v2.2.0`  
**Previous Tag:** `v2.1.1`

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## What's New & Improved in `v2.2.0`

### 1. Lossless Layout & Table Extraction Engine with IBM Docling (`app/parsers.py`, `requirements.txt`)
- **IBM Docling Integration (`docling.document_converter.DocumentConverter`)**: Integrated `docling` as the primary layout-aware document converter in Step 1 (`extract_with_docling`), exporting `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.html`, `.htm`, `.md`, and `.csv` documents into structured GitHub-Flavored Markdown (`export_to_markdown()`).
- **Zero-Content-Loss Reconciliation Across All 13 File Formats**:
  - **PDF (`.pdf`)**: Combines Docling's layout & TableFormer conversion with PyMuPDF (`page.get_text("text", sort=True)` + `page.find_tables()`) page-coverage reconciliation so no page, multi-column text block, or embedded table is ever dropped.
  - **Word (`.docx`)**: Traverses the full Word XML body (`w:p` paragraphs with `#`/`##`/`###` heading hierarchy + `w:tbl` tables rendered as Markdown tables) as well as section `header` and `footer` paragraphs.
  - **PowerPoint (`.pptx`)**: Recursively extracts slide text frames, nested grouped shapes (`shape.shapes`), slide tables (`shape.has_table` formatted as Markdown tables), and presenter speaker notes (`slide.notes_slide.notes_text_frame`).
  - **Excel & CSV (`.xlsx`, `.xls`, `.csv`)**: Converts every worksheet and CSV table into structured Markdown tables (`| Header 1 | Header 2 |`) so column headers stay bound to cell values.
  - **HTML (`.html`, `.htm`)**: Converts HTML headings, lists, and `<table>` elements into structured Markdown via Docling + `_LosslessHTMLParser`.

### 2. Table-Header-Preserving Semantic Chunking (`app/chunking.py`)
- Added `_split_markdown_table_block` to `app/chunking.py` so that when a large Markdown table spans multiple `1,200`-character chunks, it splits cleanly along table row boundaries (`\n`) and repeats the Markdown table header (`| Col 1 | Col 2 |\n| --- | --- |`) at the top of each continuation chunk.

### 3. Cross-Platform One-Command Project Setup (`setup.sh`, `setup.bat`)
- Added `setup.sh` (Linux/macOS/WSL) and `setup.bat` (Windows) to automate prerequisite verification, Python `.venv` creation, CPU PyTorch + Docling + backend package installation, `frontend` npm installation, `.env` initialization with auto-generated `JWT_SECRET_KEY`, and optional `--with-docs` / `--start` flags.

---

# Release Notes — `v2.1.1`

**Release Title:** SHA-256 Content Deduplication & Atomic Document Version Replacement (`v2.1.1`)  
**Tag:** `v2.1.1`  
**Previous Tag:** `v2.1.0`

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## What's New & Fixed in `v2.1.1`

### 1. SHA-256 Content-Hash Deduplication & Atomic Version Replacement (`app/ingest.py`, `app/rag_store.py`)
- **Normalized SHA-256 Content Fingerprinting**: Every uploaded document's extracted text is normalized (`re.sub(r"\s+", " ", text.strip())`) and hashed with `SHA-256`, stored in `documents.metadata.content_hash` in Neon PostgreSQL (with automatic backfill for pre-`v2.1.1` rows).
- **Three-Scenario Redundant & Updated File Handling (`find_existing_user_document`)**:
  1. **Exact Same File Uploaded Again (`same filename` + `same content_hash` → `ingest_action: "unchanged"`)**: Skips redundant Gemini embedding and Neo4j LLM extraction calls, fast-completes Step 5, and returns the existing document metrics (`Skipped (Already Indexed)`).
  2. **Same Content with Different Filename (`different filename` + `same content_hash` → `ingest_action: "duplicate_content"`)**: Prevents duplicate vector chunks and duplicate graph triples from polluting retrieval rankings and returns the existing document reference (`Skipped (Duplicate of <existing_filename>)`).
  3. **Updated Version of an Existing File (`same filename` + `different content_hash` → `ingest_action: "updated"`)**: Atomically purges the previous version's chunks from Neon PostgreSQL (`delete_document_chunks`) and its relationships/orphaned entities from Neo4j (`delete_document_from_graph`) before indexing the updated document (`Updated Version`).
  4. **Brand-New Document (`no match` → `ingest_action: "created"`)**: Executes the full 5-step dual ingestion pipeline (`Indexed (New)`).

### 2. Action Status Badges in the Ingestion Pipeline UI (`frontend/src/components/IngestionTab.jsx`, `frontend/src/App.jsx`)
- Added real-time status badges (`Indexed (New)`, `Updated Version`, `Skipped (Already Indexed)`, `Skipped (Duplicate of <filename>)`) and `action_detail` summaries to both single-document and multi-document batch completion cards in `IngestionTab.jsx`.

---

# Release Notes — `v2.1.0`

**Release Title:** Multi-Document Upload, Batch Ingestion Pipeline & E2E Walkthrough (`v2.1.0`)  
**Tag:** `v2.1.0`  
**Previous Tag:** `v2.0.1`

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## What's New & Fixed in `v2.1.0`

### 1. Multi-Document Upload & Per-Document 5-Step Batch Ingestion (`frontend/src/components/UploadTab.jsx`, `frontend/src/components/IngestionTab.jsx`, `frontend/src/App.jsx`, `app/ingest.py`, `app/api.py`)
- **Multi-File Selection & Drag-and-Drop (`UploadTab.jsx`)**: Added multi-file browser selection (`<input type="file" multiple>`) and multi-file drag-and-drop with an interactive file queue displaying each file's index, icon, size, individual **Remove** button, **Add More Files**, and **Clear All**.
- **Per-Document Live Pipeline Progress (`IngestionTab.jsx`, `app/ingest.py`)**: When uploading multiple files, each document runs sequentially through all 5 pipeline stages (`0%` → `100%`) while displaying **`Selected Document X of Y • Step S of 5 • <Step Name>`** in the live progress banner.
- **Multi-Document Completion Summary (`IngestionTab.jsx`)**: Upon completion of a multi-file batch, the completion card displays **`All 5 Pipeline Steps Completed Successfully (Y Documents Ingested)`**, aggregates total chunks, entities, relationships, and characters across all ingested documents, and lists per-document ingestion metrics.

---

# Release Notes — `v2.0.1`

**Release Title:** Domain-Agnostic Knowledge Graph Extraction & SVG Topology Centering Fix (`v2.0.1`)  
**Tag:** `v2.0.1`  
**Previous Tag:** `v2.0.0`

---

## What's Fixed in `v2.0.1`

### 1. Domain-Agnostic Knowledge Graph Routing & Extraction (`app/agent.py`, `app/graph_store.py`, `frontend/src/components/GraphTab.jsx`)
- **Unrestricted Agent Graph Tool Selection (`app/agent.py`)**: Fixed overly narrow `graph_search` and `get_entity_relationships` routing instructions that previously only listed `concepts, technologies, people, or organizations`. The agent now triggers Knowledge Graph retrieval across **any** domain entity category, attribute, hierarchy, dependency, or multi-hop relationship present in the uploaded document.
- **Dynamic Entity Category Inference (`app/graph_store.py`)**: Removed the rigid 8-category constraint in `ExtractedEntity.entity_type` and `EXTRACTION_PROMPT`, enabling Gemini 2.5 to dynamically infer concise, singular `Title Case` entity categories tailored to the document's domain (e.g., `Skill`, `Project`, `Certification`, `Education`, `Role`, `Product`, `Policy`, `Clause`, `Regulation`, `Dataset`, `Component`, `Condition`, `Medication`, etc.) and added `entity_type` matching to Neo4j Cypher search queries (`search_knowledge_graph`).
- **Deterministic Category Badge Palette & SVG Topology Centering (`frontend/src/components/GraphTab.jsx`)**:
  - Fixed a division-by-zero (`NaN` coordinate) layout bug in `computeGraphLayout` when filtering down to a single entity category (where the node previously rendered clipped at `(0, 0)` in the top-left corner).
  - Included 1-hop connected neighbor nodes in the filtered SVG canvas so selecting a category pill renders both the matching entity in the center and its connected relationships around it.
  - Expanded `TYPE_COLORS` with cross-domain categories and added deterministic hash-based color assignment in `getTypeStyle`.

### 2. CodeQL Security & Static Analysis Remediation (`app/`, `frontend/`)
- Resolved all 16 GitHub CodeQL code scanning alerts across Python and JavaScript (`py/stack-trace-exposure`, `py/log-injection`, `py/polynomial-redos`, `py/weak-sensitive-data-hashing`, `py/path-injection`, `py/empty-except`, `py/unused-import`, and `js/empty-catch-block`).

---

# Release Notes — `v2.0.0`

**Release Title:** ADK Agentic RAG + Knowledge Graph Platform (`v2.0.0`)  
**Tag:** `v2.0.0`  
**Previous Tag:** `adk` (`v1.0.0`)

> **Combining Agentic RAG, Knowledge Graphs, and Hybrid Vector-Graph Retrieval to transform fragmented information into connected intelligence, powered by Google ADK and Gemini 2.5.**

---

## Highlights

`v2.0.0` is a complete architectural evolution from a single-vector RAG prototype into an enterprise-grade **Hybrid Vector + Knowledge Graph Document Intelligence Platform** powered by **Google Agent Development Kit (ADK)**, **Gemini 2.5**, **Neon PostgreSQL (`pgvector` + Full-Text Search)**, and **Neo4j AuraDB**.

---

## What's New in `v2.0.0`

### 1. Neon PostgreSQL Hybrid Vector + Lexical Search & Authentication (`app/database.py`, `app/auth.py`, `app/rag_store.py`)
- **Multi-Tenant Authentication**: Added Neon PostgreSQL `users` table with `PBKDF2-HMAC-SHA256` password hashing (`260,000` iterations) and stateless `HS256` JWT Bearer authentication (`POST /auth/signup`, `POST /auth/login`, `GET /auth/me`).
- **768-Dim `pgvector` HNSW + Full-Text Search (`tsvector`)**: Replaced legacy ChromaDB/Pinecone storage with a unified Neon PostgreSQL schema (`users`, `documents`, `document_chunks`) indexed with **HNSW Cosine (`vector_cosine_ops`)** and **GIN Full-Text Search (`to_tsvector`)**.
- **Weighted Hybrid Retrieval Formula**: Combines `70%` dense semantic vector similarity (`1 - (embedding <=> query_vec)`) with `30%` lexical keyword ranking (`ts_rank_cd`) in a single SQL query.

### 2. Neo4j Knowledge Graph Extraction & Multi-Hop Traversal (`app/graph_store.py`)
- **Structured Entity & Relationship Extraction**: Uses `gemini-2.5-flash` with strict Pydantic JSON schemas (`GraphExtractionResult`) to extract domain entities (`Person`, `Technology`, `Model`, `Organization`, `Concept`, `Metric`, `Location`, `Event`) and directed `RELATES_TO` edges during document ingestion.
- **Idempotent Cypher Upserts & Atomic Cascade Deletion**: Merges `(:Document)-[:MENTIONS]->(:Entity)` and `(:Entity)-[:RELATES_TO]->(:Entity)` triples into Neo4j and atomically cleans up both Neon PostgreSQL and Neo4j (including orphan entity pruning) when a document is deleted (`DELETE /documents/{doc_id}`).

### 3. Live 5-Step Hybrid Ingestion Pipeline (`app/ingest.py`, `app/chunking.py`, `app/parsers.py`)
- **Structure-Aware Semantic Chunking**: Preserves section headings and paragraph boundaries with `1,200`-character windows and `200`-character overlap across **13 file formats** (`.pdf`, `.docx`, `.xlsx`, `.xls`, `.pptx`, `.txt`, `.md`, `.csv`, `.json`, `.xml`, `.html`, `.htm`, `.log`).
- **Real-Time Progress Telemetry (`GET /ingest/progress`)**: Exposes live step-by-step execution status across all 5 stages (Text Extraction → Semantic Chunking → `gemini-embedding-001` Generation → Neon `pgvector` Indexing → Neo4j Knowledge Graph Extraction).

### 4. Multi-Tool Google ADK Agent (`app/agent.py`)
- **Autonomous 4-Tool Orchestration**: Upgraded `hybrid_rag_kg_agent` (`LlmAgent`) to autonomously select and combine:
  1. `hybrid_search` (Neon PostgreSQL `70%` Vector + `30%` FTS)
  2. `vector_search` (Neon PostgreSQL pure `pgvector` cosine similarity)
  3. `graph_search` (Neo4j entity & relationship search)
  4. `get_entity_relationships` (Neo4j 1-hop neighborhood traversal)
- **Verifiable Dual Citations**: Grounded responses cite both document chunks (`[Source: filename, chunk N]`) and knowledge graph triples (`[Graph: EntityA -> RELATION -> EntityB]`).

### 5. Bioluminescent Neural Forest UI & Interactive Graph Explorer (`frontend/`)
- **Redesigned React 18 + Vite Interface**: Built a 5-tab workspace (**Upload** → **Ingestion Pipeline** → **Documents** → **Agentic Chat** → **Knowledge Graph**) over a Bioluminescent Neural Forest glassmorphism theme.
- **Interactive Neo4j SVG Topology & 1-Hop Inspector**: Added `GraphTab.jsx` featuring category filter pills, real-time triple search, radial SVG entity topology, and 1-hop gold neighborhood highlighting.

### 6. `adk.dev`-Styled Documentation Portal & CI/CD (`docs/`, `mkdocs.yml`, `.github/workflows/`)
- **Documentation Site (`https://dronanaik.github.io/adk_rag/`)**: Added full MkDocs Material documentation replicated after `adk.dev`, including Architecture Blueprints, Technical Specifications, API Reference, and a complete visual User Guide with 12 live application screenshots.
- **GitHub Actions Workflows**: Added automated GitHub Pages deployment (`.github/workflows/mkdocs-deploy.yml`) and upgraded CodeQL Security Analysis to `v4` on Node.js 24 (`.github/workflows/codeql.yml`).

---

## Commit Summary (`adk..v2.0.0`)

- `acf274f` — `feat(neon): integrate Neon PostgreSQL pgvector hybrid store and JWT authentication`
- `43e2fe9` — `feat(neo4j): add Neo4j Knowledge Graph extraction, 5-step live ingestion, and multi-tool ADK agent`
- `3340c79` — `feat(ui): redesign frontend with Bioluminescent Neural Forest theme, Neon auth screen, and Graph Explorer`
- `71a9319` — `docs(mkdocs): add MkDocs configuration, User Guide, Technical Specifications, and Architecture docs`
- `0e72d18` — `chore(cleanup): remove legacy ChromaDB data, old uploads, and unused prototype files`
- `c0ba82e` — `ci(mkdocs): add GitHub Actions workflow to deploy MkDocs to GitHub Pages`
- `03b4235` — `ci: upgrade GitHub Actions to Node 24 compatible versions`
- `3dbe263` / `9c1800f` — `docs(mkdocs): replicate official adk.dev landing page, custom.css, homepage.css, and overrides`
- `f70bcd6` / `307cb16` — `docs(user-guide): add all 12 live application screens and step-by-step visual walkthrough`
- `816dcff` — `docs(header): update announcement banner and site description text`
- `7612915` — `ci(codeql): upgrade codeql-action to v4, enable Node 24, and fix npm ci peer deps`
