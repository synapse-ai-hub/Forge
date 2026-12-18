"""SearchHelpMixin — native tool search_help."""

import logging
import time

from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.rag_helpers import HELP_COLLECTION
from backend.agent.utils.rag_rerank import (
    _PLAIN_N_RESULTS,
    _RERANK_N_RESULTS,
    _build_sources,
    _llm_answer,
    _numbered_chunks,
    _safe_float,
    _safe_int,
    _select_cited_sources,
    _strip_html_metadata,
)

logger = logging.getLogger(__name__)


class SearchHelpMixin:
    """Native tool ``search_help``: query the internal help documentation."""

    async def search_help(self, query: str, rerank: bool = False, prompt: str | None = None) -> dict:
        """Query the internal help documentation (``help`` collection).

        Finds the chunks most similar to the query inside the internal
        help collection and answers with an isolated LLM call (never the
        chat LLM), so the retrieved chunks stay out of the main context.
        The isolated call receives chunks + metadata, picks the useful
        ones and answers plain text citing with ``<reference>[N]</reference>``
        tags, which this tool converts to ``[N]`` backed by ``sources``.
        Always available to every agent, like ``search_memory``: it does
        not depend on the ``rag`` tool or on any collection selection.

        Args:
            query: Natural language query about the system itself (agent
                functioning, tools, sub-agents, configuration).
            rerank: When True, fetch 20 candidates for the isolated call
                to choose from; when False (default) the top 5 by
                similarity are sent. The agent retries with rerank when
                the first answer is missing or the query is complex.
            prompt: Optional user message or extra context from the
                calling agent, always relative to the search; it helps
                the isolated call prioritize.

        Returns:
            dict with ``{status, message, data, usage}``. ``data`` holds
            ``answer`` (isolated text with final ``[N]`` citations, empty
            on sources-only fallback) and ``sources``
            (``{id, collection, url, filename, chunk_number,
            source_number}`` per cited chunk, references only). The raw
            chunk texts never go back to the agent context: only the
            isolated answer and its cited references are returned; the
            frontend fetches the full text from Chroma for the modal.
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
                db.get_collection(HELP_COLLECTION)
            except ValueError:
                return make_error_response(
                    message=f"La colección '{HELP_COLLECTION}' no existe.",
                    usage=zero_usage(),
                )
            _help_t0 = time.time()
            results = db.query(
                HELP_COLLECTION, query, n_results=_RERANK_N_RESULTS if rerank else _PLAIN_N_RESULTS
            )
            _help_duration = round(time.time() - _help_t0, 2)
            # Never send raw HTML to the LLM: documents are already
            # chunked per collection settings, metadata keeps only source/url info.
            results = _strip_html_metadata(results)
            prompt_tokens = db.embed_func.count_tokens([query])
            # Track the query-embedding call in SQLite. Never breaks the flow.
            try:
                from backend.agent.utils.spend_handler import record_external_usage

                record_external_usage(
                    "embedding", "google", db.embed_func.model_name, 1,
                    duration=_help_duration,
                    prompt_tokens=prompt_tokens,
                )
            except Exception:
                pass
            ids = (results.get("ids") or [[]])[0] or []
            documents = (results.get("documents") or [[]])[0] or []
            metas = (results.get("metadatas") or [[]])[0] or []
            total = len(ids)
            if total == 0:
                return make_success_response(
                    message=f"Sin resultados en '{HELP_COLLECTION}'.",
                    data={"answer": "", "sources": []},
                    usage={
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": 0,
                        "total_tokens": prompt_tokens,
                        "total_time": _help_duration,
                    },
                )
            chunks_block = _numbered_chunks(documents, metas)
            try:
                # Same model/provider as the calling turn (stashed on the
                # shared Tools instance by the loop, like _current_session_id).
                turn_model = getattr(self, "_current_model", None)
                turn_provider = getattr(self, "_current_provider", None)
                answer, cited, llm_usage = await _llm_answer(
                    query.strip(),
                    extra_context,
                    chunks_block,
                    total,
                    model=turn_model if isinstance(turn_model, str) else None,
                    provider=turn_provider if isinstance(turn_provider, str) else None,
                )
            except RuntimeError as e:
                return make_error_response(
                    message=str(e),
                    usage=zero_usage(),
                )
            llm_usage = llm_usage if isinstance(llm_usage, dict) else {}
            llm_prompt = _safe_int(llm_usage.get("prompt_tokens"), 0)
            llm_completion = _safe_int(llm_usage.get("completion_tokens"), 0)
            llm_time = _safe_float(llm_usage.get("total_time"), 0.0)
            usage = {
                "prompt_tokens": prompt_tokens + llm_prompt,
                "completion_tokens": llm_completion,
                "total_tokens": prompt_tokens + llm_prompt + llm_completion,
                "total_time": round(_help_duration + llm_time, 2),
            }
            docs = list(documents) if isinstance(documents, list) else []
            all_sources = _build_sources(results, docs, HELP_COLLECTION)
            if answer is None:
                # Isolated call failed or returned empty text:
                # cited sources so the main agent still answers.
                return make_success_response(
                    message=(
                        f"Resultados de '{HELP_COLLECTION}' "
                        "(sin respuesta aislada, solo fuentes)."
                    ),
                    data={"answer": "", "sources": all_sources},
                    usage=usage,
                )
            sources = _select_cited_sources(
                all_sources, cited if isinstance(cited, list) else []
            )
            if cited and not sources:
                # The isolated answer cites nothing real (every [N]
                # is outside the sent chunks): cited sources so the
                # main agent can still answer.
                return make_success_response(
                    message=(
                        f"Resultados de '{HELP_COLLECTION}' "
                        "(citas inválidas, solo fuentes)."
                    ),
                    data={"answer": "", "sources": all_sources},
                    usage=usage,
                )
            if cited:
                message = f"Respuesta de '{HELP_COLLECTION}' (con citas)."
            else:
                message = f"Respuesta de '{HELP_COLLECTION}' (sin citas)."
            return make_success_response(
                message=message,
                data={"answer": answer, "sources": sources},
                usage=usage,
            )
        except Exception as e:
            logger.exception("Error in search_help: %s", e)
            return make_error_response(
                message="Error consultando la documentación interna.",
                usage=zero_usage(),
            )
