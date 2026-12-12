"""RAG sources transport: source_number survives normalization.

Covers ``normalize_rag_source`` (carries a valid ``source_number``,
drops invalid ones) and ``extract_rag_sources`` (keeps the number
from a ``rag`` tool contract result).
"""

from __future__ import annotations

from backend.agent.utils.rag_sources import (
    extract_rag_sources,
    normalize_rag_source,
)


def test_normalize_carries_valid_source_number() -> None:
    """A valid source_number passes through normalization."""
    source = normalize_rag_source(
        {"id": "a", "source_number": 45, "excerpt": "texto"}
    )
    assert source is not None
    assert source["source_number"] == 45


def test_normalize_drops_invalid_source_number() -> None:
    """Invalid numbers become None instead of breaking the source."""
    for raw_number in (0, -3, True, 3.5, "x", None, [6]):
        source = normalize_rag_source(
            {"id": "a", "source_number": raw_number, "excerpt": "texto"}
        )
        assert source is not None
        assert source["source_number"] is None
    assert normalize_rag_source(
        {"id": "a", "source_number": "45", "excerpt": "texto"}
    )["source_number"] == 45


def test_normalize_still_rejects_unusable_entries() -> None:
    """Missing id or non-dict entries are still dropped."""
    assert normalize_rag_source({"source_number": 45}) is None
    assert normalize_rag_source("no-dict") is None
    assert normalize_rag_source(None) is None


def test_extract_keeps_source_number_from_tool_result() -> None:
    """extract_rag_sources keeps source_number from data.sources."""
    result = {
        "status": "success",
        "data": {
            "sources": [
                {"id": "a", "source_number": 45, "excerpt": "uno"},
                {"id": "b", "excerpt": "dos"},
            ]
        },
    }
    sources = extract_rag_sources(result)
    assert [s["source_number"] for s in sources] == [45, None]
