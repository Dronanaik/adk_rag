import asyncio
from contextlib import asynccontextmanager
import logging
import os
import shutil
import tempfile
import time
import uuid

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from google.genai import types
from google.adk.runners import Runner

from app.agent import root_agent
from app.auth import (
    authenticate_user,
    create_access_token,
    decode_access_token,
    get_current_user,
    get_user_by_id,
    register_user,
)
from app.voice import handle_voice_websocket
import app.config as config
from app.config import (
    get_env_settings_payload,
    reset_runtime_config,
    update_runtime_config,
)
from app.database import (
    close_all_databases,
    init_all_databases,
    reload_database_connections,
)
from app.embeddings import reset_genai_client
from app.graph_store import (
    delete_all_user_documents_from_graph,
    delete_document_from_graph,
    get_entity_relationships_from_graph,
    get_graph_stats,
    get_user_knowledge_graph,
    reset_neo4j_schema_flag,
    search_knowledge_graph,
)
from app.ingest import get_extraction_page_image, get_ingestion_progress, ingest_document
from app.memory_store import (
    NeonMemoryService,
    NeonSessionService,
    add_manual_memory,
    delete_all_user_memories,
    delete_user_chat_session,
    delete_user_memory,
    get_user_chat_messages,
    list_user_chat_sessions,
    list_user_memories,
)
from app.parsers import extract_preview_text
from app.rag_store import (
    delete_all_user_documents,
    delete_document_chunks,
    get_document_preview,
    get_vector_store_stats,
    list_user_documents,
)
from app.evals.dataset import generate_synthetic_dataset
from app.evals.runner import get_eval_runs, run_evaluation
from app.logging_config import (
    bind_log_context,
    read_recent_logs,
    request_id_var,
    setup_logging,
    user_id_var,
)
from app.tracing import is_langsmith_configured, is_tracing_enabled, ls_trace

setup_logging(
    log_level=config.get_config_value("LOG_LEVEL") or "INFO",
    log_dir=config.get_config_value("LOG_DIR") or "logs",
    log_to_file=(config.get_config_value("LOG_TO_FILE") or "true").lower() == "true",
)
logger = logging.getLogger(__name__)


def _sanitize_log_value(value: str) -> str:
    """Strip CR/LF characters from user-provided values before logging."""
    return str(value).replace("\r", "").replace("\n", "")


@asynccontextmanager
async def lifespan(app: FastAPI):
    t0 = time.perf_counter()
    with bind_log_context(channel="startup"):
        logger.info("Initializing Neon PostgreSQL & Neo4j databases...")
        init_all_databases()
        logger.info(
            "Startup database initialization complete",
            extra={"duration_ms": (time.perf_counter() - t0) * 1000},
        )
    yield
    with bind_log_context(channel="shutdown"):
        logger.info("Closing database connections...")
        close_all_databases()


app = FastAPI(
    title="ADK Agentic RAG + Knowledge Graph API",
    description=(
        "Hybrid Agentic RAG & Knowledge Graph platform powered by Google ADK, "
        "Gemini, Neon PostgreSQL (pgvector), and Neo4j."
    ),
    version="2.7.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS — allow all origins for local development.
# In production, set ALLOWED_ORIGINS to your frontend domain.
# ---------------------------------------------------------------------------
allowed_origins_env = os.environ.get("ALLOWED_ORIGINS")
if allowed_origins_env:
    allow_origins = [origin.strip() for origin in allowed_origins_env.split(",")]
else:
    allow_origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    req_id = (request.headers.get("X-Request-ID") or "").strip()[:32] or uuid.uuid4().hex[:12]
    uid = "-"
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.startswith("Bearer "):
        try:
            payload = decode_access_token(auth_header[7:].strip())
            uid = payload.get("email") or payload.get("sub") or "-"
        except Exception:
            uid = "-"

    t0 = time.perf_counter()
    with bind_log_context(request_id=req_id, user_id=uid, channel="http"):
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - t0) * 1000
            logger.exception(
                "Unhandled exception in %s %s",
                request.method,
                _sanitize_log_value(request.url.path),
                extra={"duration_ms": duration_ms},
            )
            raise

        duration_ms = (time.perf_counter() - t0) * 1000
        response.headers["X-Request-ID"] = req_id
        path = _sanitize_log_value(request.url.path)
        if response.status_code >= 500:
            logger.error(
                "%s %s -> %d",
                request.method,
                path,
                response.status_code,
                extra={"duration_ms": duration_ms},
            )
        elif response.status_code >= 400:
            logger.warning(
                "%s %s -> %d",
                request.method,
                path,
                response.status_code,
                extra={"duration_ms": duration_ms},
            )
        elif path == "/ingest/progress":
            logger.debug(
                "%s %s -> %d",
                request.method,
                path,
                response.status_code,
                extra={"duration_ms": duration_ms},
            )
        else:
            logger.info(
                "%s %s -> %d",
                request.method,
                path,
                response.status_code,
                extra={"duration_ms": duration_ms},
            )
        return response


