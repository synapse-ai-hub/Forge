"""Wrapper for the vector database (ChromaDB).

Abstracts ChromaDB operations behind a simple interface. If the engine is
switched later (e.g. pgvector), only this file needs to change.

The embedding model runs on Gemini Embedding 2 (``gemini-embedding-2``)
through the ``google-genai`` SDK, so no local model is downloaded or kept
in memory. The same function is used to index documents and to embed queries
(Chroma calls it in both paths). The Gemini API key is resolved from the
encrypted DB storage (``provider_keys``) — without it the VectorDB cannot be
instantiated and RAG stays disabled.

Typical usage::

    from backend.agent.utils.vector_db import VectorDB

    db = VectorDB()
    db.create_collection("manual-producto")
    db.add_documents("manual-producto", ids=["c1"], documents=["texto..."], metadatas=[{"source": "doc.pdf"}])
    results = db.query("manual-producto", "¿cómo se instala?")
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, AsyncIterator, Callable

import chromadb
from chromadb import Documents, EmbeddingFunction, Embeddings

from backend.agent.utils import provider_keys
from backend.agent.utils.config_dir import get_knowledge_dir
from backend.agent.utils.error_logger import log_error

logger = logging.getLogger(__name__)

_DEFAULT_MODEL = "gemini-embedding-2"
# Presupuesto por request de embeddings: 85000 caracteres (~21000-28000
# tokens a 4-3 chars/token), siempre por debajo de la cuota free de
# 30K TPM. Se acumulan chunks enteros hasta el tope.
_EMBED_BATCH_CHAR_BUDGET = 85000
# Tope de textos por request: la API batchEmbedContents acepta como máximo
# 100 requests por llamada. Se aplica junto al presupuesto por caracteres.
_EMBED_BATCH_MAX_TEXTS = 100
# Pacing contra la cuota free por minuto (30K TPM / 100 RPM): ventana de
# 60s con presupuestos conservadores (25000 tokens estimados y 90
# requests) y jitter en la espera.
_EMBED_TPM_BUDGET = 25000
_EMBED_RPM_BUDGET = 90
_EMBED_WINDOW_SECONDS = 60.0
# Reintentos ante fallos transitorios (429/503) con backoff exponencial.
_EMBED_MAX_RETRIES = 4
_EMBED_RETRY_BASE_SECONDS = 2.0
_EMBED_TRANSIENT_MARKERS = (
    "429",
    "rate limit",
    "too many requests",
    "resource exhausted",
    "503",
    "unavailable",
)


def _valid_source_number(value: Any) -> int | None:
    """Validate a stored source_number.

    Args:
        value: Raw metadata value.

    Returns:
        The number when it is an int >= 1 (numeric strings and
        integral floats accepted), else None.
    """
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, float):
            if not value.is_integer():
                return None
            value = int(value)
        if isinstance(value, int):
            return value if value >= 1 else None
        if isinstance(value, str):
            parsed = int(value.strip())
            return parsed if parsed >= 1 else None
        return None
    except (TypeError, ValueError):
        return None


_REFERENCE_TABLE_READY = False


def global_reference_id(collection_name: str, chunk_id: str) -> int:
    """Return the global reference id for a stored document.

    Looks the document up in ``vector_references`` and inserts a row on
    first sight, so every document in every collection owns one
    correlative id (starting at 1, never 0) that never collides with
    another collection's numbers. Module-level so seed paths that
    bypass ``VectorDB`` (precomputed embeddings, no API key) can assign
    ids the same way.

    Args:
        collection_name: Chroma collection holding the document.
        chunk_id: Chroma document id inside the collection.

    Returns:
        The global reference id of the document.

    Raises:
        RuntimeError: If the row cannot be read back after an insert race.
    """
    global _REFERENCE_TABLE_READY
    from backend.agent.utils.db import get_connection
    from backend.agent.utils.queries import load_query

    value = json.dumps({"collection": collection_name, "chunk_id": chunk_id})
    created_at = datetime.now().isoformat(timespec="seconds")
    with get_connection() as conn:
        if not _REFERENCE_TABLE_READY:
            conn.executescript(load_query("ddl/vector_references.sql"))
            _REFERENCE_TABLE_READY = True
        row = conn.execute(
            "SELECT id FROM vector_references WHERE collection = ? AND chunk_id = ?",
            (collection_name, chunk_id),
        ).fetchone()
        if row is not None:
            return int(row["id"])
        try:
            cursor = conn.execute(
                "INSERT INTO vector_references (collection, chunk_id, value, created_at)"
                " VALUES (?, ?, ?, ?)",
                (collection_name, chunk_id, value, created_at),
            )
            conn.commit()
            return int(cursor.lastrowid)
        except sqlite3.IntegrityError:
            conn.rollback()
            row = conn.execute(
                "SELECT id FROM vector_references WHERE collection = ? AND chunk_id = ?",
                (collection_name, chunk_id),
            ).fetchone()
            if row is None:
                raise RuntimeError(
                    f"No se pudo obtener la referencia global de {collection_name}/{chunk_id}."
                )
            return int(row["id"])


def assign_global_reference_ids(
    collection_name: str,
    ids: list[str],
    metadatas: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return copies of the metadatas with global source_number assigned.

    Args:
        collection_name: Chroma collection holding the documents.
        ids: Chunk ids in order.
        metadatas: Metadata per chunk.

    Returns:
        New metadata list with ``source_number`` set per document.
        Never raises: documents whose id cannot be assigned keep their
        metadata unchanged.
    """
    assigned: list[dict[str, Any]] = []
    for doc_id, meta in zip(ids, metadatas):
        current = dict(meta) if isinstance(meta, dict) else {}
        try:
            current["source_number"] = global_reference_id(collection_name, str(doc_id))
        except Exception as exc:
            logger.warning(
                "No se pudo asignar referencia global a '%s/%s': %s",
                collection_name, doc_id, exc,
            )
        assigned.append(current)
    return assigned


