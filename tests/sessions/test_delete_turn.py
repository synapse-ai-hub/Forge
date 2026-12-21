"""Delete one conversation turn and renumber later turns.

Runs the real ``SessionManager.delete_turn`` against an isolated SQLite
database in a temp folder, with a fake in-memory Chroma collection, so
the user's ``agent.db`` and vector store are never touched.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import chromadb
import pytest

from backend.agent.session import SessionManager
from backend.agent.utils.session_helpers import shift_turn_chunk_id, turn_from_chunk_id
from backend.agent.utils import vector_db as vector_db_module

SESSION = "s1"
NOW = "2026-12-21T00:00:00"


class _FakeVectorDB:
    """Minimal stand-in for ``VectorDB`` over an ephemeral collection."""

    def __init__(self, collection) -> None:
        self._collection = collection

    def get_collection(self, name: str):
        return self._collection

    def add_documents(self, name, ids=None, documents=None, metadatas=None):
        self._collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=[[0.0] * 8 for _ in (ids or [])],
        )


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated DB + fake Chroma.

    Returns:
        ``(session_manager, db_path, collection)``.
    """
    db_path = str(tmp_path / "agent.db")
    sm = SessionManager(db_path)
    sm.create_session(SESSION)
    client = chromadb.EphemeralClient()
    collection = client.get_or_create_collection("agent_conversations")
    monkeypatch.setattr(
        vector_db_module, "get_vector_db", lambda: _FakeVectorDB(collection)
    )
    return sm, db_path, collection


def _seed_turns(sm: SessionManager, count: int) -> None:
    """Create ``count`` answered turns (user + assistant each)."""
    for turn in range(1, count + 1):
        sm.save_message(SESSION, "user", content=f"pregunta {turn}", turn_number=turn)
        sm.save_message(
            SESSION,
            "assistant",
            content=f"respuesta {turn}",
            turn_number=turn,
            model="model-a",
            provider="provider-a",
            status="success",
        )