@app.exception_handler(Exception)
async def global_unhandled_exception_handler(request: Request, exc: Exception):
    req_id = request_id_var.get()
    logger.exception(
        "Global unhandled error on %s %s",
        request.method,
        _sanitize_log_value(request.url.path),
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "request_id": req_id,
        },
        headers={"X-Request-ID": req_id},
    )

UPLOAD_DIRECTORY = os.path.realpath(os.path.join(tempfile.gettempdir(), "adk_rag_uploads"))
APP_NAME = "document_rag_app"

os.makedirs(UPLOAD_DIRECTORY, exist_ok=True)

# ---------------------------------------------------------------------------
# ADK persistent session & memory services — backed by Neon PostgreSQL.
# Each user gets isolated sessions and semantic memories keyed by user_id.
# ---------------------------------------------------------------------------
_session_service = NeonSessionService()
_memory_service = NeonMemoryService()
_runner = Runner(
    app_name=APP_NAME,
    agent=root_agent,
    session_service=_session_service,
    memory_service=_memory_service,
)

SUPPORTED_FILE_TYPES = [
    ".pdf",
    ".docx",
    ".xlsx",
    ".xls",
    ".pptx",
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".xml",
    ".html",
    ".htm",
    ".log",
]
SAFE_EXTENSION_MAP = {ext: ext for ext in SUPPORTED_FILE_TYPES}


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class SignUpRequest(BaseModel):
    full_name: str
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class QueryRequest(BaseModel):
    query: str
    session_id: str | None = None


class QueryResponse(BaseModel):
    answer: str
    session_id: str
    tools_used: list[str] = []


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    """Health check."""
    return {"status": "ok"}


@app.post("/auth/signup")
def auth_signup(request: SignUpRequest):
    """
    Create a new user account in Neon PostgreSQL and return a signed JWT session token.
    """
    try:
        user = register_user(
            email=request.email,
            password=request.password,
            full_name=request.full_name,
        )
        token = create_access_token(user)
        return {
            "success": True,
            "user": user,
            "access_token": token,
            "token_type": "bearer",
        }
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid registration details provided.",
        )
    except Exception:
        logger.exception("Unexpected error during user registration")
        raise HTTPException(
            status_code=500,
            detail="Registration failed due to an internal server error.",
        )


@app.post("/auth/login")
def auth_login(request: LoginRequest):
    """
    Authenticate an existing user against Neon PostgreSQL and return a signed JWT session token.
    """
    try:
        user = authenticate_user(
            email=request.email,
            password=request.password,
        )
        token = create_access_token(user)
        return {
            "success": True,
            "user": user,
            "access_token": token,
            "token_type": "bearer",
        }
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
        )
    except Exception:
        logger.exception("Unexpected error during user authentication")
        raise HTTPException(
            status_code=500,
            detail="Authentication failed due to an internal server error.",
        )


