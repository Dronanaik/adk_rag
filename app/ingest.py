import hashlib
import logging
from pathlib import Path
import re
import time
import uuid
from typing import Any

from app.chunking import chunk_text
from app.embeddings import embed_texts
from app.graph_store import add_document_to_graph, delete_document_from_graph
from app.logging_config import bind_log_context
from app.parsers import extract_text
from app.rag_store import (
    add_document_chunks,
    delete_document_chunks,
    find_existing_user_document,
    update_document_graph_counts,
)

logger = logging.getLogger(__name__)

# In-memory live progress state per user_id
_ingestion_progress: dict[str, dict[str, Any]] = {}
# Bounded per-user rendered page PNG cache: {user_id: {document_id: {page_num: png_bytes}}}
_page_preview_cache: dict[str, dict[str, dict[int, bytes]]] = {}


def get_extraction_page_image(user_id: str, document_id: str, page_num: int) -> bytes | None:
    """Return rendered PNG bytes for a recently extracted document page."""
    return _page_preview_cache.get(user_id, {}).get(document_id, {}).get(page_num)


def _init_extraction_preview(user_id: str, document_id: str, filename: str) -> None:
    """Reset per-user page preview cache and initialize extraction_preview state."""
    _page_preview_cache[user_id] = {document_id: {}}
    ext = Path(filename).suffix.lower().lstrip(".") or "txt"
    prev = _ingestion_progress.get(user_id, {})
    prev["document_id"] = document_id
    prev["extraction_preview"] = {
        "document_id": document_id,
        "filename": filename,
        "file_type": ext,
        "total_pages": 0,
        "active_page": 1,
        "pages": [],
    }
    _ingestion_progress[user_id] = prev


def _record_extraction_page_update(
    user_id: str,
    document_id: str,
    filename: str,
    page_payload: dict[str, Any],
    png_bytes: bytes | None,
) -> None:
    """Update live extraction_preview state and cache page PNGs during Step 1."""
    page_num = int(page_payload.get("page_num", 1))
    total_pages = int(page_payload.get("total_pages", 1))

    if png_bytes is not None:
        user_cache = _page_preview_cache.setdefault(user_id, {})
        if document_id not in user_cache:
            user_cache.clear()
            user_cache[document_id] = {}
        user_cache[document_id][page_num] = png_bytes

    progress = _ingestion_progress.get(user_id)
    if not progress:
        return

    preview = dict(progress.get("extraction_preview") or {})
    pages_list = list(preview.get("pages") or [])
    by_num = {int(p["page_num"]): p for p in pages_list if "page_num" in p}
    by_num[page_num] = page_payload

    preview["document_id"] = document_id
    preview["filename"] = filename
    preview["file_type"] = Path(filename).suffix.lower().lstrip(".") or preview.get("file_type", "txt")
    preview["total_pages"] = max(total_pages, len(by_num))
    preview["active_page"] = page_num
    preview["pages"] = [by_num[k] for k in sorted(by_num.keys())]

    progress["document_id"] = document_id
    progress["extraction_preview"] = preview
    progress["updated_at"] = time.time()
    if page_payload.get("status") == "extracting":
        progress["message"] = (
            f"Extracting page {page_num} of {preview['total_pages']} from {filename}…"
        )


def _update_progress(
    user_id: str,
    *,
    state: str,
    current_step: int,
    step_name: str,
    message: str,
    filename: str = "",
    doc_index: int | None = None,
    total_docs: int | None = None,
    step_outputs: dict[str, str] | None = None,
) -> None:
    prev = _ingestion_progress.get(user_id, {})
    merged_outputs = dict(prev.get("step_outputs", {}))
    if step_outputs:
        merged_outputs.update(step_outputs)

    _ingestion_progress[user_id] = {
        "state": state,  # 'running' | 'completed' | 'error' | 'idle'
        "current_step": current_step,  # 1..5
        "step_name": step_name,
        "message": message,
        "filename": filename or prev.get("filename", ""),
        "doc_index": doc_index if doc_index is not None else prev.get("doc_index", 1),
        "total_docs": total_docs if total_docs is not None else prev.get("total_docs", 1),
        "step_outputs": merged_outputs,
        "document_id": prev.get("document_id", ""),
        "extraction_preview": prev.get("extraction_preview"),
        "updated_at": time.time(),
    }


