"""RAG isolated answer: source numbers, answer JSON and cited filtering.

Covers ``_source_number`` (stored number vs positional fallback),
``_numbered_chunks`` (blocks labeled by source number),
``_parse_cited_numbers`` (order-preserving dedup),
``_parse_answer_json`` (respuesta/fuentes JSON),
``_filter_cited`` (fuentes allowlist),
``_select_cited_sources`` (cited filtering) and ``_answer_system``
(single instruction, rerank section switch, no superscript).
"""

from __future__ import annotations

from backend.agent.utils.rag_rerank import (
    _answer_system,
    _build_sources,
    _filter_cited,
    _numbered_chunks,
    _parse_answer_json,
    _parse_cited_numbers,
    _select_cited_sources,
    _source_number,
)


def test_source_number_prefers_stored() -> None:
    """A valid stored source_number wins over the positional fallback."""
    assert _source_number({"source_number": 45}, 1) == 45
    assert _source_number({"source_number": "45"}, 1) == 45
    assert _source_number({"source_number": 45.0}, 1) == 45


def test_source_number_falls_back_to_position() -> None:
    """Missing or invalid numbers fall back to the 1-based position."""
    assert _source_number({}, 3) == 3
    assert _source_number(None, 2) == 2
    assert _source_number({"source_number": 0}, 4) == 4
    assert _source_number({"source_number": "x"}, 5) == 5
    assert _source_number({"source_number": 3.5}, 6) == 6
    assert _source_number({"source_number": True}, 7) == 7
    assert _source_number({"source_number": -3}, 8) == 8


def test_numbered_chunks_labels_by_source_number() -> None:
    """Blocks are labeled FUENTE N with the stored number, not the position."""
    block = _numbered_chunks(
        ["texto uno", "texto dos"],
        [{"source_number": 45}, {}],
    )
    assert "FUENTE 45" in block
    assert "[45] ref:" in block
    assert "FUENTE 2" in block


def test_parse_cited_numbers_dedups_in_order() -> None:
    """Citations are extracted in order of first appearance, deduplicated."""
    assert _parse_cited_numbers("Esto [45] y aquello [7] y otra vez [45].") == [45, 7]
    assert _parse_cited_numbers("Sin citas.") == []
    assert _parse_cited_numbers("") == []
    assert _parse_cited_numbers("[0] [99999]") == [99999]


def test_parse_answer_json_valid() -> None:
    """Valid respuesta/fuentes JSON parses to text and map keys."""
    raw = '{"respuesta": "Esto [6] y aquello [44].", "fuentes": {"6": "a", "44": "b"}}'
    respuesta, keys = _parse_answer_json(raw)
    assert respuesta == "Esto [6] y aquello [44]."
    assert keys == [6, 44]


def test_parse_answer_json_key_forms() -> None:
    """Fuentes keys accept '[N]', 'N' and int forms, ignoring the rest."""
    raw = '{"respuesta": "x [6].", "fuentes": {"[6]": "a", "7": "b", "0": "c", "x": "d"}}'
    respuesta, keys = _parse_answer_json(raw)
    assert respuesta == "x [6]."
    assert keys == [6, 7]


def test_parse_answer_json_fenced() -> None:
    """Markdown fences around the JSON are tolerated."""
    raw = '```json\n{"respuesta": "x [6].", "fuentes": {"6": "a"}}\n```'
    respuesta, keys = _parse_answer_json(raw)
    assert respuesta == "x [6]."
    assert keys == [6]


def test_parse_answer_json_invalid() -> None:
    """Non-JSON, missing respuesta or non-dict fuentes are invalid."""
    assert _parse_answer_json("no es json [6]") == (None, [])
    assert _parse_answer_json("") == (None, [])
    assert _parse_answer_json('{"fuentes": {"6": "a"}}') == (None, [])
    assert _parse_answer_json('{"respuesta": "", "fuentes": {}}') == (None, [])
    assert _parse_answer_json('{"respuesta": "x.", "fuentes": [6]}') == (None, [])


def test_filter_cited_allowlist() -> None:
    """A declared fuentes map filters; an empty map lets text rule."""
    assert _filter_cited([6, 44, 7], [6, 7]) == [6, 7]
    assert _filter_cited([6, 44], []) == [6, 44]
    assert _filter_cited([], [6]) == []


def test_select_cited_sources_filters_in_order() -> None:
    """Only cited numbers are kept, in citation order."""
    all_sources = [
        {"id": "a", "source_number": 45},
        {"id": "b", "source_number": 7},
    ]
    assert [s["id"] for s in _select_cited_sources(all_sources, [7, 45])] == ["b", "a"]
    assert _select_cited_sources(all_sources, [99999]) == []
    assert _select_cited_sources(all_sources, []) == []


def test_select_cited_sources_rejects_invalid_numbers() -> None:
    """Bool, non-integral and < 1 numbers never match a citation."""
    all_sources = [
        {"id": "t", "source_number": True},
        {"id": "f", "source_number": 3.5},
        {"id": "z", "source_number": 0},
        {"id": "n", "source_number": -3},
        {"id": "s", "source_number": "x"},
        {"id": "ok", "source_number": 45},
    ]
    assert [s["id"] for s in _select_cited_sources(all_sources, [1, 3, 0, 45])] == ["ok"]


def test_build_sources_carries_source_number() -> None:
    """_build_sources exposes the citable number per chunk."""
    results = {
        "ids": [["a", "b"]],
        "documents": [["uno", "dos"]],
        "metadatas": [[{"source_number": 45}, {}]],
    }
    sources = _build_sources(results)
    assert [s["source_number"] for s in sources] == [45, 2]


def test_answer_system_single_instruction() -> None:
    """One instruction for both paths; only the selection section changes."""
    direct = _answer_system(False)
    reranked = _answer_system(True)
    assert '"respuesta"' in direct and '"fuentes"' in reranked
    assert "[3]" in direct
    assert direct != reranked
    assert "candidatas" in reranked
    assert "directo" in direct
    for text in (direct, reranked):
        assert not any(c in text for c in "⁰¹²³⁴⁵⁶⁷⁸⁹")
