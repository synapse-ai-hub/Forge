"""SearchMemoryMixin — native tool search_memory."""

import logging

from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.rag_helpers import MEMORY_COLLECTION

logger = logging.getLogger(__name__)


class SearchMemoryMixin:
    """Native tool ``search_memory``: search the past conversations of the user (long-term memory)."""

    async def search_memory(self, query: str, limit: int = 10, prompt: str | None = None) -> dict:
            """Search the user's past conversations (long-term memory).

            Use it when the user asks about previous conversations or mentions
            information that is not in the current context.

            Queries the ``agent_conversations`` Chroma collection (indexed
            automatically at the end of every turn) through the shared RAG
            core (no rerank): an isolated LLM call answers citing ``[N]``
            backed by ``sources``, so the raw fragments stay out of the main
            context. The current session is excluded except for the turns
            that are no longer loaded in context — those covered by the
            latest summary and those cut off by the ``max_turns`` window —
            which only live in the index.

            Args:
                query: Natural language query describing what to look for in past
                    conversations.
                limit: Maximum number of fragments to consider (default 10).
                prompt: Optional user message or extra context from the
                    calling agent, always relative to the search; it helps
                    the isolated call prioritize.

            Returns:
                dict with ``{status, message, data, usage}``. ``data`` holds
                ``answer`` (isolated text with final ``[N]`` citations, empty
                on sources-only fallback) and ``sources`` per cited fragment.
            """
            try:
                if not query or not query.strip():
                    return make_error_response(
                        message="La consulta no puede estar vacía.",
                        usage=zero_usage(),
                    )

                from backend.agent.utils.vector_db import get_vector_db

                db = get_vector_db()
                try:
                    db.get_collection(MEMORY_COLLECTION)
                except ValueError:
                    return make_success_response(
                        message="Todavía no hay conversaciones indexadas.",
                        data={"answer": "", "sources": []},
                        usage=zero_usage(),
                    )

                return await self._rag_query(
                    MEMORY_COLLECTION,
                    query,
                    rerank=False,
                    n_results=max(1, int(limit)),
                    prompt=prompt,
                    where=self._memory_where_filter(),
                )
            except Exception as e:
                logger.exception("Error in search_memory: %s", e)
                return make_error_response(
                    message="Error buscando en conversaciones anteriores.",
                    usage=zero_usage(),
                )

    def _memory_where_filter(self) -> dict | None:
        """Build the Chroma where filter for the current session boundary.

        The current session is excluded, except for its turns below the
        first turn loaded in context (covered by the latest summary or
        cut off by the ``max_turns`` window), which only live in the
        index. Any failure falls back to excluding the whole session.

        Returns:
            Chroma where dict, or None when no current session resolves.
        """
        from backend.agent.utils.loop_helpers import _tool_call_ctx

        _snap = _tool_call_ctx.get()
        current_session_id = (
            _snap.get("parent_session_id") if _snap is not None
            else getattr(self, "_current_session_id", None)
        )
        if not current_session_id:
            return None

        where: dict = {"session_id": {"$ne": current_session_id}}
        try:
            session_config = _snap.get("session_config") if _snap is not None else None
            max_turns = -1
            if isinstance(session_config, dict):
                ctx = session_config.get("context_window") or {}
                if isinstance(ctx, dict):
                    max_turns = int(ctx.get("max_turns", -1))
            first_loaded = self._first_loaded_turn(current_session_id, max_turns)
        except Exception as exc:
            logger.warning("No se pudo calcular el corte de contexto de la sesión: %s", exc)
            return where

        if first_loaded > 1:
            where = {
                "$or": [
                    {"session_id": {"$ne": current_session_id}},
                    {
                        "$and": [
                            {"session_id": current_session_id},
                            {"turn_number": {"$lt": first_loaded}},
                            {"role": "turn"},
                        ]
                    },
                ]
            }
        return where

    def _first_loaded_turn(self, session_id: str, max_turns: int) -> int:
        """First turn number loaded in context for the session.

        Mirrors ``build_initial_messages``: the latest summary replaces
        the history up to its turn and counts as one unit in the
        ``max_turns`` window; without a summary the window is the last
        ``max_turns`` completed turns.

        Args:
            session_id: Session to inspect.
            max_turns: Configured context window cut (-1 = unlimited).

        Returns:
            First loaded turn number (1 when everything is loaded).
        """
        from backend.agent.utils.db import get_connection
        from backend.agent.utils.summary_service import get_latest_summary

        with get_connection() as conn:
            row = conn.execute(
                "SELECT MAX(turn_number) AS max_turn FROM messages WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        max_turn = int(row["max_turn"]) if row and row["max_turn"] is not None else 0
        # The current turn's user row is already saved, but that turn is
        # not indexed yet (indexing runs at turn end): completed turns
        # end at max_turn - 1.
        completed = max(0, max_turn - 1)

        summary_turn: int | None = None
        summary_row = get_latest_summary(session_id)
        if summary_row and str(summary_row.get("content") or "").strip():
            summary_turn = int(summary_row.get("turn_number") or 0)

        if summary_turn is None:
            if max_turns and max_turns > 0:
                return max(1, completed - max_turns + 1)
            return 1

        if not max_turns or max_turns <= 0:
            return summary_turn + 1

        post_count = max(0, completed - summary_turn)
        if post_count >= max_turns:
            return completed - max_turns + 1
        if max_turns > 1:
            return max(summary_turn + 1, completed - max_turns + 2)
        return summary_turn + 1
