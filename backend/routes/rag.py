"""Router for the knowledge base (RAG) endpoints.

Endpoints:
- ``POST /api/rag/collections`` — Create a collection.
- ``GET /api/rag/collections`` — List collections.
- ``GET /api/rag/collections/embedding-compatibility`` — Classify collections by embedding-model compatibility.
- ``POST /api/rag/collections/{name}/reindex`` — Reindex a collection with the current embedding model.
- ``DELETE /api/rag/collections/{name}`` — Delete a collection.
- ``POST /api/rag/collections/{name}/files`` — Upload files (extract text, chunk and store).
- ``POST /api/rag/collections/{name}/urls`` — Add a web page (fetch, chunk, store and keep URL+HTML in metadata).
- ``GET /api/rag/collections/{name}/chunks/{chunk_id}`` — Get one chunk text (citation modal).

All responses follow the unified contract (``contract.py``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from typing import Any, AsyncIterator, Callable

import httpx
from chromadb.errors import NotFoundError
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Ensure project root for absolute imports
# ---------------------------------------------------------------------------
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(_current_dir))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.utils.chunking import chunk_file_content, stable_chunk_id
from backend.agent.utils.contract import (
    make_error_response,
    make_success_response,
    validate_response,
    zero_usage,
)
from backend.agent.utils.rag_helpers import (
    INTERNAL_COLLECTIONS,
    MAX_BYTES,
    MAX_FILES,
    MAX_VIDEO_BYTES,
    fetch_url_content,
    reindex_collection,
    validar_nombre_coleccion,
)
from backend.agent.utils.vector_db import (
    VectorDB,
    get_vector_db,
    split_char_batches,
)
from backend.routes.file_text_extractor import (
    ExtractionResult,
    extract_text_from_bytes,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rag", tags=["rag"])

# --- In-flight file uploads (cancel support) ---
# upload_id -> {"cancelled": bool, "disconnected": bool, "collection": str}.
# Entries are removed when the upload stream ends.
_UPLOADS: dict[str, dict[str, Any]] = {}
# (collection, upload_id) -> timestamp. Cancels that arrived before their
# upload handler started (the multipart body was still uploading, so the
# id was not registered yet). Consumed when the matching upload starts;
# entries expire after an hour.
_PRE_CANCELLED: dict[tuple[str, str], float] = {}

# ── Request models ────────────────────────────────────────────────────────


class CreateCollectionRequest(BaseModel):
    """Request to create a collection."""

    name: str
    description: str | None = None


class AddUrlRequest(BaseModel):
    """Request to add a web page to a collection."""

    url: str
    # Any: se validan manualmente en _resolve_chunking para devolver
    # errores en español dentro del contrato (en vez del 422 de Pydantic).
    chunk_size: Any = None
    overlap: Any = None


class UpdateCollectionRequest(BaseModel):
    """Request to rename a collection and/or update its description."""

    new_name: str | None = None
    description: str | None = None


DEFAULT_CHUNK_SIZE = 4000
DEFAULT_OVERLAP = 400
MIN_CHUNK_SIZE = 4000
MIN_OVERLAP = 400
# Un chunk real mide como máximo chunk_size + 2 * overlap (overlap
# inteligente hacia ambos lados). 25000 caracteres ≈ 8192 tokens
# (ventana del modelo de embeddings a ~3 chars/token).
MAX_CHUNK_TOTAL_CHARS = 25000


def _parse_chunk_int(value: Any, default: int, name: str) -> int | str:
    """Parse one chunking param, accepting int or numeric string.

    Args:
        value: Raw value (None = default).
        default: Default when ``value`` is None.
        name: ``"chunk"`` or ``"overlap"`` (used in the error message).

    Returns:
        Parsed int, or an error message (str) in Spanish if invalid.
    """
    if value is None:
        return default
    if isinstance(value, bool):
        pass  # falls through to the integer error below
    elif isinstance(value, int):
        return value
    elif isinstance(value, str):
        try:
            return int(value.strip())
        except (ValueError, AttributeError):
            pass
    if name == "chunk":
        return "El tamaño de chunk debe ser un entero mayor o igual a 4000."
    return "El overlap debe ser un entero mayor o igual a 400."


def _resolve_chunking(chunk_size: Any, overlap: Any) -> tuple[int, int] | str:
    """Resolve and validate chunking params, falling back to defaults.

    Args:
        chunk_size: Desired chunk size in chars (None = default).
        overlap: Desired overlap in chars (None = default).

    Returns:
        ``(chunk_size, overlap)`` tuple, or an error message (str) if invalid.
    """
    size = _parse_chunk_int(chunk_size, DEFAULT_CHUNK_SIZE, "chunk")
    if isinstance(size, str):
        return size
    if size < MIN_CHUNK_SIZE:
        return "El tamaño de chunk debe ser un entero mayor o igual a 4000."
    ov = _parse_chunk_int(overlap, DEFAULT_OVERLAP, "overlap")
    if isinstance(ov, str):
        return ov
    if ov < MIN_OVERLAP:
        return "El overlap debe ser un entero mayor o igual a 400."
    if size + 2 * ov > MAX_CHUNK_TOTAL_CHARS:
        return (
            "El chunk total (tamaño + 2 × overlap) no puede superar "
            "25.000 caracteres (ventana del modelo de embeddings)."
        )
    return (size, ov)


# ── Endpoints ─────────────────────────────────────────────────────────────


@router.post("/collections")
async def create_collection(req: CreateCollectionRequest) -> dict:
    """Create a new vector collection.

    Args:
        req: Body with ``name`` (required) and ``description`` (optional).

    Returns:
        Contract with the created collection data.
    """
    try:
        error = validar_nombre_coleccion(req.name)
        if error:
            return make_error_response(message=error)

        db = get_vector_db()
        metadata = {}
        if req.description:
            metadata["description"] = req.description

        db.create_collection(req.name, metadata=metadata)
        info = db.get_collection_info(req.name)
        return validate_response(
            make_success_response(
                message=f"Colección '{req.name}' creada.",
                data=info,
                usage=zero_usage(),
            )
        )
    except ValueError:
        return make_error_response(
            message=f"La colección '{req.name}' ya existe."
        )
    except Exception:
        logger.exception("Error creando colección")
        return make_error_response(message="No se pudo crear la colección.")


@router.get("/collections")
async def list_collections() -> dict:
    """List all available collections.

    Returns:
        Contract with the list of collections (name, metadata, count).
        Excludes internal collections (agent_conversations, help).
    """
    try:
        db = get_vector_db()
        collections = db.list_collections()
        result = []
        for c in collections:
            # Skip internal collections
            if c["name"] in INTERNAL_COLLECTIONS:
                continue
            try:
                info = db.get_collection_info(c["name"])
                result.append(info)
            except Exception:
                result.append(c)
        return validate_response(
            make_success_response(
                message="Colecciones listadas.",
                data={"collections": result},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error listando colecciones")
        return make_error_response(message="No se pudieron listar las colecciones.")


@router.get("/collections/embedding-compatibility")
async def get_embedding_compatibility() -> dict:
    """Classify collections by embedding-model compatibility.

    Collections created with an older embedding model hold vectors
    incompatible with the current Gemini Embedding 2 function and must be
    reindexed (``POST /api/rag/collections/{name}/reindex``).

    Returns:
        Contract with the per-collection classification.
    """
    try:
        db = get_vector_db()
        return validate_response(
            make_success_response(
                message="Compatibilidad de embeddings obtenida.",
                data={"collections": db.get_embedding_compatibility()},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error clasificando compatibilidad de embeddings")
        return make_error_response(
            message="No se pudo obtener la compatibilidad de embeddings."
        )


@router.post("/collections/{name}/reindex")
async def reindex_collection_endpoint(name: str) -> dict:
    """Reindex a collection with the current embedding model.

    Reads every stored chunk, embeds everything up front (an embedding
    failure aborts before anything is deleted), recreates the collection
    and re-inserts the chunks. Vectors are regenerated from the texts,
    never converted.

    Args:
        name: Name of the collection to reindex.

    Returns:
        Contract with the reindex report.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)

        db = get_vector_db()
        report = await asyncio.to_thread(reindex_collection, db, name)
        message = (
            f"Colección '{name}' reindexada con el modelo actual "
            f"({report['reindexed']}/{report['documents']} chunk(s))."
        )
        if report["failed_batches"]:
            message += " Algunos lotes fallaron: revisá los logs o volvé a subir las fuentes."
        return validate_response(
            make_success_response(
                message=message,
                data=report,
                usage=zero_usage(),
            )
        )
    except ValueError as exc:
        return make_error_response(message=str(exc))
    except Exception:
        logger.exception("Error reindexando colección")
        return make_error_response(message="No se pudo reindexar la colección.")