@app.get("/auth/me")
def auth_me(current_user: dict = Depends(get_current_user)):
    """
    Verify current Bearer JWT token and return the authenticated user's profile from Neon PostgreSQL.
    """
    try:
        db_user = get_user_by_id(current_user["id"])
        if db_user:
            return {"success": True, "user": db_user}
    except Exception:
        logger.debug("Could not refresh user profile from database", exc_info=True)
    return {
        "success": True,
        "user": {
            "id": current_user["id"],
            "email": current_user["email"],
            "full_name": current_user["full_name"],
        },
    }


@app.get("/ingest/status")
async def ingest_status():
    """
    Return hybrid ingestion pipeline status:
    Neon PostgreSQL (pgvector) chunk/document counts + Neo4j entity/relationship counts.
    """
    try:
        pg_stats = get_vector_store_stats()
        total_chunks = pg_stats.get("total_chunks", 0)
        total_documents = pg_stats.get("total_documents", 0)
        postgres_status = "ready"
    except Exception:
        logger.warning("Neon PostgreSQL status check failed", exc_info=True)
        total_chunks = 0
        total_documents = 0
        postgres_status = "error"

    try:
        graph_stats = get_graph_stats()
        neo4j_status = graph_stats.get("status", "ready")
        total_entities = graph_stats.get("total_entities", 0)
        total_relationships = graph_stats.get("total_relationships", 0)
    except Exception:
        logger.warning("Neo4j status check failed", exc_info=True)
        neo4j_status = "error"
        total_entities = 0
        total_relationships = 0

    overall_status = "ready" if postgres_status == "ready" else "error"

    return {
        "status": overall_status,
        "postgres_status": postgres_status,
        "neo4j_status": neo4j_status,
        "total_chunks": total_chunks,
        "total_documents": total_documents,
        "total_entities": total_entities,
        "total_relationships": total_relationships,
        "supported_file_types": SUPPORTED_FILE_TYPES,
        "pipeline_steps": [
            "1. Text extraction (format-specific parser)",
            "2. Structure-aware semantic chunking",
            "3. Gemini embedding generation (gemini-embedding-001, 768-dim)",
            "4. Neon PostgreSQL vector & full-text storage (pgvector + tsvector)",
            "5. Neo4j Knowledge Graph entity & relationship extraction (Gemini Structured Outputs)",
        ],
    }


@app.get("/ingest/progress")
async def ingest_progress(
    current_user: dict = Depends(get_current_user),
):
    """
    Return real-time step-by-step ingestion progress (Steps 1..5) for the current user.
    """
    return get_ingestion_progress(current_user["user_id"])


@app.get("/ingest/preview/page/{document_id}/{page_num}")
async def ingest_preview_page(
    document_id: str,
    page_num: int,
    current_user: dict = Depends(get_current_user),
):
    """
    Return the rendered PNG image of a document page for the live dual-pane
    extraction showcase. Only accessible by the owning user.
    """
    if page_num < 1:
        raise HTTPException(status_code=400, detail="Page number must be >= 1.")

    png_bytes = get_extraction_page_image(current_user["user_id"], document_id, page_num)
    if png_bytes is None:
        raise HTTPException(status_code=404, detail="Page preview not found.")

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


