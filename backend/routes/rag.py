"""Router for the knowledge base (RAG) endpoints.

Endpoints:
- ``POST /api/rag/collections`` — Create a collection.
- ``GET /api/rag/collections`` — List collections.
- ``GET /api/rag/collections/embedding-compatibility`` — Classify collections by embedding-model compatibility.
- ``POST /api/rag/collections/{name}/reindex`` — Reindex a collection with the current embedding model.
- ``DELETE /api/rag/collections/{name}`` — Delete a collection.
- ``POST /api/rag/collections/{name}/files`` — Upload files (extract text, chunk and store).
- ``POST /api/rag/collections/{name}/urls`` — Add a web page (fetch, chunk, store and keep URL+HTML in metadata).

All responses follow the unified contract (``contract.py``).
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from typing import Any

import httpx
from chromadb.errors import NotFoundError
from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Ensure project root for absolute imports
# ---------------------------------------------------------------------------
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(_current_dir))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.utils.chunking import chunk_file_content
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
from backend.agent.utils.vector_db import VectorDB, get_vector_db
from backend.routes.file_text_extractor import (
    ExtractionResult,
    extract_text_from_bytes,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rag", tags=["rag"])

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


DEFAULT_CHUNK_SIZE = 500
DEFAULT_OVERLAP = 60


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
        return "El tamaño de chunk debe ser un entero mayor a 0."
    return "El overlap debe ser un entero mayor o igual a 0."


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
    if size <= 0:
        return "El tamaño de chunk debe ser un entero mayor a 0."
    ov = _parse_chunk_int(overlap, DEFAULT_OVERLAP, "overlap")
    if isinstance(ov, str):
        return ov
    if ov < 0:
        return "El overlap debe ser un entero mayor o igual a 0."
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
) -> str | None:
    """Vectorize one media file from its bytes and store the chunks.

    Each chunk is embedded with the multimodal embedding model
    (``embed_multimodal``) from its media bytes plus the extracted
    content (transcription/description). The document stored in Chroma
    holds the placeholder header plus that real content; the vector is
    computed from the final document plus the media objects.

    Args:
        db: The vector database.
        collection: Target collection name.
        filename: Original file name.
        content_bytes: Raw file bytes.
        media_kind: ``"image"``, ``"audio"`` or ``"video"``.
        resultados: Success list to append to.
        errores: Error list to append to.

    Returns:
        Error message in Spanish, or ``None`` on success.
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
    resultados.append({"filename": filename, "chunks": len(chunks)})
    return None


@router.post("/collections/{name}/files")
async def upload_files(
    name: str,
    files: list[UploadFile] = File(...),
    chunk_size: str | None = Form(None),
    overlap: str | None = Form(None),
) -> dict:
    """Upload files to a collection: extract text, chunk and store.

    Text documents are chunked by characters (``chunk_size``/``overlap``).
    Images, audio and video are vectorized from their bytes with the
    multimodal embedding model: images produce exactly one chunk (no
    character chunking applies); audio and video are split into
    overlapping time segments (time-based chunking applies). Video uploads
    allow up to 100 MB; other file size limits are unchanged.

    Args:
        name: Target collection name.
        files: List of files to process.
        chunk_size: Chunk size in chars (optional, default 500; ignored
            for media files).
        overlap: Overlap in chars (optional, default 60; ignored for
            media files).

    Returns:
        Contract with the processing details per file.
    """
    try:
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

        db = get_vector_db()
        try:
            db.get_collection(name)
        except ValueError:
            return make_error_response(
                message=f"La colección '{name}' no existe."
            )

        resultados = []
        errores = []
        from backend.agent.utils.media_rag import detect_media_kind

        for file in files:
            filename = file.filename or "sin_nombre"
            media_kind = detect_media_kind(filename)
            max_bytes = MAX_VIDEO_BYTES if media_kind == "video" else MAX_BYTES

            # Read in capped chunks so huge files are not fully materialized.
            content_buffer = bytearray()
            too_large = False
            while True:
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
                media_error = await _index_media_file(
                    db, name, filename, content_bytes, media_kind, resultados, errores
                )
                if media_error:
                    errores.append({"filename": filename, "error": media_error})
                continue

            result: ExtractionResult = extract_text_from_bytes(filename, content_bytes)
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

            ids = [c["chunk_id"] for c in chunks]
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

            _upload_t0 = time.time()
            await asyncio.to_thread(db.add_documents, name, ids=ids, documents=documents, metadatas=metadatas)
            _upload_duration = round(time.time() - _upload_t0, 2)
            # Track the embedding-model call in SQLite (one row with the
            # embedded chunk count). Never breaks the upload flow.
            try:
                from backend.agent.utils.spend_handler import record_external_usage

                record_external_usage(
                    "embedding", "google", db.embed_func.model_name, len(documents),
                    duration=_upload_duration,
                    prompt_tokens=db.embed_func.count_tokens(documents),
                )
            except Exception:
                pass
            resultados.append(
                {"filename": filename, "chunks": len(chunks)}
            )

        return validate_response(
            make_success_response(
                message=f"{len(resultados)} archivo(s) procesado(s) en '{name}'.",
                data={"processed": resultados, "errors": errores},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error subiendo archivos a colección")
        return make_error_response(message="No se pudieron subir los archivos.")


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

        ids = [c["chunk_id"] for c in chunks]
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

        _url_t0 = time.time()
        await asyncio.to_thread(db.add_documents, name, ids=ids, documents=documents, metadatas=metadatas)
        _url_duration = round(time.time() - _url_t0, 2)
        # Track the embedding-model call in SQLite (one row with the
        # embedded chunk count). Never breaks the flow.
        try:
            from backend.agent.utils.spend_handler import record_external_usage

            record_external_usage(
                "embedding", "google", db.embed_func.model_name, len(documents),
                duration=_url_duration,
                prompt_tokens=db.embed_func.count_tokens(documents),
            )
        except Exception:
            pass

        return validate_response(
            make_success_response(
                message=f"Página web agregada a '{name}'.",
                data={"url": url, "chunks": len(chunks)},
                usage=zero_usage(),
            )
        )
    except Exception:
        logger.exception("Error agregando URL a colección")
        return make_error_response(message="No se pudo agregar la página web.")