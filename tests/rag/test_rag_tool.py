"""Mocked end-to-end tests for the ``rag`` tool wiring (T3).

A fake vector DB and a fake isolated answer cover every branch of
``RagMixin.rag``: validation errors, empty results, cited answer,
raw-chunks fallbacks, invalid citations, no-citation answers,
``RuntimeError`` propagation, usage computed before branches and the
``data.answer/results/sources`` contract keys.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from backend.agent.tools.rag import RagMixin


class _FakeEmbed:
    model_name = "fake-embed"

    def count_tokens(self, texts: list[str]) -> int:
        """Return a fixed token count for the query embedding."""
        return 7


class _FakeDB:
    def __init__(self, hits: list[dict] | None = None) -> None:
        """Build a fake DB returning the given chunk hits."""
        self.hits = hits if hits is not None else []
        self.embed_func = _FakeEmbed()
        self.last_n_results: int | None = None

    def get_collection(self, name: str) -> str:
        """Return the collection or raise for the missing one."""
        if name == "__missing__":
            raise ValueError("no existe")
        return name

    def query(self, collection: str, query: str, n_results: int = 5) -> dict:
        """Return the configured hits in Chroma shape."""
        self.last_n_results = n_results
        hits = self.hits[:n_results]
        return {
            "ids": [[h["id"] for h in hits]],
            "documents": [[h["text"] for h in hits]],
            "metadatas": [[h["meta"] for h in hits]],
            "distances": [[0.1] * len(hits)],
        }


def _hits() -> list[dict]:
    """Two chunks: one numbered 45, one pre-numbering."""
    return [
        {"id": "a", "text": "texto uno", "meta": {"source_number": 45}},
        {"id": "b", "text": "texto dos", "meta": {}},
    ]


def _run(coro):
    """Run an async tool call synchronously (repo convention)."""
    return asyncio.run(coro)


def _patched(db: _FakeDB, answer: tuple | Exception):
    """Patch vector DB, isolated answer and spend recording."""
    llm = AsyncMock()
    if isinstance(answer, Exception):
        llm.side_effect = answer
    else:
        llm.return_value = answer
    return (
        patch("backend.agent.utils.vector_db.get_vector_db", return_value=db),
        patch("backend.agent.tools.rag._llm_answer", llm),
        patch("backend.agent.utils.spend_handler.record_external_usage"),
    )


def test_empty_query_is_error() -> None:
    """An empty query returns an error contract."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, ("x", [], {}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "   "))
    assert result["status"] == "error"
    assert result["data"] is None


def test_missing_collection_is_error() -> None:
    """An unknown collection returns an error contract."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, ("x", [], {}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("__missing__", "hola"))
    assert result["status"] == "error"


def test_no_results_returns_empty_answer() -> None:
    """Zero hits succeed with empty answer and no sources."""
    db = _FakeDB([])
    get_db, llm, spend = _patched(db, ("x", [], {}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola"))
    assert result["status"] == "success"
    assert result["data"]["answer"] == ""
    assert result["data"]["sources"] == []
    assert set(result["data"].keys()) == {"answer", "results", "sources"}


def test_cited_answer_filters_sources_and_sums_usage() -> None:
    """A cited answer keeps only backing sources and sums usage."""
    db = _FakeDB(_hits())
    usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_time": 1.5}
    get_db, llm, spend = _patched(db, ("Esto [45].", [45], usage))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola"))
    assert result["status"] == "success"
    assert "(con citas)" in result["message"]
    assert result["data"]["answer"] == "Esto [45]."
    assert [s["id"] for s in result["data"]["sources"]] == ["a"]
    assert result["data"]["sources"][0]["source_number"] == 45
    assert result["usage"]["prompt_tokens"] == 107
    assert result["usage"]["completion_tokens"] == 20
    assert result["usage"]["total_tokens"] == 127
    assert result["usage"]["total_time"] >= 1.5


def test_answer_none_falls_back_to_raw_chunks() -> None:
    """A failed isolated call degrades to raw chunks with empty answer."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, (None, [], {"prompt_tokens": 3}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola"))
    assert result["status"] == "success"
    assert "(sin respuesta aislada, chunks crudos)" in result["message"]
    assert result["data"]["answer"] == ""
    assert [s["id"] for s in result["data"]["sources"]] == ["a", "b"]


def test_cited_without_match_falls_back_to_raw_chunks() -> None:
    """Citations outside the sent chunks degrade to raw chunks."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, ("Esto [99999].", [99999], {}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola"))
    assert result["status"] == "success"
    assert "(citas inválidas, chunks crudos)" in result["message"]
    assert result["data"]["answer"] == ""
    assert [s["id"] for s in result["data"]["sources"]] == ["a", "b"]


def test_answer_without_citations_keeps_empty_sources() -> None:
    """An answer with no citations succeeds with no sources."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, ("No sé.", [], {}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola"))
    assert result["status"] == "success"
    assert "(sin citas)" in result["message"]
    assert result["data"]["answer"] == "No sé."
    assert result["data"]["sources"] == []


def test_runtime_error_is_error_contract() -> None:
    """A missing model surfaces as an error with zero usage."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, RuntimeError("sin modelo"))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola"))
    assert result["status"] == "error"
    assert result["data"] is None
    assert result["usage"]["prompt_tokens"] == 0


def test_rerank_fetches_more_candidates() -> None:
    """rerank=true queries 20 candidates; 'true' string also works."""
    db = _FakeDB(_hits())
    get_db, llm, spend = _patched(db, ("Esto [45].", [45], {}))
    with get_db, llm, spend:
        result = _run(RagMixin().rag("col", "hola", rerank="true"))
    assert result["status"] == "success"
    assert db.last_n_results == 20