@router.patch("/collections/{name}")
async def update_collection(name: str, req: UpdateCollectionRequest) -> dict:
    """Rename a collection and/or update its description.

    Args:
        name: Current collection name.
        req: Body with optional ``new_name`` and ``description``.
            ``description`` set to ``""`` clears it; omitted keeps it.

    Returns:
        Contract with the updated collection data.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)
        if name in INTERNAL_COLLECTIONS:
            return make_error_response(message="Las colecciones internas no se administran desde acá.")

        new_name = (req.new_name or "").strip() or None
        if new_name:
            error = validar_nombre_coleccion(new_name)
            if error:
                return make_error_response(message=error)
            if new_name in INTERNAL_COLLECTIONS:
                return make_error_response(message="Ese nombre está reservado para colecciones internas.")

        if new_name is None and req.description is None:
            return make_error_response(
                message="Nada que actualizar: indicá un nuevo nombre o una descripción."
            )

        db = get_vector_db()
        try:
            db.get_collection(name)
        except (ValueError, NotFoundError):
            return make_error_response(
                message=f"La colección '{name}' no existe."
            )
        try:
            info = db.update_collection(
                name, new_name=new_name, description=req.description
            )
        except ValueError as exc:
            return make_error_response(message=str(exc))
        return validate_response(
            make_success_response(
                message=f"Colección '{name}' actualizada.",
                data=info,
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error actualizando colección")
        return make_error_response(message="No se pudo actualizar la colección.")


@router.delete("/collections/{name}")
async def delete_collection(name: str) -> dict:
    """Delete a collection and all its data.

    Args:
        name: Name of the collection to delete.

    Returns:
        Contract confirming the deletion.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)

        db = get_vector_db()
        try:
            db.get_collection(name)
        except ValueError:
            return make_error_response(
                message=f"La colección '{name}' no existe."
            )
        db.delete_collection(name)
        return validate_response(
            make_success_response(
                message=f"Colección '{name}' eliminada.",
                data={"name": name},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error eliminando colección")
        return make_error_response(message="No se pudo eliminar la colección.")


def _source_of(meta: dict[str, Any] | None) -> tuple[str, str]:
    """Find the source a chunk came from.

    Files carry ``filename`` and web pages ``url``. Chunks with neither
    (collections created by other means) are grouped under ``("other", "")``.

    Args:
        meta: Metadata of the chunk.

    Returns:
        The ``(kind, name)`` of the source.
    """
    meta = meta or {}
    if meta.get("url"):
        return "url", str(meta["url"])
    if meta.get("filename"):
        return "file", str(meta["filename"])
    return "other", ""


def _list_sources_sync(db: VectorDB, name: str) -> list[dict[str, Any]]:
    """Group the chunks of a collection by source (blocking).

    Args:
        db: The vector database.
        name: Collection name.

    Returns:
        One dict per source with its kind, name and number of chunks.
    """
    data = db.get_collection(name).get(include=["metadatas"])
    counts: dict[tuple[str, str], int] = {}
    for meta in data.get("metadatas") or []:
        key = _source_of(meta)
        counts[key] = counts.get(key, 0) + 1
    return [
        {"kind": kind, "name": source, "chunks": chunks}
        for (kind, source), chunks in sorted(counts.items(), key=lambda item: (item[0][0], item[0][1].lower()))
    ]


def _delete_source_sync(db: VectorDB, name: str, kind: str, source: str) -> int:
    """Delete every chunk of one source (blocking).

    Args:
        db: The vector database.
        name: Collection name.
        kind: Kind of the source (file, url or other).
        source: Name of the source.

    Returns:
        The number of deleted chunks.
    """
    data = db.get_collection(name).get(include=["metadatas"])
    ids = [
        chunk_id
        for chunk_id, meta in zip(data.get("ids") or [], data.get("metadatas") or [])
        if _source_of(meta) == (kind, source)
    ]
    if ids:
        db.delete_documents(name, ids)
    return len(ids)


@router.get("/collections/{name}/sources")
async def list_sources(name: str) -> dict:
    """List the sources (files and web pages) of a collection.

    Args:
        name: Collection name.

    Returns:
        Contract with ``sources``: ``[{kind, name, chunks}]``.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)
        if name in INTERNAL_COLLECTIONS:
            return make_error_response(message="Las colecciones internas no se administran desde acá.")

        db = get_vector_db()
        try:
            db.get_collection(name)
        except ValueError:
            return make_error_response(message=f"La colección '{name}' no existe.")

        sources = await asyncio.to_thread(_list_sources_sync, db, name)
        return validate_response(
            make_success_response(
                message=f"{len(sources)} fuente(s) en '{name}'.",
                data={"sources": sources},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error listando fuentes de la colección")
        return make_error_response(message="No se pudieron listar las fuentes.")


def _stored_source_pairs(
    db: VectorDB, name: str, where: dict[str, Any]
) -> set[tuple[Any, str]]:
    """Return the (chunk_number, document) pairs already stored for a source.

    Args:
        db: The vector database.
        name: Collection name.
        where: Metadata filter identifying the source (filename or url).

    Returns:
        Set of (chunk_number, document) pairs stored for that source.
    """
    data = db.get_documents(name, where=where)
    pairs: set[tuple[Any, str]] = set()
    for doc, meta in zip(data.get("documents") or [], data.get("metadatas") or []):
        if isinstance(meta, dict) and isinstance(doc, str):
            pairs.add((meta.get("chunk_number"), doc))
    return pairs


def _get_chunk_sync(db: VectorDB, name: str, chunk_id: str) -> dict[str, Any] | None:
    """Fetch one chunk document with its metadata (blocking).

    Args:
        db: The vector database.
        name: Collection name.
        chunk_id: Chroma id of the chunk.

    Returns:
        Dict with ``{id, document, filename, chunk_number,
        source_number, url}``, or ``None`` when the id is missing.
    """
    data = db.get_collection(name).get(
        ids=[chunk_id], include=["documents", "metadatas"]
    )
    ids = data.get("ids") or []
    if not ids:
        return None
    docs = data.get("documents") or []
    metas = data.get("metadatas") or []
    meta = metas[0] if metas and isinstance(metas[0], dict) else {}
    return {
        "id": ids[0],
        "document": docs[0] if docs and isinstance(docs[0], str) else "",
        "filename": meta.get("filename"),
        "chunk_number": meta.get("chunk_number"),
        "source_number": meta.get("source_number"),
        "url": meta.get("url"),
    }


@router.get("/collections/{name}/chunks/{chunk_id}")
async def get_chunk(name: str, chunk_id: str) -> dict:
    """Get the full text of one chunk (citation modal).

    The rag tool returns reference-only sources so the raw texts never
    reach the agent context; the frontend fetches the text here, on
    demand, when the user opens a citation.

    Args:
        name: Collection name.
        chunk_id: Chroma id of the chunk.

    Returns:
        Contract with the chunk ``{id, document, filename,
        chunk_number, source_number, url}``.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)
        if not (chunk_id or "").strip():
            return make_error_response(message="El id del chunk es obligatorio.")

        db = get_vector_db()
        try:
            db.get_collection(name)
        except ValueError:
            return make_error_response(
                message=f"La colección '{name}' no existe."
            )
        chunk = await asyncio.to_thread(_get_chunk_sync, db, name, chunk_id.strip())
        if chunk is None:
            return make_error_response(message="El chunk no existe en la colección.")
        return validate_response(
            make_success_response(
                message="Chunk obtenido.",
                data=chunk,
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error obteniendo chunk de la colección")
        return make_error_response(message="No se pudo obtener el chunk.")


@router.delete("/collections/{name}/sources")
async def delete_source(name: str, kind: str, source: str = "") -> dict:
    """Delete one source (all its chunks) from a collection.

    Args:
        name: Collection name.
        kind: ``file``, ``url`` or ``other`` (as returned by the listing).
        source: File name or URL of the source (empty for ``other``).

    Returns:
        Contract with the number of deleted chunks.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)
        if name in INTERNAL_COLLECTIONS:
            return make_error_response(message="Las colecciones internas no se administran desde acá.")
        if kind not in ("file", "url", "other"):
            return make_error_response(message="Tipo de fuente inválido.")

        db = get_vector_db()
        try:
            db.get_collection(name)
        except ValueError:
            return make_error_response(message=f"La colección '{name}' no existe.")

        deleted = await asyncio.to_thread(_delete_source_sync, db, name, kind, source)
        if deleted == 0:
            return make_error_response(message="La fuente no existe en la colección.")
        return validate_response(
            make_success_response(
                message=f"Fuente eliminada de '{name}' ({deleted} chunks).",
                data={"deleted": deleted},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error eliminando fuente de la colección")
        return make_error_response(message="No se pudo eliminar la fuente.")


async def _index_media_file(
    db: VectorDB,
    collection: str,
    filename: str,
    content_bytes: bytes,
    media_kind: str,
    resultados: list[dict[str, Any]],
    errores: list[dict[str, Any]],
    should_cancel: Callable[[], bool] | None = None,
    stored_ids: list[str] | None = None,
) -> str | None:
    """Vectorize one media file from its bytes and store the chunks.

    Each chunk is embedded with the multimodal embedding model
    (``embed_multimodal``) from its media bytes plus the extracted
    content (transcription/description). The document stored in Chroma
    holds the placeholder header plus that real content; the vector is
    computed from the final document plus the media objects.

    When ``should_cancel`` returns ``True`` an ``asyncio.CancelledError``
    is raised before storing anything further (media chunks are stored
    in a single call at the end, so a mid-file cancel stores nothing of
    this file).

    Args:
        db: The vector database.
        collection: Target collection name.
        filename: Original file name.
        content_bytes: Raw file bytes.
        media_kind: ``"image"``, ``"audio"`` or ``"video"``.
        resultados: Success list to append to.
        errores: Error list to append to.
        should_cancel: Optional callback; ``True`` cancels the upload.
        stored_ids: Optional list extended with the stored chunk IDs.

    Returns:
        Error message in Spanish, or ``None`` on success.

    Raises:
        asyncio.CancelledError: If ``should_cancel`` returns ``True``.
    """
    from backend.agent.utils.media_rag import (
        MEDIA_DESCRIBE_MODEL,
        MediaRagError,
        build_content_prompt,
        build_media_chunks,
        content_document,
    )

    try:
        chunks = build_media_chunks(filename, content_bytes, media_kind)
    except MediaRagError as exc:
        return str(exc)
    except Exception as exc:
        logger.exception("Error preparando medio %s", filename)
        return f"No se pudo procesar {filename}: {exc}"

    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, Any]] = []
    vectors: list[list[float]] = []
    try:
        for chunk in chunks:
            if should_cancel is not None and should_cancel():
                raise asyncio.CancelledError("upload cancelled by user")
            try:
                _desc_t0 = time.time()
                content = await asyncio.to_thread(
                    db.embed_func.describe_media,
                    build_content_prompt(chunk["media_kind"]),
                    chunk.get("media_parts"),
                    MEDIA_DESCRIBE_MODEL,
                )
                try:
                    from backend.agent.utils.spend_handler import (
                        record_external_usage,
                    )

                    record_external_usage(
                        "transcription", "google", MEDIA_DESCRIBE_MODEL, 1,
                        duration=round(time.time() - _desc_t0, 2),
                    )
                except Exception:
                    pass
            except Exception:
                logger.warning(
                    "No se pudo extraer el contenido de %s (tramo %s): "
                    "se indexa solo el marcador.",
                    filename, chunk.get("segment"),
                )
                content = None
            chunk_text = content_document(chunk["chunk_text"], content)
            vector = await asyncio.to_thread(
                db.embed_func.embed_multimodal,
                chunk_text,
                chunk.get("media_parts"),
            )
            ids.append(chunk["chunk_id"])
            documents.append(chunk_text)
            meta: dict[str, Any] = {
                "source": "file",
                "filename": filename,
                "chunk_number": chunk["chunk_number"],
                "byte_size": chunk["byte_size"],
                "media_kind": chunk["media_kind"],
            }
            if chunk.get("segment"):
                meta["segment_start_s"] = chunk["segment"]["start_s"]
                meta["segment_end_s"] = chunk["segment"]["end_s"]
            metadatas.append(meta)
            vectors.append(vector)
    except Exception as exc:
        logger.exception("Error embebiendo medio %s", filename)
        return f"No se pudieron generar los embeddings de {filename}: {exc}"

    _media_t0 = time.time()
    await asyncio.to_thread(
        db.add_documents, collection, ids=ids, documents=documents,
        metadatas=metadatas, embeddings=vectors,
    )
    _media_duration = round(time.time() - _media_t0, 2)
    try:
        from backend.agent.utils.spend_handler import record_external_usage

        record_external_usage(
            "embedding", "google", db.embed_func.model_name, len(documents),
            duration=_media_duration,
            prompt_tokens=db.embed_func.count_tokens(documents),
        )
    except Exception:
        pass
    if stored_ids is not None:
        stored_ids.extend(ids)
    resultados.append({"filename": filename, "chunks": len(chunks)})
    return None


@router.post("/collections/{name}/files", response_model=None)
async def upload_files(
    request: Request,
    name: str,
    files: list[UploadFile] = File(...),
    chunk_size: str | None = Form(None),
    overlap: str | None = Form(None),
    upload_id: str | None = Form(None),
) -> StreamingResponse | dict:
    """Upload files to a collection: extract text, chunk and store.

    Text documents are chunked by characters (``chunk_size``/``overlap``).
    Images, audio and video are vectorized from their bytes with the
    multimodal embedding model: images produce exactly one chunk (no
    character chunking applies); audio and video are split into
    overlapping time segments (time-based chunking applies). Video uploads
    allow up to 100 MB; other file size limits are unchanged.

    Text files are stored batch by batch (whole chunks, up to 100000
    chars per batch) with at least 60s+2s between embedding batches.
    Each finished batch is persisted and reported as an SSE ``progress``
    event; a ``file`` event announces the precomputed batch count first.
    The stream ends with a ``done`` event (``{processed, errors}``) and
    ``[DONE]``. Retrying the same upload resumes from the first missing
    batch (stable chunk IDs, nothing is re-vectorized).

    The upload can be cancelled with
    ``POST /collections/{name}/uploads/{upload_id}/cancel``: the stream
    stops, only the chunks stored by that upload are deleted, and the
    stream ends with a ``cancelled`` event instead of ``done``. The
    client may send its own ``upload_id`` so cancel works from second
    zero (even before the first ``file`` event); a cancel that arrives
    before the handler started is recorded and the handler exits
    immediately, storing nothing. A client disconnect is also detected:
    the backend stops on its own, keeping partials so a retry resumes.
    The cancel flag is also checked while reading, extracting and
    chunking, so a cancel during the preparation phase stores nothing.

    Args:
        name: Target collection name.
        files: List of files to process.
        chunk_size: Chunk size in chars (optional, default 4000; ignored
            for media files).
        overlap: Overlap in chars (optional, default 400; ignored for
            media files).
        upload_id: Optional client-provided upload identifier (used for
            the cancel endpoint).

    Returns:
        ``StreamingResponse`` with the SSE progress events, or the error
        contract (dict) when the request itself is invalid.
    """
    error = validar_nombre_coleccion(name)
    if error:
        return make_error_response(message=error)

    resolved = _resolve_chunking(chunk_size, overlap)
    if isinstance(resolved, str):
        return make_error_response(message=resolved)
    chunk_size_chars, overlap_chars = resolved

    if len(files) > MAX_FILES:
        return make_error_response(
            message=f"Máximo {MAX_FILES} archivos por request."
        )

    try:
        db = get_vector_db()
        db.get_collection(name)
    except ValueError:
        logger.warning(
            "Validación fallida al acceder a la colección '%s'", name, exc_info=True
        )
        return make_error_response(
            message=f"La colección '{name}' no existe."
        )
    except Exception:
        logger.exception("Error accediendo a la colección '%s'", name)
        return make_error_response(message="No se pudo acceder a la colección.")

    from backend.agent.utils.media_rag import detect_media_kind

    # The client may send its own upload_id so cancel works from second
    # zero (even before the first SSE event). Fall back to a generated one.
    candidate = (upload_id or "").strip()
    if (
        candidate
        and len(candidate) <= 64
        and all(c.isalnum() or c in "-_" for c in candidate)
        and candidate not in _UPLOADS
    ):
        upload_id = candidate
    else:
        upload_id = uuid.uuid4().hex
    upload_state: dict[str, Any] = {
        "cancelled": False,
        "disconnected": False,
        "collection": name,
    }
    _UPLOADS[upload_id] = upload_state

    def _should_stop() -> bool:
        """True when the user cancelled or the client went away."""
        return bool(upload_state["cancelled"] or upload_state["disconnected"])

    async def _stream() -> AsyncIterator[str]:
        """Yield SSE progress events for the file upload."""
        resultados = []
        errores = []
        # IDs newly stored by THIS upload (for cancel cleanup). IDs that
        # already existed (resume skips) are never added here, so a cancel
        # never deletes pre-existing data.
        embedded_ids: list[str] = []
        watcher: asyncio.Task[None] | None = None

        async def _emit_cancelled(filename: str) -> AsyncIterator[str]:
            """Delete this run's chunks and close the stream as cancelled."""
            if embedded_ids:
                try:
                    await asyncio.to_thread(
                        db.delete_documents, name, list(embedded_ids)
                    )
                except Exception:
                    logger.exception("Error borrando chunks cancelados")
            yield f"data: {json.dumps({'type': 'cancelled', 'filename': filename, 'deleted': len(embedded_ids)}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

        async def _watch_disconnect() -> None:
            """Flag client disconnects so the backend stops on its own."""
            try:
                while not upload_state["cancelled"]:
                    await asyncio.sleep(2)
                    try:
                        gone = await request.is_disconnected()
                    except Exception:
                        gone = True
                    if gone:
                        upload_state["disconnected"] = True
                        return
            except asyncio.CancelledError:
                pass

        try:
            # Cancel that arrived before this handler started (the body
            # was still uploading): store nothing and close immediately.
            # Stale entries (older than an hour) are ignored.
            _pre_ts = _PRE_CANCELLED.pop((name, upload_id), None)
            if _pre_ts is not None and time.monotonic() - _pre_ts <= 3600:
                upload_state["cancelled"] = True
            if _should_stop() or await request.is_disconnected():
                if upload_state["cancelled"]:
                    first = (files[0].filename if files else None) or "subida"
                    async for ev in _emit_cancelled(first):
                        yield ev
                # Pure disconnect: keep partials for resume, end quietly.
                return
            watcher = asyncio.create_task(_watch_disconnect())
            for file in files:
                filename = file.filename or "sin_nombre"
                if _should_stop():
                    if upload_state["cancelled"]:
                        async for ev in _emit_cancelled(filename):
                            yield ev
                    # Pure disconnect: keep partials for resume, end quietly.
                    return
                media_kind = detect_media_kind(filename)
                max_bytes = MAX_VIDEO_BYTES if media_kind == "video" else MAX_BYTES

                # Read in capped chunks so huge files are not fully materialized.
                content_buffer = bytearray()
                too_large = False
                while True:
                    if _should_stop():
                        if upload_state["cancelled"]:
                            async for ev in _emit_cancelled(filename):
                                yield ev
                        return
                    chunk = await file.read(
                        min(1024 * 1024, max_bytes - len(content_buffer) + 1)
                    )
                    if not chunk:
                        break
                    content_buffer.extend(chunk)
                    if len(content_buffer) > max_bytes:
                        too_large = True
                        break

                if too_large:
                    errores.append(
                        {
                            "filename": filename,
                            "error": f"Excede el tamaño máximo de {max_bytes // (1024 * 1024)} MB.",
                        }
                    )
                    continue

                content_bytes = bytes(content_buffer)
                if media_kind is not None:
                    # Source-level dedup: same filename already indexed.
                    stored_pairs = await asyncio.to_thread(
                        _stored_source_pairs, db, name, {"filename": filename}
                    )
                    if stored_pairs:
                        resultados.append(
                            {"filename": filename, "chunks": len(stored_pairs)}
                        )
                        continue
                    yield f"data: {json.dumps({'type': 'file', 'filename': filename, 'batches': 1, 'chunks': 1, 'upload_id': upload_id}, ensure_ascii=False)}\n\n"
                    try:
                        media_error = await _index_media_file(
                            db, name, filename, content_bytes, media_kind,
                            resultados, errores,
                            should_cancel=_should_stop,
                            stored_ids=embedded_ids,
                        )
                    except asyncio.CancelledError:
                        if not _should_stop():
                            raise
                        media_error = None
                    if _should_stop():
                        if upload_state["cancelled"]:
                            async for ev in _emit_cancelled(filename):
                                yield ev
                        return
                    if media_error:
                        errores.append({"filename": filename, "error": media_error})
                    yield f"data: {json.dumps({'type': 'progress', 'filename': filename, 'batch': 1, 'total': 1, 'chunks': 1}, ensure_ascii=False)}\n\n"
                    continue

                result: ExtractionResult = await asyncio.to_thread(
                    extract_text_from_bytes, filename, content_bytes
                )
                if _should_stop():
                    if upload_state["cancelled"]:
                        async for ev in _emit_cancelled(filename):
                            yield ev
                    return
                if not result.success:
                    errores.append(
                        {"filename": filename, "error": result.error_detail or "No se pudo procesar."}
                    )
                    continue

                text = (result.text or "").strip()
                if not text:
                    errores.append(
                        {"filename": filename, "error": "No se encontró texto legible."}
                    )
                    continue

                chunks = chunk_file_content(
                    filename, text,
                    chunk_size_chars=chunk_size_chars,
                    overlap_chars=overlap_chars,
                )
                if not chunks:
                    errores.append(
                        {"filename": filename, "error": "No se generaron chunks."}
                    )
                    continue

                ids = [
                    stable_chunk_id(
                        filename, chunk_size_chars, overlap_chars,
                        c["chunk_number"], c["chunk_text"],
                    )
                    for c in chunks
                ]
                documents = [c["chunk_text"] for c in chunks]
                metadatas = [
                    {
                        "source": "file",
                        "filename": filename,
                        "chunk_number": c["chunk_number"],
                        "byte_size": c["byte_size"],
                    }
                    for c in chunks
                ]

                # Source-level dedup by filename: if this file is already
                # indexed (with any chunking), skip it. A strict subset of
                # the expected chunks means a partial upload of this same
                # chunking -> fall through so the batched add resumes it.
                stored_pairs = await asyncio.to_thread(
                    _stored_source_pairs, db, name, {"filename": filename}
                )
                expected_pairs = {
                    (c["chunk_number"], c["chunk_text"]) for c in chunks
                }
                if stored_pairs and (
                    not stored_pairs.issubset(expected_pairs)
                    or len(stored_pairs) >= len(expected_pairs)
                ):
                    resultados.append(
                        {"filename": filename, "chunks": len(stored_pairs)}
                    )
                    continue

                n_batches = len(split_char_batches(documents))
                yield f"data: {json.dumps({'type': 'file', 'filename': filename, 'batches': n_batches, 'chunks': len(chunks), 'upload_id': upload_id}, ensure_ascii=False)}\n\n"

                _upload_t0 = time.time()
                embedded_total = 0
                try:
                    async for prog in db.add_documents_batched(
                        name, ids=ids, documents=documents, metadatas=metadatas,
                        should_cancel=_should_stop,
                    ):
                        embedded_total += prog["embedded"]
                        embedded_ids.extend(prog.get("embedded_ids") or [])
                        yield f"data: {json.dumps({'type': 'progress', 'filename': filename, 'batch': prog['batch'], 'total': prog['total'], 'chunks': prog['chunks']}, ensure_ascii=False)}\n\n"
                except asyncio.CancelledError:
                    if not _should_stop():
                        raise
                    # Explicit user cancel: delete only what THIS upload
                    # stored, keep pre-existing data, and close the stream.
                    # Pure disconnect: keep partials for resume, end quietly.
                    if upload_state["cancelled"]:
                        async for ev in _emit_cancelled(filename):
                            yield ev
                    return
                except Exception as e:
                    logger.exception("Error subiendo tandas de '%s'", filename)
                    errores.append({"filename": filename, "error": str(e)})
                    yield f"data: {json.dumps({'type': 'error', 'message': 'No se pudieron subir los archivos. Reintentá para continuar desde la última tanda guardada.'}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
                _upload_duration = round(time.time() - _upload_t0, 2)
                # Track the embedding-model call in SQLite (one row with the
                # embedded chunk count). Never breaks the upload flow.
                if embedded_total > 0:
                    try:
                        from backend.agent.utils.spend_handler import record_external_usage

                        record_external_usage(
                            "embedding", "google", db.embed_func.model_name, embedded_total,
                            duration=_upload_duration,
                            prompt_tokens=db.embed_func.count_tokens(documents),
                        )
                    except Exception:
                        pass
                resultados.append(
                    {"filename": filename, "chunks": len(chunks)}
                )

            yield f"data: {json.dumps({'type': 'done', 'processed': resultados, 'errors': errores}, ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception("Error subiendo archivos a colección")
            yield f"data: {json.dumps({'type': 'error', 'message': 'No se pudieron subir los archivos.'}, ensure_ascii=False)}\n\n"
        finally:
            if watcher is not None:
                watcher.cancel()
            _UPLOADS.pop(upload_id, None)
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/collections/{name}/uploads/{upload_id}/cancel")
async def cancel_upload(name: str, upload_id: str) -> dict:
    """Cancel an in-flight file upload.

    Sets the cancel flag for ``upload_id``; the upload stream stops
    between batches (1s granularity, even during pacing waits), deletes
    only the chunks stored by that upload, and ends with a ``cancelled``
    SSE event. Pre-existing collection data is never touched.

    If the upload handler has not started yet (the multipart body is
    still uploading, so the id is not registered), the cancel is
    recorded and the handler exits immediately when it starts, storing
    nothing. A client disconnect is also detected (2s granularity):
    the backend stops on its own, keeping partials so a retry resumes
    from the last saved batch.

    Args:
        name: Target collection name.
        upload_id: Upload identifier from the ``file`` SSE event.

    Returns:
        Contract confirming the cancel request (or an error when the
        collection name is invalid or the id belongs to another
        collection's upload).
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)
        state = _UPLOADS.get(upload_id)
        if state is not None and state.get("collection") != name:
            return make_error_response(
                message="Subida no encontrada o ya terminada."
            )
        if state is None:
            # Not started (or already finished): record it so a late
            # starting handler exits immediately instead of uploading
            # everything in the background.
            now = time.monotonic()
            for key, ts in list(_PRE_CANCELLED.items()):
                if now - ts > 3600 or len(_PRE_CANCELLED) > 5000:
                    _PRE_CANCELLED.pop(key, None)
            _PRE_CANCELLED[(name, upload_id)] = now
            return validate_response(
                make_success_response(
                    message="Cancelación registrada.",
                    data={"upload_id": upload_id},
                    usage=zero_usage(),
                )
            )
        state["cancelled"] = True
        return validate_response(
            make_success_response(
                message="Cancelación solicitada.",
                data={"upload_id": upload_id},
                usage=zero_usage(),
            )
        )
    except Exception as e:
        logger.exception("Error cancelando subida '%s'", upload_id)
        return make_error_response(message="No se pudo cancelar la subida.")


@router.post("/collections/{name}/urls")
async def add_url(name: str, req: AddUrlRequest) -> dict:
    """Add a web page to a collection.

    Fetches the content, chunks it like any other data and stores it.
    The URL is stored in the metadata of every chunk.

    Args:
        name: Target collection name.
        req: Body with ``url`` (required), ``chunk_size`` and ``overlap``
            (optional, defaults 500/60).

    Returns:
        Contract with the details of the added page.
    """
    try:
        error = validar_nombre_coleccion(name)
        if error:
            return make_error_response(message=error)

        url = (req.url or "").strip()
        if not url:
            return make_error_response(message="La URL es obligatoria.")

        resolved = _resolve_chunking(req.chunk_size, req.overlap)
        if isinstance(resolved, str):
            return make_error_response(message=resolved)
        chunk_size_chars, overlap_chars = resolved

        db = get_vector_db()
        try:
            db.get_collection(name)
        except ValueError:
            return make_error_response(
                message=f"La colección '{name}' no existe."
            )

        try:
            text, _html = await fetch_url_content(url)
        except ValueError as exc:
            return make_error_response(message=str(exc))
        except httpx.HTTPError:
            logger.exception("Error fetcheando URL %s", url)
            return make_error_response(
                message="No se pudo obtener el contenido de la URL."
            )

        if not text.strip():
            return make_error_response(
                message="No se pudo extraer contenido de la URL."
            )

        chunks = chunk_file_content(
            url, text,
            chunk_size_chars=chunk_size_chars,
            overlap_chars=overlap_chars,
        )
        if not chunks:
            return make_error_response(
                message="No se generaron chunks para la URL."
            )

        # Stable ids (same scheme as file uploads) so re-adding the same
        # page with the same chunking params is detected as duplicate and
        # already-stored chunks are not re-embedded.
        ids = [
            stable_chunk_id(
                url, chunk_size_chars, overlap_chars,
                c["chunk_number"], c["chunk_text"],
            )
            for c in chunks
        ]
        documents = [c["chunk_text"] for c in chunks]
        metadatas = []
        for c in chunks:
            meta: dict[str, Any] = {
                "source": "url",
                "url": url,
                "chunk_number": c["chunk_number"],
                "byte_size": c["byte_size"],
            }
            metadatas.append(meta)

        # Source-level dedup by URL: if this page is already indexed (with
        # any chunking), skip it. A strict subset of the expected chunks
        # means a partial add of this same chunking -> resume below.
        stored_pairs = await asyncio.to_thread(
            _stored_source_pairs, db, name, {"url": url}
        )
        expected_pairs = {(c["chunk_number"], c["chunk_text"]) for c in chunks}
        if stored_pairs and (
            not stored_pairs.issubset(expected_pairs)
            or len(stored_pairs) >= len(expected_pairs)
        ):
            return validate_response(
                make_success_response(
                    message=f"La página ya estaba en '{name}' (sin cambios).",
                    data={
                        "url": url,
                        "chunks": len(stored_pairs),
                        "added": 0,
                        "existing": len(stored_pairs),
                    },
                    usage=zero_usage(),
                )
            )

        existing = await asyncio.to_thread(db.existing_ids, name, ids)
        pending = [
            (doc_id, doc, meta)
            for doc_id, doc, meta in zip(ids, documents, metadatas)
            if doc_id not in existing
        ]

        if pending:
            new_ids = [doc_id for doc_id, _, _ in pending]
            new_documents = [doc for _, doc, _ in pending]
            new_metadatas = [meta for _, _, meta in pending]
            _url_t0 = time.time()
            await asyncio.to_thread(
                db.add_documents, name,
                ids=new_ids, documents=new_documents, metadatas=new_metadatas,
            )
            _url_duration = round(time.time() - _url_t0, 2)
            # Track the embedding-model call in SQLite (one row with the
            # embedded chunk count). Never breaks the flow.
            try:
                from backend.agent.utils.spend_handler import record_external_usage

                record_external_usage(
                    "embedding", "google", db.embed_func.model_name, len(new_documents),
                    duration=_url_duration,
                    prompt_tokens=db.embed_func.count_tokens(new_documents),
                )
            except Exception:
                pass

        if pending:
            message = f"Página web agregada a '{name}'."
        else:
            message = f"La página ya estaba en '{name}' (sin cambios)."
        return validate_response(
            make_success_response(
                message=message,
                data={
                    "url": url,
                    "chunks": len(chunks),
                    "added": len(pending),
                    "existing": len(existing),
                },
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error agregando URL a colección")
        return make_error_response(message="No se pudo agregar la página web.")