def _save_validated_temp_upload(file: UploadFile) -> tuple[str, str, str]:
    """Validate an uploaded file extension and persist it to a safe temp path."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    clean_filename = os.path.basename(file.filename).replace("\r", "").replace("\n", "")
    raw_extension = os.path.splitext(clean_filename)[1].lower()
    safe_extension = SAFE_EXTENSION_MAP.get(raw_extension)

    if not safe_extension:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type. "
                f"Supported types: {', '.join(SUPPORTED_FILE_TYPES)}"
            ),
        )

    temporary_filename = f"{uuid.uuid4()}{safe_extension}"
    file_path = os.path.realpath(os.path.join(UPLOAD_DIRECTORY, temporary_filename))
    if not file_path.startswith(UPLOAD_DIRECTORY + os.sep):
        raise HTTPException(status_code=400, detail="Invalid upload file path.")

    with open(file_path, "wb") as output_file:
        shutil.copyfileobj(file.file, output_file)

    return clean_filename, safe_extension, file_path


@app.post("/documents/preview-raw")
async def preview_raw_upload(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """
    Extract fast, zero-LLM preview text for an uploaded file (such as .docx, .xlsx,
    .pptx, or .pdf) before ingestion so users can inspect it in the Upload tab.
    """
    _ = current_user["user_id"]
    clean_filename, safe_extension, file_path = _save_validated_temp_upload(file)
    try:
        preview_text = await asyncio.to_thread(extract_preview_text, file_path)
        return {
            "success": True,
            "filename": clean_filename,
            "ext": safe_extension.lstrip("."),
            "text": preview_text or "",
        }
    except Exception as exc:
        logger.exception("Raw preview extraction failed for '%s'", clean_filename)
        raise HTTPException(
            status_code=500,
            detail=f"Could not extract preview: {exc}",
        ) from exc
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


@app.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    doc_index: int = Query(default=1, ge=1),
    total_docs: int = Query(default=1, ge=1),
    current_user: dict = Depends(get_current_user),
):
    """
    Upload and ingest a document into both Neon PostgreSQL (pgvector) and Neo4j Knowledge Graph.
    Runs the ingestion pipeline in a background worker thread so live step progress
    (/ingest/progress) can be polled concurrently without blocking the event loop.
    """
    user_id = current_user["user_id"]
    clean_filename, _, file_path = _save_validated_temp_upload(file)

    try:
        result = await asyncio.to_thread(
            ingest_document,
            file_path=file_path,
            filename=clean_filename,
            user_id=user_id,
            doc_index=doc_index,
            total_docs=total_docs,
        )

        return {
            "success": True,
            "message": result.get(
                "action_detail",
                "Document ingested into Neon PostgreSQL and Neo4j Knowledge Graph.",
            ),
            "result": result,
        }

    except HTTPException:
        raise

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="No readable text was found in the uploaded document.",
        )

    except Exception:
        logger.exception("Document ingestion failed for file %s", _sanitize_log_value(clean_filename))
        raise HTTPException(
            status_code=500,
            detail="Document ingestion failed due to an internal server error.",
        )

    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


@app.get("/documents")
def get_documents(
    current_user: dict = Depends(get_current_user),
):
    """List all documents uploaded by the authenticated user."""
    documents = list_user_documents(current_user["user_id"])

    return {
        "success": True,
        "documents": documents,
    }


@app.get("/documents/{document_id}/preview")
def preview_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Return the extracted full text and indexed chunks for a specific uploaded document
    belonging to the authenticated user.
    """
    preview = get_document_preview(
        user_id=current_user["user_id"],
        document_id=document_id,
    )
    if not preview:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    return {
        "success": True,
        "document": preview,
    }


@app.delete("/documents")
def delete_all_documents(
    current_user: dict = Depends(get_current_user),
):
    """
    Delete all documents, vector chunks, and Knowledge Graph entities/relationships
    belonging to the authenticated user.
    """
    user_id = current_user["user_id"]
    pg_deleted = delete_all_user_documents(user_id=user_id)

    graph_deleted = {"deleted_relationships": 0, "deleted_entities": 0}
    try:
        graph_deleted = delete_all_user_documents_from_graph(user_id=user_id)
    except Exception:
        logger.warning(
            "Neo4j delete-all warning for user %s",
            _sanitize_log_value(user_id),
            exc_info=True,
        )

    return {
        "success": True,
        "deleted_documents": pg_deleted.get("deleted_documents", 0),
        "deleted_chunks": pg_deleted.get("deleted_chunks", 0),
        "deleted_entities": graph_deleted.get("deleted_entities", 0),
        "deleted_relationships": graph_deleted.get("deleted_relationships", 0),
    }


