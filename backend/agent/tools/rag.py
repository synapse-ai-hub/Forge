"""RagMixin — native tool rag."""

import logging
import time

from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.rag_rerank import (
    _PLAIN_N_RESULTS,
    _RERANK_N_RESULTS,
    _build_sources,
    _filter_results,
    _llm_rerank_order,
    _numbered_chunks,
    _safe_float,
    _safe_int,
    _strip_html_metadata,
)

logger = logging.getLogger(__name__)


class RagMixin:
    """Native tool ``rag``: query a knowledge base (RAG) collection."""

    async def rag(self, collection: str, query: str, rerank: bool = False, prompt: str | None = None) -> dict:
        """Query a knowledge base (RAG) collection. Use rerank=true ONLY for complex queries needing precise ranking.

        Finds the chunks most similar to the query inside the given
        collection and returns the results with their metadata. The agent can
        only query the collections allowed in its frontmatter
        (``permission.rag``), just like ``task`` restricts sub-agents.

        Args:
            collection: Name of the collection to query.
            query: Natural language query.
            rerank: When True, fetch 20 candidates and rerank them with
                the chat LLM, returning only the relevant ones ordered
                by relevance. Use only for complex queries; when False
                (default) the top 5 by similarity are returned.
            prompt: Optional extra context from the calling agent,
                injected into the rerank prompt so the ranker knows what
                to prioritize. Ignored when ``rerank`` is False.

        Returns:
            dict with ``{status, message, data, usage}``. ``data`` holds
            ``results`` (Chroma result dict, ``html`` stripped from
            metadatas) and ``sources`` (``{id, url, filename,
            chunk_number, excerpt}`` per returned chunk).
        """
        try:
            from backend.agent.utils.vector_db import get_vector_db

            if not query or not query.strip():
                return make_error_response(
                    message="La consulta no puede estar vacía.",
                    usage=zero_usage(),
                )
            if isinstance(rerank, str):
                rerank = rerank.strip().lower() in ("true", "1", "yes")
            extra_context = str(prompt).strip() if prompt else ""
            # Shared instance (pre-loaded at app startup): the embedding model
            # and the Chroma client are loaded once and never killed.
            db = get_vector_db()
            try:
                db.get_collection(collection)
            except ValueError:
                return make_error_response(
                    message=f"La colección '{collection}' no existe.",
                    usage=zero_usage(),
                )
            _rag_t0 = time.time()
            results = db.query(
                collection, query, n_results=_RERANK_N_RESULTS if rerank else _PLAIN_N_RESULTS
            )
            _rag_duration = round(time.time() - _rag_t0, 2)
            # Never send raw HTML to the LLM: documents are already
            # chunked per collection settings, metadata keeps only source/url info.
            results = _strip_html_metadata(results)
            prompt_tokens = db.embed_func.count_tokens([query])
            # Track the query-embedding call in SQLite. Never breaks the flow.
            try:
                from backend.agent.utils.spend_handler import record_external_usage

                record_external_usage(
                    "embedding", "google", db.embed_func.model_name, 1,
                    duration=_rag_duration,
                    prompt_tokens=prompt_tokens,
                )
            except Exception:
                pass
            if not rerank:
                try:
                    plain_docs = (results.get("documents") or [[]])[0] or []
                    plain_docs = list(plain_docs) if isinstance(plain_docs, list) else []
                except Exception:
                    plain_docs = []
                sources = _build_sources(results, plain_docs)
                usage = {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": 0,
                    "total_tokens": prompt_tokens,
                    "total_time": _rag_duration,
                }
                return make_success_response(
                    message=f"Resultados de '{collection}'.",
                    data={"results": results, "sources": sources},
                    usage=usage,
                )
            ids = (results.get("ids") or [[]])[0] or []
            documents = (results.get("documents") or [[]])[0] or []
            metas = (results.get("metadatas") or [[]])[0] or []
            total = len(ids)
            if total == 0:
                return make_success_response(
                    message=f"Sin resultados en '{collection}'.",
                    data={"results": results, "sources": []},
                    usage={
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": 0,
                        "total_tokens": prompt_tokens,
                        "total_time": _rag_duration,
                    },
                )
            chunks_block = _numbered_chunks(documents, metas)
            try:
                order, llm_usage = await _llm_rerank_order(
                    query.strip(), extra_context, chunks_block, total
                )
            except RuntimeError as e:
                return make_error_response(
                    message=str(e),
                    usage=zero_usage(),
                )
            if order is None:
                # Any LLM/JSON failure: fallback to top-5 by similarity.
                order = list(range(min(_PLAIN_N_RESULTS, total)))
                message = (
                    f"Resultados de '{collection}' "
                    "(rerank no disponible, top 5 por similitud)."
                )
            elif len(order) == 0:
                message = f"Sin chunks relevantes en '{collection}'."
            else:
                message = f"Resultados de '{collection}' (rerank)."
            ranked = _filter_results(results, order)
            try:
                ranked_docs = (ranked.get("documents") or [[]])[0] or []
                ranked_docs = list(ranked_docs) if isinstance(ranked_docs, list) else []
            except Exception:
                ranked_docs = []
            sources = _build_sources(ranked, ranked_docs)
            llm_usage = llm_usage if isinstance(llm_usage, dict) else {}
            llm_prompt = _safe_int(llm_usage.get("prompt_tokens"), 0)
            llm_completion = _safe_int(llm_usage.get("completion_tokens"), 0)
            llm_time = _safe_float(llm_usage.get("total_time"), 0.0)
            usage = {
                "prompt_tokens": prompt_tokens + llm_prompt,
                "completion_tokens": llm_completion,
                "total_tokens": prompt_tokens + llm_prompt + llm_completion,
                "total_time": round(_rag_duration + llm_time, 2),
            }
            return make_success_response(
                message=message,
                data={"results": ranked, "sources": sources},
                usage=usage,
            )
        except Exception as e:
            logger.exception("Error in rag: %s", e)
            return make_error_response(
                message="Error consultando la colección.",
                usage=zero_usage(),
            )
