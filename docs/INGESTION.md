---
tags:
  - Ingestion
  - Docling
  - pgvector
  - Neo4j
  - Pipeline
---

# Ingestion Pipeline

The 5-step dual ingestion pipeline converts raw uploaded files into both **searchable `768`-dimensional vector chunks in Neon PostgreSQL (`pgvector`)** and **structured entities and relationships in the Neo4j Knowledge Graph**, while streaming real-time step progress to the UI.

!!! tip "Lossless Layout & Multimodal Extraction"
    PDF, Office, HTML, and image files are processed through **IBM Docling** and **Gemini Vision** (`gemini-2.5-flash`) so tables, headings, and visual diagrams remain intact during semantic chunking.

!!! warning "Large Batch Rate Limits"
    Uploading many large PDFs simultaneously triggers batched `gemini-embedding-001` and `gemini-2.5-flash` graph extraction calls—if you hit free-tier RPM limits, split batches into 3–5 files at a time.

---

## 5-Step Dual Ingestion Overview

![5-Step Dual Ingestion Architecture](assets/ingestion_pipeline_architecture.svg)

---

## Dual-Pane Live Extraction Showcase (`v2.7.0`)

During **Step 1**, the **Ingestion Pipeline** tab (`IngestionTab.jsx` → `ExtractionShowcase.jsx`) opens a synchronized two-pane inspector:

| Pane | Component | Real-Time Behavior |
|------|-----------|--------------------|
| **Left Pane — Document Highlight** | `GET /ingest/preview/page/{document_id}/{page_num}` + `<svg>` overlay | Renders each `144 DPI` PDF page PNG with color-coded bounding-box highlights (**Cyan** = Text, **Purple** = Table, **Amber** = Figure) and an animated scan beam while extracting (or clickable source blocks for non-PDFs). |
| **Right Pane — Extracted Page Text** | `GET /ingest/progress` (`extraction_preview.pages`) | Streams the extracted Markdown, tables, and character/region counts for the active page, with `Prev / Next` navigation, an **Auto-follow** toggle, **Copy**, and click-to-sync highlighting. |

![Dual-Pane Live Extraction Showcase](assets/screenshots/04-ingestion-dual-pane-live-v270.png)

![Dual-Pane Click-to-Sync Highlight](assets/screenshots/04b-ingestion-dual-pane-sync-v270.png)

---

## Redundant & Updated File Upload Handling (`v2.1.1`)

After Step 2, `ingest_document` computes a normalized **SHA-256 content fingerprint** (`hashlib.sha256(re.sub(r"\s+", " ", text.strip()).encode("utf-8")).hexdigest()`) and calls `find_existing_user_document(...)` in `app/rag_store.py` to handle all three redundant/updated upload scenarios automatically:

| Scenario | Condition | `ingest_action` | Pipeline Behavior | UI Badge |
|----------|-----------|-----------------|-------------------|----------|
| **1. Exact Same File Re-Uploaded** | `same filename` + `same content_hash` | `"unchanged"` | Skips redundant Gemini embedding & Neo4j extraction calls, fast-completes Step 5, and returns existing document counts. | `Skipped (Already Indexed)` |
| **2. Same Content, Different Filename** | `different filename` + `same content_hash` | `"duplicate_content"` | Prevents duplicate vector chunks and duplicate graph triples from polluting retrieval; references `duplicate_of`. | `Skipped (Duplicate of <filename>)` |
| **3. Updated Version of Existing File** | `same filename` + `different content_hash` | `"updated"` | Atomically deletes the previous version from Neon PostgreSQL (`delete_document_chunks`) and Neo4j (`delete_document_from_graph`), then indexes the new version through Steps 3–5. | `Updated Version` |
| **4. Brand-New Document** | No filename or content hash match | `"created"` | Runs the full 5-step dual ingestion pipeline and stores `content_hash` in `documents.metadata`. | `Indexed (New)` |

---

## Step 1: Lossless Docling, Multimodal Vision & Format-Specific Extraction (`app/parsers.py`)

`extract_text(file_path)` uses **IBM Docling (`docling.document_converter.DocumentConverter`)** combined with **Gemini 2.5 Flash Multimodal Vision (`v2.3.3`)** and lossless format-specific extractors so zero text, tables, embedded figures/diagrams, headers, footers, or speaker notes are lost:

- **Eliminating `<!-- image -->` Content Loss (`v2.3.3`)**:
  - Docling is initialized with `PdfPipelineOptions(do_ocr=True, do_table_structure=True, generate_picture_images=True, images_scale=2.0)` and `export_to_markdown(traverse_pictures=True)`.
  - Every embedded figure, chart, diagram, or screenshot across `.pdf`, `.docx`, and `.pptx` is extracted, filtered to skip tiny decorative icons (`< 48px`), and transcribed via **Gemini 2.5 Flash Vision** (`_transcribe_image_with_gemini`) into structured Markdown text, tables, and component relationships, replacing each `<!-- image -->` placeholder in-place.