def _sql(db_path: str, query: str, params: tuple = ()) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(query, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def _turns(db_path: str) -> list[int]:
    return [
        r[0]
        for r in _sql(
            db_path,
            "SELECT DISTINCT turn_number FROM messages WHERE session_id = ? ORDER BY 1",
            (SESSION,),
        )
    ]


def test_delete_middle_turn_renumbers_all_tables(env) -> None:
    """Deleting turn 2 of 5 shifts every per-turn table down by one."""
    sm, db_path, _collection = env
    _seed_turns(sm, 5)
    _sql(db_path, "INSERT INTO message_feedback (session_id, turn_number, feedback_type, created_at, updated_at) VALUES (?, 2, 'up', ?, ?)", (SESSION, NOW, NOW))
    _sql(db_path, "INSERT INTO message_feedback (session_id, turn_number, feedback_type, created_at, updated_at) VALUES (?, 3, 'down', ?, ?)", (SESSION, NOW, NOW))
    _sql(db_path, "INSERT INTO message_feedback (session_id, turn_number, feedback_type, created_at, updated_at) VALUES (?, 5, 'up', ?, ?)", (SESSION, NOW, NOW))
    _sql(db_path, "INSERT INTO attachments (session_id, turn_number, file_name, content, created_at) VALUES (?, 2, 'a.txt', X'02', ?)", (SESSION, NOW))
    _sql(db_path, "INSERT INTO attachments (session_id, turn_number, file_name, content, created_at) VALUES (?, 4, 'b.txt', X'04', ?)", (SESSION, NOW))
    _sql(db_path, "INSERT INTO error_log (session_id, turn_number, exception, created_at) VALUES (?, 3, 'boom', ?)", (SESSION, NOW))
    _sql(db_path, "INSERT INTO step_frontier (session_id, turn_number, step, tool_name, created_at, updated_at) VALUES (?, 2, 1, 'tool', ?, ?)", (SESSION, NOW, NOW))
    _sql(db_path, "INSERT INTO step_frontier (session_id, turn_number, step, tool_name, created_at, updated_at) VALUES (?, 4, 1, 'tool', ?, ?)", (SESSION, NOW, NOW))
    for turn in range(1, 6):
        _sql(db_path, "INSERT INTO turn_latency (session_id, turn_number, latency) VALUES (?, ?, ?)", (SESSION, turn, float(turn)))

    result = sm.delete_turn(SESSION, 2)

    assert result["status"] == "success"
    assert result["data"]["deleted_turn"] == 2
    assert _turns(db_path) == [1, 2, 3, 4]
    # Feedback follows its turn: old 3 (down) is now 2, old 5 (up) is now 4.
    assert _sql(db_path, "SELECT turn_number, feedback_type FROM message_feedback WHERE session_id = ? ORDER BY 1", (SESSION,)) == [(2, "down"), (4, "up")]
    # Attachment of the deleted turn is gone; the later one shifted intact.
    assert _sql(db_path, "SELECT turn_number, file_name FROM attachments WHERE session_id = ? ORDER BY 1", (SESSION,)) == [(3, "b.txt")]
    assert _sql(db_path, "SELECT turn_number FROM error_log WHERE session_id = ?", (SESSION,)) == [(2,)]
    # Frontier rows follow their turns too: old 4 is now 3, old 2 is gone.
    assert _sql(db_path, "SELECT turn_number FROM step_frontier WHERE session_id = ? ORDER BY 1", (SESSION,)) == [(3,)]
    # Latency values follow their turns.
    assert _sql(db_path, "SELECT turn_number, latency FROM turn_latency WHERE session_id = ? ORDER BY 1", (SESSION,)) == [(1, 1.0), (2, 3.0), (3, 4.0), (4, 5.0)]


def test_delete_last_and_first_turn(env) -> None:
    """Boundary turns delete cleanly and renumber the rest."""
    sm, db_path, _collection = env
    _seed_turns(sm, 4)

    assert sm.delete_turn(SESSION, 4)["status"] == "success"
    assert _turns(db_path) == [1, 2, 3]

    assert sm.delete_turn(SESSION, 1)["status"] == "success"
    assert _turns(db_path) == [1, 2]
    contents = [
        r[0]
        for r in _sql(
            db_path,
            "SELECT content FROM messages WHERE session_id = ? AND role = 'user' ORDER BY turn_number",
            (SESSION,),
        )
    ]
    assert contents == ["pregunta 2", "pregunta 3"]


def test_delete_nonexistent_turn_errors_and_keeps_db(env) -> None:
    """A missing turn is an error and writes nothing."""
    sm, db_path, _collection = env
    _seed_turns(sm, 3)

    result = sm.delete_turn(SESSION, 99)

    assert result["status"] == "error"
    assert _turns(db_path) == [1, 2, 3]


def test_vector_references_out_of_order_no_collision(env) -> None:
    """Refs indexed out of order (turn 11 before turn 2) renumber safely."""
    sm, db_path, _collection = env
    _seed_turns(sm, 11)
    for turn in range(11, 0, -1):
        chunk_id = f"{SESSION}__turn_{turn}"
        _sql(
            db_path,
            "INSERT INTO vector_references (collection, chunk_id, value, created_at) VALUES ('agent_conversations', ?, ?, ?)",
            (
                chunk_id,
                '{"collection": "agent_conversations", "chunk_id": "%s"}' % chunk_id,
                NOW,
            ),
        )

    _sql(
        db_path,
        "INSERT INTO vector_references (collection, chunk_id, value, created_at) VALUES ('agent_conversations', ?, ?, ?)",
        (
            f"{SESSION}__turn_3_c1",
            '{"collection": "agent_conversations", "chunk_id": "%s__turn_3_c1"}' % SESSION,
            NOW,
        ),
    )

    result = sm.delete_turn(SESSION, 2)

    assert result["status"] == "success"
    ids = [
        r[0]
        for r in _sql(
            db_path,
            "SELECT chunk_id FROM vector_references WHERE collection = 'agent_conversations' ORDER BY chunk_id",
        )
    ]
    # Old turn 3 now occupies __turn_2; old turn 11 is __turn_10.
    assert f"{SESSION}__turn_11" not in ids
    assert f"{SESSION}__turn_10" in ids
    assert f"{SESSION}__turn_2" in ids
    assert f"{SESSION}__turn_2_c1" in ids
    assert f"{SESSION}__turn_1" in ids
    assert len(ids) == 11
    values = _sql(
        db_path,
        "SELECT value FROM vector_references WHERE chunk_id = ?",
        (f"{SESSION}__turn_10",),
    )
    assert f"{SESSION}__turn_10" in values[0][0]


def test_chroma_docs_moved_preserving_embeddings(env) -> None:
    """Later turns' documents move to new ids with their embeddings."""
    sm, _db_path, collection = env
    _seed_turns(sm, 4)
    ids, docs, metas, embs = [], [], [], []
    for turn in range(1, 5):
        ids.append(f"{SESSION}__turn_{turn}")
        docs.append(f"doc {turn}")
        metas.append({"session_id": SESSION, "turn_number": turn})
        embs.append([float(turn)] * 8)
    ids.append(f"{SESSION}__turn_3_c1")
    docs.append("doc 3 chunk")
    metas.append({"session_id": SESSION, "turn_number": 3, "chunk": "1/2"})
    embs.append([3.5] * 8)
    collection.add(ids=ids, documents=docs, metadatas=metas, embeddings=embs)

    result = sm.delete_turn(SESSION, 2)

    assert result["status"] == "success"
    stored = collection.get(
        where={"session_id": SESSION}, include=["metadatas", "embeddings"]
    )
    by_id = dict(zip(stored["ids"], stored["embeddings"]))
    assert sorted(by_id) == [
        f"{SESSION}__turn_1",
        f"{SESSION}__turn_2",
        f"{SESSION}__turn_2_c1",
        f"{SESSION}__turn_3",
    ]
    # Embeddings preserved: new turn 2 carries old turn 3's vector.
    assert list(by_id[f"{SESSION}__turn_2"]) == [3.0] * 8
    assert list(by_id[f"{SESSION}__turn_2_c1"]) == [3.5] * 8
    turns = sorted(m["turn_number"] for m in stored["metadatas"])
    assert turns == [1, 2, 2, 3]


@pytest.mark.parametrize(
    ("chunk_id", "new_turn", "expected"),
    [
        ("s__turn_11_c2", 10, "s__turn_10_c2"),
        ("s__turn_1", 0, "s__turn_0"),
        ("s__turn_3", 2, "s__turn_2"),
        ("sin-marca", 2, "sin-marca"),
        ("s__turn_", 2, "s__turn_"),
    ],
)
def test_shift_turn_chunk_id(chunk_id: str, new_turn: int, expected: str) -> None:
    """Only the digit run after ``__turn_`` is rewritten."""
    assert shift_turn_chunk_id(chunk_id, new_turn) == expected


@pytest.mark.parametrize(
    ("chunk_id", "expected"),
    [
        ("s__turn_11_c2", 11),
        ("s__turn_3", 3),
        ("sin-marca", None),
        ("s__turn_", None),
    ],
)
def test_turn_from_chunk_id(chunk_id: str, expected) -> None:
    """The embedded turn is parsed without matching ``__turn_1`` in 11."""
    assert turn_from_chunk_id(chunk_id) == expected


class _FailingAddCollection:
    """Delegates to a real collection but every add fails."""

    def __init__(self, inner) -> None:
        self._inner = inner

    def get(self, **kwargs):
        return self._inner.get(**kwargs)

    def delete(self, **kwargs):
        return self._inner.delete(**kwargs)

    def add(self, **kwargs):
        raise RuntimeError("chroma caído")


def test_chroma_failure_reports_warning(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Chroma move failure still deletes in SQLite but warns in data."""
    sm, db_path, collection = env
    _seed_turns(sm, 3)
    collection.add(
        ids=[f"{SESSION}__turn_{t}" for t in (1, 2, 3)],
        documents=["d1", "d2", "d3"],
        metadatas=[{"session_id": SESSION, "turn_number": t} for t in (1, 2, 3)],
        embeddings=[[float(t)] * 8 for t in (1, 2, 3)],
    )
    monkeypatch.setattr(
        vector_db_module,
        "get_vector_db",
        lambda: _FakeVectorDB(_FailingAddCollection(collection)),
    )

    result = sm.delete_turn(SESSION, 2)

    assert result["status"] == "success"
    assert "chroma_warning" in result["data"]
    assert _turns(db_path) == [1, 2]