def get_ingestion_progress(user_id: str) -> dict[str, Any]:
    """
    Return the current live ingestion progress for the given user.
    """
    return _ingestion_progress.get(
        user_id,
        {
            "state": "idle",
            "current_step": 0,
            "step_name": "Idle",
            "message": "Ready to ingest documents.",
            "filename": "",
            "doc_index": 1,
            "total_docs": 1,
            "step_outputs": {},
        },
    )


def ingest_document(
    file_path: str,
    filename: str,
    user_id: str,
    doc_index: int = 1,
    total_docs: int = 1,
) -> dict:
    """
    Dual ingestion pipeline with real-time step tracking:
      Step 1: Text extraction from document
      Step 2: Structure-aware semantic chunking
      Step 3: Gemini embedding generation (gemini-embedding-001, 768-dim)
      Step 4: Neon PostgreSQL (pgvector) storage
      Step 5: Neo4j Knowledge Graph entity & relationship extraction
    """
    document_id = str(uuid.uuid4())
    safe_filename = str(filename).replace("\r", "").replace("\n", "")
    _ingestion_progress[user_id] = {
        "step_outputs": {},
        "filename": safe_filename,
        "doc_index": max(1, int(doc_index)),
        "total_docs": max(1, int(total_docs)),
    }

    t0 = time.perf_counter()
    with bind_log_context(user_id=user_id, channel="ingest"):
        logger.info(
            "Ingestion started: file=%s doc_id=%s (%d/%d)",
            safe_filename,
            document_id,
            max(1, int(doc_index)),
            max(1, int(total_docs)),
        )
        try:
            # ── Step 1: Lossless Docling & Format-Aware Extraction ──
            _init_extraction_preview(user_id, document_id, safe_filename)
            _update_progress(
                user_id,
                state="running",
                current_step=1,
                step_name="Lossless Text & Table Extraction (Docling)",
                message=f"Extracting layout-aware Markdown, tables & text from {safe_filename}…",
                filename=safe_filename,
            )
            text = extract_text(
                file_path,
                on_page_update=lambda payload, png: _record_extraction_page_update(
                    user_id, document_id, safe_filename, payload, png
                ),
            )

            if not text.strip():
                raise ValueError("No readable text was found in the document.")

            char_count = len(text)
            _update_progress(
                user_id,
                state="running",
                current_step=2,
                step_name="Structure-Aware Semantic Chunking",
                message=f"Splitting {char_count:,} characters into semantic paragraphs & table-aware chunks…",
                step_outputs={
                    "1": f"Losslessly extracted {char_count:,} characters (Markdown + tables) from {safe_filename}"
                },
            )

            # ── Step 2: Semantic Chunking ──
            chunks = chunk_text(
                text,
                chunk_size=1200,
                overlap=200,
            )
            num_chunks = len(chunks)

            # ── Content-Hash Deduplication & Version Check ──
            normalized_text = re.sub(r"\s+", " ", text.strip())
            content_hash = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
            existing_check = find_existing_user_document(
                user_id=user_id,
                filename=safe_filename,
                content_hash=content_hash,
                character_count=char_count,
                first_chunk_text=chunks[0] if chunks else "",
            )
            exact_match = existing_check.get("exact_match")
            content_match = existing_check.get("content_match")
            filename_matches = existing_check.get("filename_matches") or []

            # Scenario 1: Exact same file (same filename + same content)
            if exact_match:
                # Clean up any extra duplicate rows if legacy duplicates existed
                for extra_doc in filename_matches:
                    extra_id = extra_doc["document_id"]
                    delete_document_chunks(user_id=user_id, document_id=extra_id)
                    try:
                        delete_document_from_graph(user_id=user_id, document_id=extra_id)
                    except Exception:
                        logger.warning("Cleanup warning for extra duplicate %s", extra_id, exc_info=True)

                existing_chunks = int(exact_match.get("chunks") or num_chunks)
                existing_entities = int(exact_match.get("entities") or 0)
                existing_rels = int(exact_match.get("relationships") or 0)
                action_detail = (
                    f"Skipped redundant upload — '{safe_filename}' is already indexed with identical content."
                )
                _update_progress(
                    user_id,
                    state="completed",
                    current_step=5,
                    step_name="Completed (Already Indexed)",
                    message=action_detail,
                    step_outputs={
                        "2": f"Verified {num_chunks} semantic chunks (SHA-256: {content_hash[:12]}…)",
                        "3": f"Reused {existing_chunks} × 768-dim Gemini embeddings (unchanged content)",
                        "4": f"Verified existing Neon pgvector record for {safe_filename}",
                        "5": f"Verified {existing_entities} entities & {existing_rels} relationships in Neo4j",
                    },
                )
                logger.info(
                    "Ingestion skipped (unchanged): file=%s doc_id=%s chunks=%d",
                    safe_filename,
                    exact_match["document_id"],
                    existing_chunks,
                    extra={"duration_ms": (time.perf_counter() - t0) * 1000},
                )
                return {
                    "document_id": exact_match["document_id"],
                    "filename": safe_filename,
                    "chunks_created": existing_chunks,
                    "entities_extracted": existing_entities,
                    "relationships_extracted": existing_rels,
                    "characters_extracted": char_count,
                    "ingest_action": "unchanged",
                    "content_hash": content_hash[:16],
                    "action_detail": action_detail,
                }

            # Scenario 2: Same content uploaded with a different filename
            if content_match:
                existing_fname = content_match["filename"]
                existing_chunks = int(content_match.get("chunks") or num_chunks)
                existing_entities = int(content_match.get("entities") or 0)
                existing_rels = int(content_match.get("relationships") or 0)
                action_detail = (
                    f"Skipped duplicate content — '{safe_filename}' has identical content to '{existing_fname}'."
                )
                _update_progress(
                    user_id,
                    state="completed",
                    current_step=5,
                    step_name="Completed (Duplicate Content)",
                    message=action_detail,
                    step_outputs={
                        "2": f"Matched SHA-256 content hash ({content_hash[:12]}…) with {existing_fname}",
                        "3": f"Skipped redundant embedding — reused {existing_chunks} vectors from {existing_fname}",
                        "4": f"Prevented duplicate vector chunks in Neon PostgreSQL (mapped to {existing_fname})",
                        "5": f"Reused {existing_entities} entities & {existing_rels} relationships in Neo4j",
                    },
                )
                logger.info(
                    "Ingestion skipped (duplicate_content): file=%s duplicate_of=%s",
                    safe_filename,
                    existing_fname,
                    extra={"duration_ms": (time.perf_counter() - t0) * 1000},
                )
                return {
                    "document_id": content_match["document_id"],
                    "filename": safe_filename,
                    "duplicate_of": existing_fname,
                    "chunks_created": existing_chunks,
                    "entities_extracted": existing_entities,
                    "relationships_extracted": existing_rels,
                    "characters_extracted": char_count,
                    "ingest_action": "duplicate_content",
                    "content_hash": content_hash[:16],
                    "action_detail": action_detail,
                }

            # Scenario 3: Updated version of an existing file (same filename, modified content)
            is_updated_version = len(filename_matches) > 0
            replaced_chunks = 0
            if is_updated_version:
                for old_doc in filename_matches:
                    old_id = old_doc["document_id"]
                    replaced_chunks += delete_document_chunks(user_id=user_id, document_id=old_id)
                    try:
                        delete_document_from_graph(user_id=user_id, document_id=old_id)
                    except Exception:
                        logger.warning(
                            "Failed to purge previous graph version %s for %s",
                            old_id,
                            safe_filename,
                            exc_info=True,
                        )
                logger.info(
                    "Purged %d old chunks for updated file=%s",
                    replaced_chunks,
                    safe_filename,
                )

            # ── Step 3: Gemini Embedding Generation ──
            _update_progress(
                user_id,
                state="running",
                current_step=3,
                step_name="Gemini Embedding Generation",
                message=(
                    f"Updating {safe_filename}: generating 768-dim Gemini embeddings for {num_chunks} chunks…"
                    if is_updated_version
                    else f"Generating 768-dim Gemini embeddings for {num_chunks} chunks…"
                ),
                step_outputs={
                    "2": (
                        f"Created {num_chunks} chunks (replaced {replaced_chunks} old chunks from previous version)"
                        if is_updated_version
                        else f"Created {num_chunks} overlapping semantic chunks"
                    )
                },
            )
            embeddings = embed_texts(chunks)

            # ── Step 4: Neon PostgreSQL Vector & Hybrid Storage ──
            _update_progress(
                user_id,
                state="running",
                current_step=4,
                step_name="Neon PostgreSQL Vector & Hybrid Storage",
                message=f"Storing {num_chunks} chunks & vectors in Neon PostgreSQL (pgvector)…",
                step_outputs={"3": f"Generated {len(embeddings)} × 768-dim embedding vectors"},
            )
            number_of_chunks = add_document_chunks(
                user_id=user_id,
                document_id=document_id,
                filename=safe_filename,
                chunks=chunks,
                character_count=char_count,
                precomputed_embeddings=embeddings,
                content_hash=content_hash,
            )

            # ── Step 5: Neo4j Knowledge Graph Extraction ──
            _update_progress(
                user_id,
                state="running",
                current_step=5,
                step_name="Neo4j Knowledge Graph Extraction",
                message="Extracting domain entities & relationships with Gemini into Neo4j…",
                step_outputs={"4": f"Indexed {number_of_chunks} chunks in Neon pgvector + FTS"},
            )

            entities_extracted = 0
            relationships_extracted = 0
            try:
                graph_result = add_document_to_graph(
                    user_id=user_id,
                    document_id=document_id,
                    filename=safe_filename,
                    chunks=chunks,
                )
                entities_extracted = graph_result.get("entities_extracted", 0)
                relationships_extracted = graph_result.get("relationships_extracted", 0)

                if entities_extracted > 0 or relationships_extracted > 0:
                    update_document_graph_counts(
                        user_id=user_id,
                        document_id=document_id,
                        entity_count=entities_extracted,
                        relationship_count=relationships_extracted,
                    )
            except Exception:
                logger.warning(
                    "Knowledge Graph ingestion warning for %s",
                    safe_filename,
                    exc_info=True,
                )

            ingest_action = "updated" if is_updated_version else "created"
            action_detail = (
                f"Updated '{safe_filename}' — replaced previous version in Neon PostgreSQL and Neo4j."
                if is_updated_version
                else f"Indexed new document '{safe_filename}' into Neon PostgreSQL and Neo4j."
            )

            _update_progress(
                user_id,
                state="completed",
                current_step=5,
                step_name="Completed",
                message=action_detail,
                step_outputs={
                    "5": f"Extracted {entities_extracted} entities & {relationships_extracted} relationships in Neo4j"
                },
            )

            logger.info(
                "Ingestion completed: file=%s action=%s chunks=%d entities=%d rels=%d",
                safe_filename,
                ingest_action,
                number_of_chunks,
                entities_extracted,
                relationships_extracted,
                extra={"duration_ms": (time.perf_counter() - t0) * 1000},
            )

            return {
                "document_id": document_id,
                "filename": safe_filename,
                "chunks_created": number_of_chunks,
                "entities_extracted": entities_extracted,
                "relationships_extracted": relationships_extracted,
                "characters_extracted": char_count,
                "ingest_action": ingest_action,
                "content_hash": content_hash[:16],
                "action_detail": action_detail,
            }

        except Exception:
            logger.exception(
                "Ingestion failed for file=%s doc_id=%s",
                safe_filename,
                document_id,
            )
            _update_progress(
                user_id,
                state="error",
                current_step=_ingestion_progress.get(user_id, {}).get("current_step", 1),
                step_name="Failed",
                message="Document ingestion failed. Please verify the file and try again.",
                filename=safe_filename,
            )
            raise