def split_char_batches(
    texts: list[str],
    budget: int = _EMBED_BATCH_CHAR_BUDGET,
    max_texts: int = _EMBED_BATCH_MAX_TEXTS,
) -> list[list[str]]:
    """Split texts into batches capped by total characters and count.

    Whole texts only, never truncated: texts accumulate until adding the
    next one would exceed ``budget`` or the batch already holds
    ``max_texts`` texts. A single text larger than the budget goes alone.

    Args:
        texts: Texts to batch.
        budget: Maximum characters per batch.
        max_texts: Maximum texts per batch (API limit).

    Returns:
        List of batches (each a list of texts).
    """
    try:
        batches: list[list[str]] = []
        current: list[str] = []
        total = 0
        for text in texts:
            size = len(text or "")
            if current and (total + size > budget or len(current) >= max_texts):
                batches.append(current)
                current = []
                total = 0
            current.append(text)
            total += size
        if current:
            batches.append(current)
        return batches
    except Exception:
        # Fallback defensivo: partir por conteo para no violar nunca el
        # límite de 100 requests por llamada de la API.
        step = max(1, max_texts)
        return [texts[i:i + step] for i in range(0, len(texts), step)] if texts else []


class GeminiEmbeddingFunction(EmbeddingFunction[Documents]):
    """Chroma embedding function backed by the Gemini Embedding 2 API.

    Sends texts in batches capped by total characters
    (``_EMBED_BATCH_CHAR_BUDGET``, whole texts only) and by count
    (``_EMBED_BATCH_MAX_TEXTS``, API limit) to
    ``client.models.embed_content`` using the ``google-genai`` SDK
    and returns the resulting vectors. Calls are paced against the
    free-tier per-minute token budget and transient failures are
    retried with exponential backoff plus jitter.

    Attributes:
        model_name: Gemini embedding model identifier.
    """

    def __init__(self, api_key: str, model_name: str = _DEFAULT_MODEL) -> None:
        """Initialize the embedding function.

        Args:
            api_key: Gemini API key (resolved from the encrypted DB).
            model_name: Gemini embedding model identifier.
        """
        from google import genai
        self.api_key = api_key
        self.model_name = model_name
        self.client = genai.Client(
            api_key=api_key, http_options={"api_version": "v1beta"}
        )
        self._pace_lock = threading.Lock()
        self._window_start = 0.0
        self._window_tokens = 0
        self._window_requests = 0

    def __call__(self, input: Documents) -> Embeddings:
        """Embed a batch of documents.

        Args:
            input: List of texts to embed.

        Returns:
            A list of embedding vectors (one per input text).

        Raises:
            RuntimeError: If the Gemini API call fails.
        """
        vectors: list[list[float]] = []
        try:
            for batch in split_char_batches(list(input)):
                self._wait_for_budget(sum(len(t) for t in batch) // 4)
                resp = self._embed_batch_with_retry(batch)
                embeddings = resp.embeddings or []
                if len(embeddings) != len(batch):
                    raise RuntimeError(
                        f"Gemini devolvió {len(embeddings)} embeddings para "
                        f"{len(batch)} textos."
                    )
                vectors.extend([e.values for e in embeddings])
        except Exception as e:
            logger.error("Error llamando a Gemini embeddings: %s", e)
            raise RuntimeError(f"No se pudieron generar los embeddings: {e}") from e
        return vectors

    def _wait_for_budget(self, est_tokens: int) -> None:
        """Sleep until the per-minute token budget allows this batch.

        Args:
            est_tokens: Estimated tokens of the upcoming batch.
        """
        while True:
            with self._pace_lock:
                now = time.monotonic()
                if now - self._window_start >= _EMBED_WINDOW_SECONDS:
                    self._window_start = now
                    self._window_tokens = 0
                    self._window_requests = 0
                if (
                    (
                        self._window_tokens + est_tokens <= _EMBED_TPM_BUDGET
                        or self._window_tokens == 0
                    )
                    and self._window_requests < _EMBED_RPM_BUDGET
                ):
                    self._window_tokens += est_tokens
                    self._window_requests += 1
                    return
                wait = _EMBED_WINDOW_SECONDS - (now - self._window_start)
            time.sleep(max(0.1, wait * random.uniform(0.9, 1.1)))

    def _embed_batch_with_retry(self, batch: list[str]) -> Any:
        """Embed one batch, retrying transient failures with backoff + jitter.

        Args:
            batch: Texts to embed.

        Returns:
            The embed_content response.

        Raises:
            Exception: The last failure when it is not transient or
                retries are exhausted.
        """
        from google.genai import types

        return self._call_embed_with_retry(
            lambda: self.client.models.embed_content(
                model=self.model_name,
                contents=[
                    types.Content(parts=[types.Part.from_text(text=text)])
                    for text in batch
                ],
            )
        )

    def _call_embed_with_retry(self, call: Callable[[], Any]) -> Any:
        """Run an embed_content call, retrying transient failures.

        Args:
            call: Zero-argument callable performing the API call.

        Returns:
            Whatever the call returns.

        Raises:
            Exception: The last failure when it is not transient or
                retries are exhausted.
        """
        delay = _EMBED_RETRY_BASE_SECONDS
        for attempt in range(_EMBED_MAX_RETRIES + 1):
            try:
                return call()
            except Exception as exc:
                message = str(exc).lower()
                transient = any(m in message for m in _EMBED_TRANSIENT_MARKERS)
                if not transient or attempt == _EMBED_MAX_RETRIES:
                    raise
                sleep_s = delay * random.uniform(0.8, 1.2)
                logger.warning(
                    "Embedding fallo (intento %d/%d), reintentando en %.1fs: %s",
                    attempt + 1, _EMBED_MAX_RETRIES, sleep_s, exc,
                )
                time.sleep(sleep_s)
                delay *= 2
        raise RuntimeError("Unreachable: embedding retry loop exhausted.")

    def embed_multimodal(
        self,
        text: str,
        media: list[tuple[bytes, str]] | None = None,
    ) -> list[float]:
        """Embed one input combining text with media objects.

        Unlike :meth:`__call__` (text-only, used by Chroma), this sends a
        single ``Content`` with the text part plus one inline-data part per
        media object (image/audio bytes). Used to index media turns
        (TTS/image one-shots) by their objects, not by base64 text.

        Args:
            text: Text part (user message + assistant placeholder text).
            media: Optional list of ``(raw_bytes, mime_type)`` tuples.

        Returns:
            A single embedding vector.

        Raises:
            RuntimeError: If the Gemini API call fails.
        """
        from google.genai import types

        try:
            parts: list[Any] = [types.Part.from_text(text=(text or "").strip() or " ")]
            for raw, mime in media or []:
                if raw:
                    parts.append(
                        types.Part.from_bytes(
                            data=bytes(raw),
                            mime_type=mime or "application/octet-stream",
                        )
                    )
            est_tokens = len(text or "") // 4 + 1000 * len(media or [])
            self._wait_for_budget(est_tokens)
            resp = self._call_embed_with_retry(
                lambda: self.client.models.embed_content(
                    model=self.model_name,
                    contents=[types.Content(parts=parts)],
                )
            )
            embeddings = resp.embeddings or []
            if not embeddings or not embeddings[0].values:
                raise RuntimeError("Gemini devolvió un embedding vacío.")
            return list(embeddings[0].values)
        except Exception as e:
            logger.error("Error llamando a Gemini embeddings multimodales: %s", e)
            raise RuntimeError(f"No se pudieron generar los embeddings: {e}") from e

    def count_tokens(self, input: Documents) -> int:
        """Count tokens with the server-side tokenizer.

        Calls ``client.models.count_tokens`` so the count uses Google's
        own tokenizer for the embedding model. Never raises: returns 0
        when the call fails.

        Args:
            input: List of texts to count.

        Returns:
            Total token count (0 on failure).
        """
        try:
            if not input:
                return 0
            resp = self.client.models.count_tokens(
                model=self.model_name,
                contents=list(input),
            )
            return int(resp.total_tokens or 0)
        except Exception as e:
            logger.warning("No se pudieron contar tokens: %s", e)
            return 0

    def describe_media(
        self,
        prompt: str,
        media: list[tuple[bytes, str]],
        model: str | None = None,
    ) -> str:
        """Transcribe or describe media with a Gemini generation model.

        Sends the media bytes plus a text prompt (transcription for
        audio, description for image/video) and returns the model text.
        Used at index time so the stored Chroma document holds the real
        media content instead of a bare placeholder.

        Args:
            prompt: Instruction for the model (transcribe/describe).
            media: List of ``(raw_bytes, mime_type)`` tuples.
            model: Generation model id (must accept the media modality).
        Returns:
            The model text response, stripped.

        Raises:
            RuntimeError: If the call fails or returns no text.
        """
        from google.genai import types

        if not model:
            from backend.agent.utils.media_rag import MEDIA_DESCRIBE_MODEL

            model = MEDIA_DESCRIBE_MODEL
        try:
            parts: list[Any] = [types.Part.from_text(text=prompt)]
            for raw, mime in media or []:
                if raw:
                    parts.append(
                        types.Part.from_bytes(
                            data=bytes(raw),
                            mime_type=mime or "application/octet-stream",
                        )
                    )
            resp = self.client.models.generate_content(
                model=model,
                contents=[types.Content(parts=parts)],
            )
            text = (getattr(resp, "text", None) or "").strip()
            if not text:
                raise RuntimeError("El modelo no devolvió texto.")
            return text
        except Exception as e:
            logger.error("Error describiendo medio con Gemini: %s", e)
            raise RuntimeError(f"No se pudo describir el medio: {e}") from e


class VectorDB:
    """ChromaDB vector operations wrapper.

    Attributes:
        chroma_path: Absolute path to the persistent Chroma directory.
        embed_func: Embedding function (Gemini Embedding 2 API), created once at init.
        _client: ``chromadb.PersistentClient`` instance.
    """

    def __init__(self, collection_name: str | None = None) -> None:
        """Initialize the persistent ChromaDB client and the embedding function.

        Args:
            collection_name: If provided, creates/gets that collection and
                stores it as ``self.collection``.

        Raises:
            ValueError: If no Gemini API key is stored in the DB (RAG
                requires it to generate embeddings).
        """
        self.chroma_path = get_knowledge_dir()
        self.chroma_path.mkdir(parents=True, exist_ok=True)

        api_key = provider_keys.get_key("google")
        if not api_key:
            raise ValueError(
                "No hay una API key de Gemini configurada. Cargala en "
                "Configuración → Providers: es necesaria para la fuente de "
                "conocimiento."
            )
        self.embed_func = GeminiEmbeddingFunction(api_key=api_key)

        self._client = chromadb.PersistentClient(path=str(self.chroma_path))

        self.collection = None
        if collection_name:
            self.collection = self._client.get_or_create_collection(
                name=collection_name,
                embedding_function=self.embed_func,
                metadata={"embedding_model": _DEFAULT_MODEL, "hnsw:space": "cosine"},
            )

        logger.info(
            "VectorDB listo en %s (modelo: %s)",
            self.chroma_path,
            _DEFAULT_MODEL,
        )

    # ── Collection management ────────────────────────────────────────────

    def create_collection(
        self,
        name: str,
        metadata: dict[str, Any] | None = None,
    ) -> chromadb.Collection:
        """Create a new vector collection.

        Args:
            name: Unique collection name.
            metadata: Optional metadata (embedding_model, description, etc.).

        Returns:
            The created collection instance.

        Raises:
            ValueError: If the collection already exists.
        """
        meta = metadata or {}
        meta.setdefault("embedding_model", _DEFAULT_MODEL)
        meta.setdefault("hnsw:space", "cosine")

        try:
            col = self._client.create_collection(
                name=name,
                embedding_function=self.embed_func,
                metadata=meta,
            )
            logger.info("Colección '%s' creada.", name)
            return col
        except ValueError:
            logger.warning("Colección '%s' ya existe.", name)
            raise

    def get_collection(self, name: str) -> chromadb.Collection:
        """Get an existing collection.

        Args:
            name: Name of the collection.

        Returns:
            The collection.

        Raises:
            ValueError: If the collection does not exist.
        """
        return self._client.get_collection(
            name=name,
            embedding_function=self.embed_func,
        )

    def get_or_create_collection(
        self,
        name: str,
        metadata: dict[str, Any] | None = None,
    ) -> chromadb.Collection:
        """Get or create a collection (idempotent).

        Args:
            name: Name of the collection.
            metadata: Metadata used only if the collection is created.

        Returns:
            The collection.
        """
        meta = metadata or {}
        meta.setdefault("embedding_model", _DEFAULT_MODEL)
        meta.setdefault("hnsw:space", "cosine")

        col = self._client.get_or_create_collection(
            name=name,
            embedding_function=self.embed_func,
            metadata=meta,
        )
        logger.info("Colección '%s' lista.", name)
        return col

    def list_collections(self) -> list[dict[str, Any]]:
        """List all available collections.

        Returns:
            List of dicts with ``name`` and ``metadata`` per collection.
        """
        collections = self._client.list_collections()
        return [
            {"name": c.name, "metadata": c.metadata}
            for c in collections
        ]

    def get_embedding_compatibility(self) -> list[dict[str, Any]]:
        """Classify every collection by embedding-model compatibility.

        A collection is **compatible** when its ``embedding_model`` metadata
        equals :data:`_DEFAULT_MODEL`. Collections created with an older
        local embedding model (or missing metadata) hold vectors that are
        incompatible with the current embedding function and must be
        reindexed before they can be searched reliably.

        Returns:
            List of dicts with ``name``, ``embedding_model``, ``compatible``
            and ``documents`` (chunk count, ``None`` when unreadable).
        """
        result: list[dict[str, Any]] = []
        for entry in self.list_collections():
            name = entry["name"]
            meta = entry.get("metadata") or {}
            model = meta.get("embedding_model")
            count: int | None = None
            try:
                count = self._client.get_collection(name=name).count()
            except Exception as e:
                logger.warning("No se pudo contar '%s': %s", name, e)
                log_error(str(e), source="vector_db.py:get_embedding_compatibility")
            result.append(
                {
                    "name": name,
                    "embedding_model": model,
                    "compatible": model == _DEFAULT_MODEL,
                    "documents": count,
                }
            )
        return result

    def update_collection(
        self,
        name: str,
        new_name: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Rename a collection and/or update its description.

        Args:
            name: Current collection name.
            new_name: New name (None or equal to ``name`` = no rename).
            description: New description (None = keep, "" = clear).

        Returns:
            Collection info dict after the update.

        Raises:
            ValueError: If the collection does not exist, or the new
                name is already taken by another collection.
        """
        try:
            col = self.get_collection(name)
        except (ValueError, chromadb.errors.NotFoundError):
            raise ValueError(f"La colección '{name}' no existe.")
        current_meta = dict(col.metadata or {})
        if description is not None:
            if description:
                current_meta["description"] = description
            else:
                current_meta.pop("description", None)
        # Chroma forbids changing hnsw:space via modify: drop it so the
        # distance function is left untouched.
        current_meta.pop("hnsw:space", None)
        target = (new_name or "").strip() or name
        if target != name:
            existing = [c.name for c in self._client.list_collections()]
            if target in existing:
                raise ValueError(f"La colección '{target}' ya existe.")
        col.modify(name=target, metadata=current_meta)
        if target != name:
            try:
                from backend.agent.utils.db import get_connection

                with get_connection() as conn:
                    conn.execute(
                        "UPDATE vector_references"
                        " SET collection = ?, value = json_set(value, '$.collection', ?)"
                        " WHERE collection = ?",
                        (target, target, name),
                    )
                    conn.commit()
            except Exception as e:
                logger.warning(
                    "No se pudieron renombrar las referencias de '%s': %s", name, e
                )
        logger.info("Colección '%s' actualizada (nuevo nombre: '%s').", name, target)
        return self.get_collection_info(target)

    def delete_collection(self, name: str) -> None:
        """Delete a collection and all its data.

        Args:
            name: Name of the collection to delete.
        """
        try:
            self._client.delete_collection(name)
            logger.info("Colección '%s' eliminada.", name)
        except (ValueError, chromadb.errors.NotFoundError):
            logger.warning("Colección '%s' no existe.", name)

    def get_collection_info(self, name: str) -> dict[str, Any]:
        """Get detailed info of a collection.

        Args:
            name: Name of the collection.

        Returns:
            Dict with ``name``, ``metadata`` and ``count`` (docs count).
        """
        col = self.get_collection(name)
        count = col.count()
        return {
            "name": col.name,
            "metadata": col.metadata,
            "count": count,
        }

    # ── CRUD operations ─────────────────────────────────────────────────

    def add_documents(
        self,
        collection_name: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        embeddings: list[list[float]] | None = None,
    ) -> None:
        """Add documents to a collection.

        Args:
            collection_name: Target collection.
            ids: List of unique IDs (strings).
            documents: List of texts to index.
            metadatas: Optional metadata per document.
            embeddings: Optional precomputed vectors. When provided, no
                embedding API call is made (used by the reindex flow, which
                embeds everything up front before touching the collection).
        """
        col = self.get_collection(collection_name)
        if metadatas is not None:
            metadatas = self.prepare_source_numbers(collection_name, ids, metadatas)
        col.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=embeddings,
        )
        logger.info(
            "%d documento(s) agregados a '%s'.",
            len(ids),
            collection_name,
        )

    def existing_ids(
        self,
        collection_name: str,
        ids: list[str],
    ) -> set[str]:
        """Return which of the given IDs are already stored.

        Args:
            collection_name: Collection to check.
            ids: IDs to look up.

        Returns:
            Subset of ``ids`` already present in the collection.
        """
        try:
            if not ids:
                return set()
            col = self.get_collection(collection_name)
            data = col.get(ids=list(ids), include=[])
            return set(data.get("ids") or [])
        except Exception as e:
            logger.warning("No se pudo verificar IDs existentes: %s", e)
            return set()

    def _reference_id_for(self, collection_name: str, chunk_id: str) -> int:
        """Return the global reference id for a stored document.

        Delegates to :func:`global_reference_id`.

        Args:
            collection_name: Chroma collection holding the document.
            chunk_id: Chroma document id inside the collection.

        Returns:
            The global reference id of the document.
        """
        return global_reference_id(collection_name, chunk_id)

    def prepare_source_numbers(
        self,
        collection_name: str,
        ids: list[str],
        metadatas: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]] | None:
        """Fill missing source_number values with global reference ids.

        Every new document takes its correlative id from the
        ``vector_references`` table (unique across all collections, so
        citations never collide between collections). Ids already
        stored keep their metadata untouched (resume-safe).

        Args:
            collection_name: Target collection.
            ids: Chunk ids in ingestion order.
            metadatas: Optional metadata per chunk (None = nothing to number).

        Returns:
            New metadata list with numbers filled, or None when the
            input was None. Never raises: on any failure the input is
            returned unchanged.
        """
        if metadatas is None:
            return None
        try:
            col = self.get_collection(collection_name)
            try:
                stored = set(
                    (col.get(ids=list(ids), include=[]) or {}).get("ids") or []
                )
            except Exception:
                stored = set()
            prepared: list[dict[str, Any]] = []
            for doc_id, meta in zip(ids, metadatas):
                current = dict(meta) if isinstance(meta, dict) else {}
                if doc_id in stored and _valid_source_number(
                    current.get("source_number")
                ) is not None:
                    prepared.append(current)
                    continue
                try:
                    current["source_number"] = self._reference_id_for(
                        collection_name, str(doc_id)
                    )
                except Exception as exc:
                    logger.warning(
                        "No se pudo asignar referencia global a '%s/%s': %s",
                        collection_name, doc_id, exc,
                    )
                prepared.append(current)
            return prepared
        except Exception as e:
            logger.warning(
                "No se pudo numerar chunks de '%s': %s", collection_name, e
            )
            return list(metadatas)

    def backfill_reference_ids(self) -> dict[str, int]:
        """Assign global reference ids to documents already in Chroma.

        One-time migration: every stored document gets its row in
        ``vector_references`` and its metadata ``source_number`` updated
        to the global id. Idempotent: documents already numbered keep
        their id.

        Returns:
            Dict with ``documents`` scanned and ``updated`` renumbered.
        """
        documents = 0
        updated = 0
        for entry in self.list_collections():
            name = entry["name"]
            try:
                col = self.get_collection(name)
                data = col.get(include=["metadatas"])
                ids = data.get("ids") or []
                metas = data.get("metadatas") or []
                for doc_id, meta in zip(ids, metas):
                    try:
                        documents += 1
                        ref_id = self._reference_id_for(name, str(doc_id))
                        current = dict(meta) if isinstance(meta, dict) else {}
                        if _valid_source_number(current.get("source_number")) != ref_id:
                            current["source_number"] = ref_id
                            col.update(ids=[doc_id], metadatas=[current])
                            updated += 1
                    except Exception as e:
                        logger.warning(
                            "No se pudo backfillear '%s/%s': %s", name, doc_id, e
                        )
            except Exception as e:
                logger.warning(
                    "No se pudo backfillear referencias de '%s': %s", name, e
                )
        return {"documents": documents, "updated": updated}

    async def add_documents_batched(
        self,
        collection_name: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        batch_char_budget: int = _EMBED_BATCH_CHAR_BUDGET,
        pace_seconds: float = 0.0,
        safety_seconds: float = 0.0,
        max_retries: int = 2,
        should_cancel: Callable[[], bool] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Add documents batch by batch, persisting each batch.

        Batches hold whole texts up to ``batch_char_budget`` characters
        and at most ``_EMBED_BATCH_MAX_TEXTS`` texts (API limit).
        IDs already stored are skipped, so retrying resumes where it
        stopped without re-vectorizing. Each embedding batch starts at
        least ``pace_seconds + safety_seconds`` after the previous
        embedding batch started (per-minute embedding quota).

        When ``should_cancel`` is provided it is polled before every
        batch and during the pacing waits (1s granularity); a ``True``
        result raises ``asyncio.CancelledError`` so the caller can stop
        and clean up.

        Args:
            collection_name: Target collection.
            ids: Stable unique IDs (one per document).
            documents: Texts to index.
            metadatas: Optional metadata per document.
            batch_char_budget: Maximum characters per batch.
            pace_seconds: Minimum gap between embedding batches.
            safety_seconds: Extra margin added to the gap.
            max_retries: Retries per batch before raising.
            should_cancel: Optional callback; ``True`` cancels the upload.

        Yields:
            Progress dicts ``{batch, total, chunks, embedded,
            embedded_ids}`` per batch (``embedded_ids`` holds only the
            IDs newly stored by that batch).

        Raises:
            asyncio.CancelledError: If ``should_cancel`` returns ``True``.
            RuntimeError: If a batch still fails after ``max_retries``.
            ValueError: If ``ids``/``documents``/``metadatas`` lengths differ.
        """
        if len(ids) != len(documents) or (
            metadatas is not None and len(metadatas) != len(documents)
        ):
            raise ValueError("ids, documents y metadatas deben tener el mismo largo.")
        if metadatas is not None:
            metadatas = self.prepare_source_numbers(
                collection_name, list(ids), list(metadatas)
            )
        col = self.get_collection(collection_name)
        batches = split_char_batches(list(documents), budget=batch_char_budget)
        total = len(batches)
        if total == 0:
            return

        async def _paced_sleep(seconds: float) -> None:
            """Sleep in 1s steps so a cancel request takes effect quickly."""
            end = time.monotonic() + max(0.0, seconds)
            while True:
                if should_cancel is not None and should_cancel():
                    raise asyncio.CancelledError("upload cancelled by user")
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return
                await asyncio.sleep(min(1.0, remaining))

        try:
            stored = await asyncio.to_thread(self.existing_ids, collection_name, list(ids))
        except Exception:
            stored = set()
        # Map each batch back to its document indexes (same split rule).
        index = 0
        last_embed_start: float | None = None
        for number, batch_docs in enumerate(batches, 1):
            if should_cancel is not None and should_cancel():
                raise asyncio.CancelledError("upload cancelled by user")
            batch_ids = list(ids[index:index + len(batch_docs)])
            batch_metas = (
                list(metadatas[index:index + len(batch_docs)])
                if metadatas is not None else None
            )
            index += len(batch_docs)
            pending = [
                (doc_id, doc, meta)
                for doc_id, doc, meta in zip(
                    batch_ids,
                    batch_docs,
                    batch_metas if batch_metas is not None else [None] * len(batch_ids),
                )
                if doc_id not in stored
            ]
            embedded = 0
            new_ids: list[str] = []
            if pending:
                if last_embed_start is not None:
                    wait = (last_embed_start + pace_seconds + safety_seconds) - time.monotonic()
                    if wait > 0:
                        await _paced_sleep(wait)
                new_ids = [doc_id for doc_id, _, _ in pending]
                new_docs = [doc for _, doc, _ in pending]
                new_metas = (
                    [meta for _, _, meta in pending]
                    if batch_metas is not None else None
                )
                attempt = 0
                while True:
                    try:
                        last_embed_start = time.monotonic()
                        await asyncio.to_thread(
                            col.add,
                            ids=new_ids,
                            documents=new_docs,
                            metadatas=new_metas,
                        )
                        break
                    except Exception as e:
                        attempt += 1
                        if attempt > max_retries:
                            raise RuntimeError(
                                f"No se pudo guardar la tanda {number}/{total}: {e}"
                            ) from e
                        await _paced_sleep(pace_seconds + safety_seconds)
                stored.update(new_ids)
                embedded = len(new_ids)
                logger.info(
                    "Tanda %d/%d guardada en '%s' (%d chunks).",
                    number,
                    total,
                    collection_name,
                    embedded,
                )
            yield {
                "batch": number,
                "total": total,
                "chunks": len(batch_ids),
                "embedded": embedded,
                "embedded_ids": list(new_ids),
            }
        # A cancel arriving during the last in-flight batch must still
        # surface: otherwise the caller would report success.
        if should_cancel is not None and should_cancel():
            raise asyncio.CancelledError("upload cancelled by user")

    def update_documents(
        self,
        collection_name: str,
        ids: list[str],
        documents: list[str] | None = None,
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        """Update existing documents.

        Args:
            collection_name: Collection.
            ids: IDs to update.
            documents: New texts (None = keep).
            metadatas: New metadata (None = keep).
        """
        if metadatas is not None:
            metadatas = self.prepare_source_numbers(
                collection_name, list(ids), list(metadatas)
            )
        col = self.get_collection(collection_name)
        col.update(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
        )
        logger.info(
            "%d documento(s) actualizados en '%s'.",
            len(ids),
            collection_name,
        )

    def delete_documents(
        self,
        collection_name: str,
        ids: list[str],
    ) -> None:
        """Delete documents by ID.

        Args:
            collection_name: Collection.
            ids: IDs to delete.
        """
        col = self.get_collection(collection_name)
        col.delete(ids=ids)
        logger.info(
            "%d documento(s) eliminados de '%s'.",
            len(ids),
            collection_name,
        )

    def delete_by_metadata(
        self,
        collection_name: str,
        where: dict[str, Any],
    ) -> None:
        """Delete documents matching a metadata filter.

        Args:
            collection_name: Collection.
            where: Metadata filter (e.g. ``{"session_id": sid}``).
        """
        col = self.get_collection(collection_name)
        col.delete(where=where)
        logger.info(
            "Documentos eliminados de '%s' con filtro %s.",
            collection_name,
            where,
        )

    def get_documents(
        self,
        collection_name: str,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        """Get documents by ID or filter.

        Args:
            collection_name: Collection.
            ids: Optional list of IDs.
            where: Optional metadata filter.
            limit: Maximum results.
            offset: Offset.

        Returns:
            Dict with ``ids``, ``documents``, ``metadatas``.
        """
        col = self.get_collection(collection_name)
        return col.get(
            ids=ids,
            where=where,
            limit=limit,
            offset=offset,
        )

    # ── Search ──────────────────────────────────────────────────────────

    def query(
        self,
        collection_name: str,
        query_text: str,
        n_results: int = 10,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Find the most similar chunks to a text.

        Args:
            collection_name: Collection to search.
            query_text: Natural language query.
            n_results: Number of results to return (default 10).
            where: Optional metadata filter.

        Returns:
            Dict with ``ids``, ``documents``, ``metadatas``, ``distances``.
        """
        col = self.get_collection(collection_name)
        return col.query(
            query_texts=[query_text],
            n_results=n_results,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

    def query_by_embedding(
        self,
        collection_name: str,
        embedding: list[float],
        n_results: int = 10,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Search directly by an embedding vector.

        Args:
            collection_name: Collection.
            embedding: Precomputed vector.
            n_results: Number of results.
            where: Optional filter.

        Returns:
            Dict with ``ids``, ``documents``, ``metadatas``, ``distances``.
        """
        col = self.get_collection(collection_name)
        return col.query(
            query_embeddings=[embedding],
            n_results=n_results,
            where=where,
            include=["documents", "metadatas", "distances"],
        )


_db_singleton: VectorDB | None = None


def get_vector_db() -> VectorDB:
    """Return the process-wide shared VectorDB instance.

    The embedding function (Gemini Embedding 2 API) is created once and shared by
    every consumer (RAG routes, the ``rag`` tool and the AgentInfo listing).
    It is never killed, so repeated RAG calls reuse the same client. Raises
    ``ValueError`` if no Gemini API key is configured — callers should
    surface that message to the user.

    Returns:
        The shared VectorDB instance.
    """
    global _db_singleton
    if _db_singleton is None:
        _db_singleton = VectorDB()
    return _db_singleton


def reset_vector_db() -> None:
    """Drop the shared VectorDB instance so it rebuilds on next use.

    Called when the Google API key changes: the embedding function holds
    a ``genai.Client`` bound to the key active at creation time, so the
    cached instance must be discarded for the new key to take effect.
    The next :func:`get_vector_db` call recreates it (raising
    ``ValueError`` if no key is configured).
    """
    global _db_singleton
    _db_singleton = None