| Extension | Library | Extraction Details |
|-----------|---------|--------------------|
| `.pdf` | `docling` (`DocumentConverter`) + `pymupdf` (`fitz`) + Gemini Vision | Converts multi-column layouts, headings, tables, and embedded figures/diagrams into structured Markdown via Docling TableFormer + Gemini Vision, reconciled page-by-page with PyMuPDF (`page.get_text("text", sort=True)` + `page.find_tables()`). |
| `.docx` | `docling` + `python-docx` + Gemini Vision | Preserves document order across headings (`#`, `##`, `###`), paragraphs, all Word tables (`w:tbl` as Markdown tables), section headers/footers, and embedded figures. |
| `.xlsx`, `.xls` | `docling` + `openpyxl` | Loads workbook with `data_only=True` and formats every sheet as a GitHub-Flavored Markdown table under `## [Sheet: Name]`. |
| `.pptx` | `docling` + `python-pptx` + Gemini Vision | Recursively extracts text frames, grouped shapes (`shape.shapes`), slide tables (`shape.has_table` as Markdown tables), speaker notes (`notes_slide`), and embedded slide diagrams/images. |
| `.html`, `.htm` | `docling` + `HTMLParser` | Converts HTML headings, lists, and `<table>` elements into structured Markdown. |
| `.csv` | `csv` + Markdown formatter | Converts CSV rows into a structured Markdown table with column headers. |
| `.txt`, `.md`, `.json`, `.xml`, `.log` | Built-in `open()` | Reads UTF-8 text directly without truncation. |

---

## Step 2: Structure & Table-Aware Semantic Chunking (`app/chunking.py`)

Instead of slicing text at arbitrary character offsets (which breaks sentences and tables mid-thought), `chunk_text(text, chunk_size=1200, overlap=200)` preserves document structure:

1. **Line Normalization**: Converts `\r\n` to `\n` and collapses 3+ consecutive newlines into `\n\n`.
2. **Paragraph & Header Segmentation**: Splits along paragraph breaks (`\n\n`) and Markdown headings (`#`, `##`, `###`).
3. **Greedy Paragraph Packing**: Accumulates complete paragraphs into the current chunk as long as total length remains $\le 1200$ characters.
4. **Markdown Table Header Preservation (`_split_markdown_table_block`)**: If a Markdown table exceeds `1200` characters, splits cleanly along row boundaries (`\n`) and repeats the table header row (`| Col 1 | Col 2 |\n| --- | --- |`) at the top of each continuation chunk.
5. **Sentence-Boundary Fallback**: If a single prose paragraph exceeds `1200` characters, splits along sentence boundaries (`(?<=[.!?])\s+`).
6. **Contextual Overlap**: Carries the trailing `200` characters of chunk $i$ into the start of chunk $i+1$ so concepts spanning chunk boundaries remain intact.

---

## Step 3: Batched Gemini Embedding Generation (`app/embeddings.py`)

`get_embeddings_batch(texts, batch_size=50)` generates `768`-dimensional vectors for all chunks using `gemini-embedding-001`:

```python
response = client.models.embed_content(
    model="gemini-embedding-001",
    contents=batch,
    config=types.EmbedContentConfig(output_dimensionality=768),
)
```

Batching up to `50` chunks per API request significantly reduces ingestion latency compared to sequential per-chunk calls.

---

## Step 4: Neon PostgreSQL Vector + Full-Text Indexing (`app/rag_store.py`)

`add_document_chunks(...)` inserts the document metadata into `documents` and bulk-inserts all chunks into `document_chunks` using `psycopg2.extras.execute_values`:

- **Vector Index (`pgvector` HNSW)**: Indexes `embedding vector_cosine_ops` for fast cosine similarity search.
- **Full-Text Index (PostgreSQL GIN)**: Indexes `to_tsvector('english', content)` for keyword and phrase matching.

---

## Step 5: Neo4j Knowledge Graph Extraction (`app/graph_store.py`)

`add_document_to_graph(...)` extracts domain entities and factual relationships from the chunks and merges them into Neo4j:

1. **Structured LLM Extraction**:
   - Sends batches of `4` chunks to `gemini-2.5-flash` configured with `response_mime_type="application/json"` and `response_schema=ChunkGraphExtraction`.
   - Extracts canonical `ExtractedEntity` nodes (`name`, `category`, `description`) and `ExtractedRelationship` edges (`source`, `target`, `relation_type`, `fact`).
2. **Neo4j Cypher Persistence**:
   - Creates/merges the `(:Document {id: user_id::document_id})` node.
   - Merges each `(:Entity {id: user_id::lower(name)})` node and links `(e)-[:MENTIONED_IN]->(d)`.
   - Merges directed `(source:Entity)-[:RELATES_TO {relation_type, document_id, user_id}]->(target:Entity)` edges storing the supporting `fact`.
3. **Metadata Sync**:
   - Updates `documents.entities_count` and `documents.relationships_count` in Neon PostgreSQL so the **Documents** tab displays accurate counts for every file.

---

## Live Per-User & Multi-Document Progress Tracking (`app/ingest.py`)

When a user selects multiple files in `UploadTab.jsx`, `App.jsx` orchestrates sequential batch ingestion (`doc_index = 1..N`, `total_docs = N`) so each document runs through Steps 1–5 (`0%` → `100%`) cleanly.

During ingestion, `ingest_document(file_path, filename, user_id, doc_index, total_docs)` updates `_ingestion_progress[user_id]` before and after each of the 5 stages. The frontend polls `GET /ingest/progress` every `450ms` while an upload is active, receiving:

```json
{
  "state": "running",
  "filename": "ADK_Architecture_Brief.md",
  "doc_index": 2,
  "total_docs": 2,
  "current_step": 5,
  "step_name": "Neo4j Knowledge Graph Extraction",
  "message": "Extracting domain entities & relationships with Gemini into Neo4j…",
  "step_outputs": {
    "1": "Extracted 1,142 characters from ADK_Architecture_Brief.md",
    "2": "Created 2 overlapping semantic chunks",
    "3": "Generated 2 × 768-dim embedding vectors",
    "4": "Indexed 2 chunks in Neon pgvector + FTS"
  }
}
```