@app.delete("/documents/{document_id}")
def delete_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Delete a document's chunks from Neon PostgreSQL and its entities/relationships from Neo4j.
    """
    user_id = current_user["user_id"]
    deleted_chunks = delete_document_chunks(
        user_id=user_id,
        document_id=document_id,
    )

    graph_deleted = {"deleted_relationships": 0, "deleted_entities": 0}
    try:
        graph_deleted = delete_document_from_graph(
            user_id=user_id,
            document_id=document_id,
        )
    except Exception:
        logger.warning(
            "Neo4j delete warning for document %s",
            _sanitize_log_value(document_id),
            exc_info=True,
        )

    if deleted_chunks == 0 and graph_deleted.get("deleted_relationships", 0) == 0:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    return {
        "success": True,
        "document_id": document_id,
        "deleted_chunks": deleted_chunks,
        "deleted_entities": graph_deleted.get("deleted_entities", 0),
        "deleted_relationships": graph_deleted.get("deleted_relationships", 0),
    }


@app.get("/graph")
def get_graph(
    q: str | None = Query(default=None, description="Optional search query for filtering graph"),
    current_user: dict = Depends(get_current_user),
):
    """
    Fetch the user's Neo4j Knowledge Graph nodes and relationships for the UI explorer.
    If `q` is provided, also returns matching search results.
    """
    user_id = current_user["user_id"]
    try:
        graph_data = get_user_knowledge_graph(user_id=user_id)
        if q and q.strip():
            search_res = search_knowledge_graph(user_id=user_id, query=q.strip(), limit=25)
            graph_data["search_results"] = search_res
        return {
            "success": True,
            **graph_data,
        }
    except Exception:
        logger.exception("Failed to query Neo4j Knowledge Graph")
        raise HTTPException(
            status_code=500,
            detail="Failed to query the Neo4j Knowledge Graph.",
        )


@app.get("/graph/entity/{entity_name}")
def get_entity_details(
    entity_name: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Retrieve direct relationships and connected entities for a specific entity in Neo4j.
    """
    try:
        result = get_entity_relationships_from_graph(
            user_id=current_user["user_id"],
            entity_name=entity_name,
            limit=30,
        )
        return {
            "success": True,
            **result,
        }
    except Exception:
        logger.exception("Failed to query entity relationships")
        raise HTTPException(
            status_code=500,
            detail="Failed to query entity relationships from the Knowledge Graph.",
        )


