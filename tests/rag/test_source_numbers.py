"""Per-collection source_number: validation, ingestion prep and backfill plan.

Covers ``_valid_source_number``, ``VectorDB.max_source_number``,
``VectorDB.prepare_source_numbers`` (fresh numbering, stored skip,
explicit kept with counter bump, failure fallback) and
``plan_backfill`` ordering (chunk_number, id tiebreak, valid skipped).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from backend.agent.utils.vector_db import (  # noqa: E402
    VectorDB,
    _valid_source_number,
)

from docs.backfill.backfill_source_numbers import plan_backfill  # noqa: E402


class _FakeCol:
    def __init__(
        self,
        ids: list[str],
        metadatas: list[dict[str, Any]],
        stored: set[str] | None = None,
    ) -> None:
        """Fake Chroma collection answering get/update in memory."""
        self._ids = ids
        self._metas = metadatas
        self._stored = stored if stored is not None else set(ids)
        self.updated: list[tuple[list[str], list[dict]]] = []
        self.added: list[dict[str, Any]] = []

    def get(
        self,
        ids: list[str] | None = None,
        include: list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Serve stored-ids lookups and full metadata scans."""
        if ids is not None:
            return {"ids": [i for i in ids if i in self._stored]}
        return {"ids": list(self._ids), "metadatas": list(self._metas)}

    def update(self, ids: list[str], metadatas: list[dict]) -> None:
        """Record metadata updates."""
        self.updated.append((ids, metadatas))

    def add(
        self,
        ids: list[str],
        documents: list[str] | None = None,
        metadatas: list[dict] | None = None,
        embeddings: list[list[float]] | None = None,
    ) -> None:
        """Record added chunks as stored."""
        self.added.append(
            {"ids": ids, "documents": documents, "metadatas": metadatas}
        )
        self._stored.update(ids)


def _db(col: _FakeCol) -> VectorDB:
    """VectorDB without __init__: only get_collection is stubbed."""
    db = VectorDB.__new__(VectorDB)
    db.get_collection = lambda name: col  # type: ignore[method-assign]
    return db


def test_valid_source_number() -> None:
    """Ints >= 1 pass; bool, floats, strings and < 1 fail."""
    assert _valid_source_number(45) == 45
    assert _valid_source_number("45") == 45
    assert _valid_source_number(45.0) == 45
    assert _valid_source_number(0) is None
    assert _valid_source_number(-3) is None
    assert _valid_source_number(True) is None
    assert _valid_source_number(3.5) is None
    assert _valid_source_number("x") is None
    assert _valid_source_number(None) is None
    assert _valid_source_number([6]) is None


def test_max_source_number_reads_highest() -> None:
    """max_source_number returns the highest valid stored number."""
    col = _FakeCol(["a", "b", "c"], [{"source_number": 45}, {}, {"source_number": "x"}])
    assert VectorDB.max_source_number(_db(col), "col") == 45


def test_max_source_number_empty_is_zero() -> None:
    """No valid numbers means the counter starts at 1."""
    col = _FakeCol([], [])
    assert VectorDB.max_source_number(_db(col), "col") == 0


def test_prepare_numbers_fresh_collection() -> None:
    """New chunks in an empty collection take 1, 2, 3 in order."""
    col = _FakeCol([], [])
    out = VectorDB.prepare_source_numbers(
        _db(col), "col", ["a", "b"], [{}, {}]
    )
    assert out is not None
    assert [m["source_number"] for m in out] == [1, 2]


def test_prepare_skips_stored_and_continues_counter() -> None:
    """Stored ids keep metadata; new ones continue from the max."""
    col = _FakeCol(
        ["a", "b"],
        [{"source_number": 45}, {}],
        stored={"a"},
    )
    out = VectorDB.prepare_source_numbers(
        _db(col), "col", ["a", "b"], [{"source_number": 45}, {}]
    )
    assert out is not None
    assert [m["source_number"] for m in out] == [45, 46]


def test_prepare_keeps_explicit_and_bumps_counter() -> None:
    """Explicit valid numbers are kept; later chunks move past them."""
    col = _FakeCol([], [])
    out = VectorDB.prepare_source_numbers(
        _db(col), "col", ["a", "b"], [{"source_number": 10}, {}]
    )
    assert out is not None
    assert [m["source_number"] for m in out] == [10, 11]


def test_prepare_none_stays_none() -> None:
    """None metadatas mean nothing to number."""
    col = _FakeCol([], [])
    assert VectorDB.prepare_source_numbers(_db(col), "col", ["a"], None) is None


