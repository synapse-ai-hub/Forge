"""RAG citation sources transport helpers (SPEC-3).

The ``rag`` tool already returns ``data.sources`` (``{id, url, filename,
chunk_number, source_number, excerpt}``) in its contract. This module is the single place
that extracts, normalizes and accumulates those sources so the agent loop
can emit them to the frontend next to the assistant message that cites
them, and so the history endpoint can rebuild them without a DB migration.
"""

from __future__ import annotations

from typing import Any

from backend.agent.utils.rag_rerank import _safe_url


def normalize_rag_source(raw: Any) -> dict[str, Any] | None:
    """Normalize one raw source dict to the SPEC-3 contract.

    Args:
        raw: Raw source entry (expected ``dict`` with ``id, url,
            filename, chunk_number, source_number, excerpt`` keys).

    Returns:
        A ``{id, url, filename, chunk_number, source_number,
        excerpt}`` dict, or ``None`` when ``raw`` is not a usable
        source entry. ``source_number`` is the citable global
        number (validated int >= 1, else None).
    """
    try:
        if not isinstance(raw, dict):
            return None
        source_id = raw.get("id")
        if source_id is None or source_id == "":
            return None
        url = raw.get("url")
        excerpt = raw.get("excerpt")
        if not isinstance(excerpt, str):
            excerpt = ""
        number = raw.get("source_number")
        if isinstance(number, bool):
            number = None
        elif isinstance(number, float):
            number = int(number) if number.is_integer() and int(number) >= 1 else None
        elif isinstance(number, int):
            number = number if number >= 1 else None
        elif isinstance(number, str):
            try:
                parsed = int(number.strip())
                number = parsed if parsed >= 1 else None
            except (TypeError, ValueError):
                number = None
        else:
            number = None
        return {
            "id": source_id,
            "collection": raw.get("collection"),
            "url": _safe_url(url),
            "filename": raw.get("filename"),
            "chunk_number": raw.get("chunk_number"),
            "source_number": number,
            "excerpt": excerpt,
        }
    except Exception:
        return None


def extract_rag_sources(result: Any) -> list[dict[str, Any]]:
    """Extract normalized RAG sources from a ``rag`` tool contract result.

    Args:
        result: Full tool contract ``{status, message, data, usage}``
            where ``data`` may hold a ``sources`` list.

    Returns:
        List of normalized ``{id, url, filename, chunk_number,
        source_number, excerpt}`` dicts, preserving tool order. Empty when the
        result holds no usable sources.
    """

    sources: list[dict[str, Any]] = []
    try:
        if not isinstance(result, dict):
            return []
        data = result.get("data")
        if not isinstance(data, dict):
            return []
        raw_sources = data.get("sources")
        if not isinstance(raw_sources, list):
            return []
        for raw in raw_sources:
            try:
                normalized = normalize_rag_source(raw)
                if normalized is not None:
                    sources.append(normalized)
            except Exception:
                continue
    except Exception:
        pass
    return sources


def accumulate_rag_sources(
    accumulated: list[dict[str, Any]],
    new_sources: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Append new RAG sources to the turn accumulator, deduplicated by id.

    Accumulation rule (SPEC-3): an agent may call ``rag`` several times
    in one turn. Sources from every successful ``rag`` call are
    concatenated in commit order (the order the loop commits tool
    results), keeping the first occurrence of each ``id`` and dropping
    later duplicates. Calls are therefore never mixed: position ``i``
    in the final list always comes from the earliest call that returned
    that ``id``. Sources produced inside a delegated sub-agent (``task``)
    are NOT merged here; they belong to the child session turn.

    Args:
        accumulated: Sources collected so far in this turn (mutated
            in place and also returned).
        new_sources: Sources from the latest ``rag`` call (may be
            ``None`` or empty).

    Returns:
        The updated ``accumulated`` list.
    """
    try:
        if not new_sources:
            return accumulated
        try:
            seen = {str(item.get("id")) for item in accumulated if isinstance(item, dict)}
        except Exception:
            seen = set()
        for source in new_sources:
            try:
                if not isinstance(source, dict):
                    continue
                key = str(source.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                accumulated.append(source)
            except Exception:
                continue
    except Exception:
        pass
    return accumulated


def format_mandatory_references(sources: list[dict[str, Any]]) -> str:
    """Render every accumulated source as a mandatory-citation reference list.

    One line per source, in accumulation order: ``- [N] (collection)``
    plus the url or filename when present and the one-line excerpt. The
    agent loop injects this text into the system prompt (via the
    ``citas_obligatorias.jinja`` section) as soon as a turn holds cited
    sources, so reproducing the citations is a code-driven obligation,
    not a model decision.

    Args:
        sources: Normalized sources accumulated this turn (see
            :func:`normalize_rag_source`).

    Returns:
        The references block, or ``""`` when no source carries a number.
    """
    lines: list[str] = []
    try:
        for source in sources or []:
            try:
                if not isinstance(source, dict):
                    continue
                number = source.get("source_number")
                if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                    continue
                label = source.get("url") or source.get("filename") or ""
                collection = source.get("collection") or ""
                where = f" ({collection})" if collection else ""
                if label:
                    where += f" {label}"
                excerpt = " ".join(str(source.get("excerpt") or "").split())
                line = f"- [{number}]{where}"
                if excerpt:
                    line += f": {excerpt}"
                lines.append(line)
            except Exception:
                continue
    except Exception:
        pass
    return "\n".join(lines)


def collect_turn_rag_sources(tool_results: Any) -> list[dict[str, Any]]:
    """Collect turn-level RAG sources from persisted tool results.

    Used by the history endpoint: no schema migration is needed because
    sources are rebuilt from the already-persisted ``rag`` tool contracts
    (assistant message ``tool_results`` / ``tool`` rows).

    Args:
        tool_results: List of ``{tool_call_id, tool_name, result}``
            entries as stored on the assistant message.

    Returns:
        Accumulated sources in commit order, deduplicated by id
        (same rule as :func:`accumulate_rag_sources`). Empty when no
        successful ``rag``/``search_help``/``search_memory`` call is present.
    """
    collected: list[dict[str, Any]] = []
    try:
        if not isinstance(tool_results, list):
            return []
        for entry in tool_results:
            try:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("tool_name", entry.get("name", ""))
                if str(name) not in ("rag", "search_help", "search_memory"):
                    continue
                result = entry.get("result")
                if isinstance(result, dict) and result.get("status") == "error":
                    continue
                accumulate_rag_sources(collected, extract_rag_sources(result))
            except Exception:
                continue
    except Exception:
        pass
    return collected