@app.post("/chat", response_model=QueryResponse)
async def chat(
    request: QueryRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Send a question to the Google ADK Agentic RAG + Knowledge Graph agent.
    """
    user_id = current_user["user_id"]
    session_id = request.session_id

    if session_id:
        try:
            session = await _session_service.get_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=session_id,
            )
            if session is None:
                raise ValueError("Session not found")
        except Exception:
            session = await _session_service.create_session(
                app_name=APP_NAME,
                user_id=user_id,
            )
    else:
        session = await _session_service.create_session(
            app_name=APP_NAME,
            user_id=user_id,
        )

    message = types.Content(
        role="user",
        parts=[types.Part(text=request.query)],
    )

    answer_text = ""
    tools_used: list[str] = []

    try:
        with ls_trace(
            name="adk_rag_chat",
            run_type="chain",
            inputs={"query": request.query, "user_id": user_id, "session_id": session.id},
            tags=["chat", "adk-rag"],
        ):
            async for event in _runner.run_async(
                user_id=user_id,
                session_id=session.id,
                new_message=message,
            ):
                # Track which Agentic RAG / Graph tools were invoked
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        fn_call = getattr(part, "function_call", None)
                        if fn_call and getattr(fn_call, "name", None):
                            if fn_call.name not in tools_used:
                                tools_used.append(fn_call.name)

                if event.is_final_response() and event.content:
                    for part in event.content.parts:
                        if hasattr(part, "text") and part.text:
                            answer_text += part.text
    except Exception:
        logger.exception("ADK Agent execution error")
        raise HTTPException(
            status_code=500,
            detail="The AI agent encountered an error while processing your request.",
        )

    if not answer_text:
        answer_text = "I could not generate a response. Please try again."

    async def _distill_memory_bg(uid: str, sid: str) -> None:
        try:
            updated_session = await _session_service.get_session(
                app_name=APP_NAME, user_id=uid, session_id=sid
            )
            if updated_session:
                await _memory_service.add_session_to_memory(updated_session)
        except Exception:
            logger.debug("Background memory distillation skipped", exc_info=True)

    asyncio.create_task(_distill_memory_bg(user_id, session.id))

    return QueryResponse(
        answer=answer_text,
        session_id=session.id,
        tools_used=tools_used,
    )


class ManualMemoryRequest(BaseModel):
    content: str
    memory_type: str = "preference"


@app.get("/chat/sessions")
async def get_chat_sessions(current_user: dict = Depends(get_current_user)):
    """List persistent chat sessions belonging to the authenticated user."""
    sessions = await asyncio.to_thread(
        list_user_chat_sessions, current_user["user_id"], APP_NAME
    )
    return {"sessions": sessions}


@app.get("/chat/sessions/{session_id}/messages")
async def get_chat_session_messages(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Return ordered user/assistant messages for a persisted chat session."""
    messages = await asyncio.to_thread(
        get_user_chat_messages, current_user["user_id"], session_id, APP_NAME
    )
    return {"session_id": session_id, "messages": messages}


@app.delete("/chat/sessions/{session_id}")
async def remove_chat_session(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a persisted chat session and all of its events."""
    deleted = await asyncio.to_thread(
        delete_user_chat_session, current_user["user_id"], session_id, APP_NAME
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return {"success": True, "session_id": session_id}


@app.get("/memories")
async def get_memories(current_user: dict = Depends(get_current_user)):
    """List all long-term semantic memories stored for the authenticated user."""
    memories = await asyncio.to_thread(list_user_memories, current_user["user_id"])
    return {"memories": memories}


@app.post("/memories")
async def create_memory(
    request: ManualMemoryRequest,
    current_user: dict = Depends(get_current_user),
):
    """Manually add a persistent user preference, fact, or summary memory."""
    try:
        memory = await asyncio.to_thread(
            add_manual_memory,
            current_user["user_id"],
            request.content,
            request.memory_type,
        )
        return {"success": True, "memory": memory}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/memories/{memory_id}")
async def remove_memory(
    memory_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a specific long-term memory belonging to the authenticated user."""
    deleted = await asyncio.to_thread(
        delete_user_memory, current_user["user_id"], memory_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found.")
    return {"success": True, "memory_id": memory_id}


@app.delete("/memories")
async def clear_memories(current_user: dict = Depends(get_current_user)):
    """Clear all long-term semantic memories for the authenticated user."""
    deleted_count = await asyncio.to_thread(
        delete_all_user_memories, current_user["user_id"]
    )
    return {"success": True, "deleted_count": deleted_count}


@app.websocket("/ws/voice")
async def voice_websocket(
    websocket: WebSocket,
    token: str = Query(default=""),
    session_id: str = Query(default=""),
):
    """Real-time bidirectional Gemini Live voice endpoint with full RAG, Graph & Memory parity."""
    if not token:
        await websocket.close(code=4401, reason="Missing authentication token.")
        return

    try:
        payload = decode_access_token(token)
        email = payload.get("email")
        sub = payload.get("sub")
        if email and sub:
            user = {
                "id": sub,
                "email": email,
                "full_name": payload.get("full_name", email),
                "user_id": email,
            }
        else:
            user = None
    except Exception as exc:
        logger.warning("Voice WebSocket auth failed: %s", exc)
        user = None

    if not user:
        await websocket.close(code=4401, reason="Invalid or expired token.")
        return

    await websocket.accept()
    raw_sid = (session_id or "").strip()
    sid = str(uuid.uuid4()) if raw_sid.lower() in {"", "null", "undefined"} else raw_sid
    await handle_voice_websocket(
        websocket=websocket,
        user=user,
        session_id=sid,
        app_name=APP_NAME,
        session_service=_session_service,
        memory_service=_memory_service,
    )


class EnvSettingsUpdateRequest(BaseModel):
    values: dict[str, str | None] = {}
    persist_to_env: bool = False


def _evaluate_connection_statuses() -> dict[str, str]:
    gemini_status = "ready" if bool(config.GOOGLE_API_KEY) else "unconfigured"

    if not config.DATABASE_URL:
        postgres_status = "unconfigured"
    else:
        try:
            get_vector_store_stats()
            postgres_status = "ready"
        except Exception:
            postgres_status = "error"

    if not (config.NEO4J_URI and config.NEO4J_PASSWORD):
        neo4j_status = "unconfigured"
    else:
        try:
            g_stats = get_graph_stats()
            neo4j_status = g_stats.get("status", "ready")
        except Exception:
            neo4j_status = "error"

    return {
        "gemini": gemini_status,
        "postgres": postgres_status,
        "neo4j": neo4j_status,
    }


@app.get("/settings/env")
def get_environment_settings():
    """
    Return all connection environment variables, their current source ('default' vs 'custom'),
    default fallback previews, documentation anchor links, and live connection statuses.
    """
    return {
        "success": True,
        "variables": get_env_settings_payload(),
        "connections": _evaluate_connection_statuses(),
        "docs_url": config.DOCS_BASE_URL,
    }


@app.post("/settings/env")
def update_environment_settings(request: EnvSettingsUpdateRequest):
    """
    Update connection environment variables manually from the UI.
    Any variable left blank automatically falls back to the default value.
    """
    variables = update_runtime_config(
        values=request.values,
        persist_to_env=request.persist_to_env,
    )
    reset_genai_client()
    reset_neo4j_schema_flag()
    root_agent.model = config.AGENT_MODEL
    reload_database_connections()

    return {
        "success": True,
        "message": (
            "Environment variables applied and saved to .env (blank fields using default fallback)."
            if request.persist_to_env
            else "Environment variables applied (blank fields automatically fell back to default)."
        ),
        "variables": variables,
        "connections": _evaluate_connection_statuses(),
    }


@app.post("/settings/env/reset")
def reset_environment_settings():
    """
    Reset all environment variables back to their default (.env / built-in) values.
    """
    variables = reset_runtime_config()
    reset_genai_client()
    reset_neo4j_schema_flag()
    root_agent.model = config.AGENT_MODEL
    reload_database_connections()

    return {
        "success": True,
        "message": "All environment variables reset to default values.",
        "variables": variables,
        "connections": _evaluate_connection_statuses(),
    }


# ---------------------------------------------------------------------------
# RAG Evaluation & LangSmith Observability
# ---------------------------------------------------------------------------


class GenerateDatasetRequest(BaseModel):
    num_questions: int = 5


class EvalCaseInput(BaseModel):
    id: str | None = None
    question: str
    expected_answer: str = ""
    expected_sources: list[str] = []
    expected_tools: list[str] = []


class RunEvaluationRequest(BaseModel):
    dataset_name: str = "adk-rag-eval-dataset"
    experiment_prefix: str = "adk-rag-eval"
    examples: list[EvalCaseInput]


@app.post("/evals/generate-dataset")
async def generate_eval_dataset(
    request: GenerateDatasetRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Generate a synthetic Golden Dataset of grounded Q&A test cases from the
    current user's indexed Neon pgvector chunks and Neo4j knowledge graph.
    """
    user_id = current_user["user_id"]
    try:
        examples = await asyncio.to_thread(
            generate_synthetic_dataset,
            user_id=user_id,
            num_questions=request.num_questions,
        )
        return {
            "success": True,
            "examples": examples,
            "count": len(examples),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to generate evaluation dataset")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate evaluation dataset: {str(exc)[:180]}",
        ) from exc


@app.post("/evals/run")
async def execute_rag_evaluation(
    request: RunEvaluationRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Run the ADK Agentic RAG pipeline on the provided test cases, score each
    response with Gemini 2.5 Flash (LLM-as-a-Judge) + deterministic checks,
    and optionally sync results & traces to LangSmith.
    """
    user_id = current_user["user_id"]
    if not request.examples:
        raise HTTPException(status_code=400, detail="At least one evaluation test case is required.")

    examples_payload = [ex.model_dump() for ex in request.examples if ex.question.strip()]
    if not examples_payload:
        raise HTTPException(status_code=400, detail="All provided test cases have empty questions.")

    try:
        run_record = await run_evaluation(
            user_id=user_id,
            examples=examples_payload,
            dataset_name=request.dataset_name.strip() or "adk-rag-eval-dataset",
            experiment_prefix=request.experiment_prefix.strip() or "adk-rag-eval",
        )
        return {
            "success": True,
            "run": run_record,
        }
    except Exception as exc:
        logger.exception("Evaluation run failed")
        raise HTTPException(
            status_code=500,
            detail=f"Evaluation run failed: {str(exc)[:180]}",
        ) from exc


@app.get("/evals/runs")
async def list_eval_runs(current_user: dict = Depends(get_current_user)):
    """
    Return LangSmith configuration status and recent RAG evaluation runs
    for the authenticated user.
    """
    user_id = current_user["user_id"]
    return {
        "success": True,
        "langsmith_configured": is_langsmith_configured(),
        "tracing_enabled": is_tracing_enabled(),
        "project": config.LANGSMITH_PROJECT,
        "judge_model": (config.GRAPH_EXTRACTION_MODEL or "").strip() or "gemini-2.5-flash",
        "runs": get_eval_runs(user_id),
    }


# ---------------------------------------------------------------------------
# Diagnostics & Client Error Logging
# ---------------------------------------------------------------------------


class ClientLogRequest(BaseModel):
    level: str = Field(default="ERROR", max_length=16)
    source: str = Field(default="frontend", max_length=64)
    message: str = Field(..., min_length=1, max_length=2000)
    stack: str | None = Field(default=None, max_length=8000)
    route: str | None = Field(default=None, max_length=256)
    session_id: str | None = Field(default=None, max_length=128)
    request_id: str | None = Field(default=None, max_length=64)
    extra: dict | None = None


@app.post("/logs/client")
async def ingest_client_log(payload: ClientLogRequest, request: Request):
    """Persist structured frontend browser/UI/AudioWorklet error reports."""
    client_logger = logging.getLogger(f"frontend.{_sanitize_log_value(payload.source)}")
    lvl_name = (payload.level or "ERROR").upper()
    lvl = getattr(logging, lvl_name, logging.ERROR)
    if lvl < logging.INFO:
        lvl = logging.INFO

    req_id = payload.request_id or request_id_var.get()
    sid = payload.session_id or "-"
    uid = user_id_var.get()

    with bind_log_context(request_id=req_id, user_id=uid, session_id=sid, channel="frontend"):
        msg = _sanitize_log_value(payload.message)
        if payload.route:
            msg = f"[{_sanitize_log_value(payload.route)}] {msg}"
        if payload.stack:
            msg = f"{msg}\n{_sanitize_log_value(payload.stack)}"
        client_logger.log(lvl, msg, extra={"extra_data": payload.extra or {}})

    return {"success": True, "request_id": req_id}


@app.get("/logs/recent")
async def get_recent_logs(
    level: str | None = Query(default=None, description="Filter by log level (INFO, WARNING, ERROR)"),
    request_id: str | None = Query(default=None, description="Filter by X-Request-ID"),
    channel: str | None = Query(default=None, description="Filter by channel (http, ws_voice, frontend, ingest)"),
    errors_only: bool = Query(default=False, description="Read from errors.jsonl only"),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: dict = Depends(get_current_user),
):
    """Return recent structured JSONL logs for debugging and failure tracing."""
    entries = read_recent_logs(
        level=level,
        request_id=request_id,
        channel=channel,
        limit=limit,
        errors_only=errors_only,
    )
    return {
        "success": True,
        "count": len(entries),
        "logs": entries,
    }