def test_prepare_reassigns_stale_and_duplicate_explicits() -> None:
    """Explicit numbers below the counter are reassigned, never duplicated."""
    col = _FakeCol(["old"], [{"source_number": 45}])
    out = VectorDB.prepare_source_numbers(
        _db(col), "col", ["a", "b"], [{"source_number": 5}, {"source_number": 5}]
    )
    assert out is not None
    assert [m["source_number"] for m in out] == [46, 47]


def test_prepare_failure_returns_input_unchanged() -> None:
    """A failing collection lookup never breaks the ingestion."""
    db = VectorDB.__new__(VectorDB)

    def _boom(name: str) -> Any:
        raise RuntimeError("db down")

    db.get_collection = _boom  # type: ignore[method-assign]
    metas = [{"filename": "f.pdf"}]
    assert VectorDB.prepare_source_numbers(db, "col", ["a"], metas) == metas


def test_add_documents_wires_numbering() -> None:
    """add_documents stores metadatas with numbers filled."""
    col = _FakeCol([], [])
    VectorDB.add_documents(
        _db(col), "col", ["a", "b"], ["uno", "dos"], [{}, {}]
    )
    assert len(col.added) == 1
    stored_metas = col.added[0]["metadatas"]
    assert [m["source_number"] for m in stored_metas] == [1, 2]


def test_add_documents_batched_wires_numbering() -> None:
    """add_documents_batched stores metadatas with numbers filled."""
    import asyncio

    col = _FakeCol([], [])

    async def _run() -> None:
        db = _db(col)
        async for _ in db.add_documents_batched(
            "col",
            ["a", "b"],
            ["uno", "dos"],
            [{}, {}],
            pace_seconds=0.0,
            safety_seconds=0.0,
        ):
            pass

    asyncio.run(_run())
    assert len(col.added) == 1
    stored_metas = col.added[0]["metadatas"]
    assert [m["source_number"] for m in stored_metas] == [1, 2]


def test_plan_backfill_orders_by_chunk_number() -> None:
    """Backfill numbers follow chunk_number order with id tiebreak."""
    planned = plan_backfill(
        ["c", "a", "b"],
        [{"chunk_number": 2}, {"chunk_number": 0}, {"chunk_number": 1}],
    )
    assert [(doc_id, number) for doc_id, _, number in planned] == [
        ("a", 1),
        ("b", 2),
        ("c", 3),
    ]


def test_plan_backfill_skips_numbered() -> None:
    """Chunks with a valid number are left out of the plan."""
    planned = plan_backfill(
        ["a", "b"],
        [{"chunk_number": 0, "source_number": 45}, {"chunk_number": 1}],
    )
    assert [(doc_id, number) for doc_id, _, number in planned] == [("b", 1)]
    assert planned[0][1]["source_number"] == 1
    assert planned[0][1]["chunk_number"] == 1


def test_plan_backfill_starts_after_existing_max() -> None:
    """Partial collections continue from max + 1, never from 1."""
    planned = plan_backfill(
        ["a", "b"],
        [{"chunk_number": 0, "source_number": 45}, {"chunk_number": 1}],
        start=46,
    )
    assert [(doc_id, number) for doc_id, _, number in planned] == [("b", 46)]


def test_backfill_collection_continues_on_rerun() -> None:
    """A second pass (e.g. after --limit) numbers the rest, no duplicates."""
    from docs.backfill.backfill_source_numbers import backfill_collection

    col = _FakeCol(
        ["a", "b", "c"],
        [{"chunk_number": 0}, {"chunk_number": 1}, {"chunk_number": 2}],
    )
    db = _db(col)
    first = backfill_collection(db, "col", limit=2)
    assert first == {"total": 3, "numbered": 2, "updated": 2}
    # Simulate persisted numbers for the rerun.
    col._metas = [
        {"chunk_number": 0, "source_number": 1},
        {"chunk_number": 1, "source_number": 2},
        {"chunk_number": 2},
    ]
    second = backfill_collection(db, "col")
    assert second == {"total": 3, "numbered": 1, "updated": 1}
    assert col.updated[-1][1][0]["source_number"] == 3
    # Third pass: nothing left to number.
    col._metas = [
        {"chunk_number": 0, "source_number": 1},
        {"chunk_number": 1, "source_number": 2},
        {"chunk_number": 2, "source_number": 3},
    ]
    third = backfill_collection(db, "col")
    assert third == {"total": 3, "numbered": 0, "updated": 0}


def test_backfill_updates_metadata_only() -> None:
    """Backfill uses update (full metadata), never add or embeddings."""
    from docs.backfill.backfill_source_numbers import backfill_collection

    col = _FakeCol(["a"], [{"chunk_number": 0, "filename": "f.pdf"}])
    backfill_collection(_db(col), "col")
    assert col.added == []
    assert len(col.updated) == 1
    assert col.updated[0][1][0] == {
        "chunk_number": 0,
        "filename": "f.pdf",
        "source_number": 1,
    }
