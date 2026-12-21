"""Global source_number: validation, ingestion prep and backfill.

Covers ``_valid_source_number``, ``VectorDB.prepare_source_numbers``
(fresh global numbering, cross-collection uniqueness, stored skip,
failure fallback), ``assign_global_reference_ids`` (seed path) and
``VectorDB.backfill_reference_ids``. Reference ids live in the
``vector_references`` table, so DB-touching tests run against an
isolated temporary SQLite file.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import backend.agent.utils.db as db_module  # noqa: E402
import backend.agent.utils.vector_db as vdb_module  # noqa: E402
from backend.agent.utils.vector_db import (  # noqa: E402
    VectorDB,
    _valid_source_number,
    assign_global_reference_ids,
)


def _isolated_db() -> str:
    """Point the reference table at a fresh temporary SQLite file."""
    path = str(Path(tempfile.mkdtemp()) / "agent.db")
    db_module.DB_PATH = path
    vdb_module._REFERENCE_TABLE_READY = False
    return path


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


def _db_multi(cols: dict[str, _FakeCol]) -> VectorDB:
    """VectorDB without __init__: get_collection resolves by name."""
    db = VectorDB.__new__(VectorDB)
    db.get_collection = lambda name: cols[name]  # type: ignore[method-assign]
    db.list_collections = lambda: [  # type: ignore[method-assign]
        {"name": name, "metadata": {}} for name in cols
    ]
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


def test_prepare_numbers_fresh_collection() -> None:
    """New chunks in an empty collection take 1, 2 in order."""
    _isolated_db()
    col = _FakeCol([], [])
    out = VectorDB.prepare_source_numbers(
        _db(col), "col", ["a", "b"], [{}, {}]
    )
    assert out is not None
    assert [m["source_number"] for m in out] == [1, 2]


def test_prepare_global_across_collections() -> None:
    """Ids never restart per collection: one global sequence."""
    _isolated_db()
    db = _db_multi({"col_a": _FakeCol([], []), "col_b": _FakeCol([], [])})
    out_a = VectorDB.prepare_source_numbers(db, "col_a", ["a"], [{}])
    out_b = VectorDB.prepare_source_numbers(db, "col_b", ["x"], [{}])
    assert out_a is not None and out_b is not None
    assert out_a[0]["source_number"] == 1
    assert out_b[0]["source_number"] == 2


def test_prepare_reuses_id_for_same_document() -> None:
    """The same (collection, chunk) always resolves to the same id."""
    _isolated_db()
    col = _FakeCol([], [])
    db = _db(col)
    first = VectorDB.prepare_source_numbers(db, "col", ["a"], [{}])
    second = VectorDB.prepare_source_numbers(db, "col", ["a"], [{}])
    assert first is not None and second is not None
    assert first[0]["source_number"] == second[0]["source_number"] == 1


def test_prepare_skips_stored_with_number() -> None:
    """Stored ids carrying a valid number keep their metadata."""
    _isolated_db()
    col = _FakeCol(["a"], [{"source_number": 45}], stored={"a"})
    out = VectorDB.prepare_source_numbers(
        _db(col), "col", ["a"], [{"source_number": 45}]
    )
    assert out is not None
    assert out[0]["source_number"] == 45


def test_prepare_assigns_stored_without_number() -> None:
    """Stored ids without a number get their global id assigned."""
    _isolated_db()
    col = _FakeCol(["a"], [{}], stored={"a"})
    out = VectorDB.prepare_source_numbers(_db(col), "col", ["a"], [{}])
    assert out is not None
    assert out[0]["source_number"] == 1


def test_prepare_none_stays_none() -> None:
    """None metadatas mean nothing to number."""
    col = _FakeCol([], [])
    assert VectorDB.prepare_source_numbers(_db(col), "col", ["a"], None) is None


def test_prepare_failure_returns_input_unchanged() -> None:
    """A failing collection lookup never breaks the ingestion."""
    db = VectorDB.__new__(VectorDB)

    def _boom(name: str) -> Any:
        raise RuntimeError("db down")

    db.get_collection = _boom  # type: ignore[method-assign]
    metas = [{"filename": "f.pdf"}]
    assert VectorDB.prepare_source_numbers(db, "col", ["a"], metas) == metas


def test_assign_global_reference_ids_seed_path() -> None:
    """Seed-style assignment numbers metadatas without a VectorDB."""
    _isolated_db()
    out = assign_global_reference_ids("help", ["s1", "s2"], [{}, {}])
    assert [m["source_number"] for m in out] == [1, 2]
    again = assign_global_reference_ids("help", ["s1"], [{}])
    assert again[0]["source_number"] == 1


def test_add_documents_wires_numbering() -> None:
    """add_documents stores metadatas with numbers filled."""
    _isolated_db()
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

    _isolated_db()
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


def test_backfill_reference_ids_assigns_and_is_idempotent() -> None:
    """Backfill numbers every stored doc once; reruns update nothing."""
    _isolated_db()
    col = _FakeCol(
        ["a", "b"],
        [{"chunk_number": 0}, {"chunk_number": 1, "source_number": 99}],
    )
    db = _db_multi({"col": col})
    first = VectorDB.backfill_reference_ids(db)
    assert first == {"documents": 2, "updated": 2}
    assert [m[0]["source_number"] for _, m in col.updated] == [1, 2]
    # Simulate persisted numbers for the rerun.
    col._metas = [
        {"chunk_number": 0, "source_number": 1},
        {"chunk_number": 1, "source_number": 2},
    ]
    second = VectorDB.backfill_reference_ids(db)
    assert second == {"documents": 2, "updated": 0}
