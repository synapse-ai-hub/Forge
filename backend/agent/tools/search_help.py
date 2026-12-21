"""SearchHelpMixin — native tool search_help."""

import logging

from backend.agent.utils.contract import make_error_response, zero_usage
from backend.agent.utils.rag_helpers import HELP_COLLECTION

logger = logging.getLogger(__name__)


class SearchHelpMixin:
    """Native tool ``search_help``: query the internal help documentation."""

    async def search_help(self, query: str, prompt: str | None = None) -> dict:
        """Query the internal help documentation (``help`` collection).

        Finds the sections most similar to the query inside the internal
        help collection through the shared RAG core (no rerank, top 5
        sections) and answers with an isolated LLM call (never the chat
        LLM), so the retrieved sections stay out of the main context.
        The isolated call answers plain text citing with ``[N]`` backed
        by ``sources``. Always available to every agent, like
        ``search_memory``: it does not depend on the ``rag`` tool or on
        any collection selection.

        Args:
            query: Natural language query about the system itself (agent
                functioning, tools, sub-agents, configuration).
            prompt: Optional user message or extra context from the
                calling agent, always relative to the search; it helps
                the isolated call prioritize.

        Returns:
            dict with ``{status, message, data, usage}``. ``data`` holds
            ``answer`` (isolated text with final ``[N]`` citations, empty
            on sources-only fallback) and ``sources``
            (``{id, collection, url, filename, chunk_number,
            source_number}`` per cited section, references only). The raw
            section texts never go back to the agent context: only the
            isolated answer and its cited references are returned; the
            frontend fetches the full text from Chroma for the modal.
        """
        try:
            return await self._rag_query(
                HELP_COLLECTION,
                query,
                rerank=False,
                prompt=prompt,
                n_results=5,
            )
        except Exception as e:
            logger.exception("Error in search_help: %s", e)
            return make_error_response(
                message="Error consultando la documentación interna.",
                usage=zero_usage(),
            )
