"""Seed and update the internal ``help`` collection and the bundled agents.

The documentation is shipped already vectorized in ``backend/agent/seeds/help.json``
(one document per section, with its embedding), so loading it needs no API key
and no embedding call. It runs from ``synapseForge init`` / ``update`` and at
backend startup. A seed version tracks updates; only the shipped document IDs
are upserted, so other documents in the collection are preserved.

Bundled agents ship as plain ``.md`` files in ``backend/agent/seeds/agents/``
and are copied into the agents config directory when missing (never
overwritten), so a fresh install gets them without manual steps.

Bundled skills ship as folders with ``SKILL.md`` in ``backend/agent/seeds/skills/``
and are copied into the skills config directory when missing (never
overwritten), so the skill loader discovers them without manual steps.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import chromadb

from backend.agent.utils.config_dir import get_agents_dir, get_knowledge_dir, get_skills_dir
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.rag_helpers import HELP_COLLECTION
from backend.agent.utils.vector_db import (
    GeminiEmbeddingFunction,
    _DEFAULT_MODEL,
    assign_global_reference_ids,
)

logger = logging.getLogger(__name__)

_HELP_SEED = Path(__file__).resolve().parents[1] / "seeds" / "help.json"
_AGENTS_SEED_DIR = Path(__file__).resolve().parents[1] / "seeds" / "agents"
_SKILLS_SEED_DIR = Path(__file__).resolve().parents[1] / "seeds" / "skills"


def seed_help_collection() -> int:
    """Create or update the ``help`` collection from the shipped seed.

    Mirrors ``VectorDB.get_or_create_collection`` (same metadata and
    embedding function class); the placeholder key is never used because the
    vectors are precomputed. A matching seed version avoids repeated writes.

    Returns:
        Number of seeded documents added or updated (0 when the seed is already
        current, missing, or incompatible). Never raises.
    """
    try:
        if not _HELP_SEED.is_file():
            logger.warning("No se encontró el seed de help: %s", _HELP_SEED)
            return 0
        seed = json.loads(_HELP_SEED.read_text(encoding="utf-8"))

        knowledge_dir = get_knowledge_dir()
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(knowledge_dir))
        collection = client.get_or_create_collection(
            name=HELP_COLLECTION,
            embedding_function=GeminiEmbeddingFunction(api_key="seed-precomputed"),
            metadata={"embedding_model": _DEFAULT_MODEL, "hnsw:space": "cosine"},
        )
        if seed.get("embedding_model") != _DEFAULT_MODEL:
            logger.warning(
                "El seed de help usa '%s' y el RAG usa '%s': no se carga.",
                seed.get("embedding_model"), _DEFAULT_MODEL,
            )
            return 0
        seed_version = seed.get("seed_version")
        if not isinstance(seed_version, int) or seed_version < 1:
            logger.warning("El seed de help no tiene una versión válida.")
            return 0
        if not seed.get("ids") or len(seed["ids"]) != len(seed.get("metadatas", [])):
            logger.warning("El seed de help no contiene documentos y metadatos compatibles.")
            return 0
        if collection.count() > 0:
            existing = collection.get(ids=[seed["ids"][0]], include=["metadatas"])
            existing_metadatas = existing.get("metadatas") or []
            first_metadata = existing_metadatas[0] if existing_metadatas else None
            if (
                isinstance(first_metadata, dict)
                and first_metadata.get("seed_version") == seed_version
            ):
                return 0
        metadatas = assign_global_reference_ids(
            HELP_COLLECTION, list(seed["ids"]), list(seed["metadatas"])
        )
        collection.upsert(
            ids=seed["ids"],
            documents=seed["documents"],
            metadatas=metadatas,
            embeddings=seed["embeddings"],
        )
        logger.info(
            "Colección '%s' sincronizada desde el seed versión %d: %d secciones.",
            HELP_COLLECTION,
            seed_version,
            len(seed["ids"]),
        )
        return len(seed["ids"])
    except Exception as exc:
        log_error(str(exc), source="seed_collections.py:seed_help_collection")
        logger.warning("No se pudo cargar el seed de help: %s", exc)
        return 0


def seed_agents() -> int:
    """Copy bundled agents into the agents config directory when missing.

    Bundled agents ship in ``backend/agent/seeds/agents/`` as plain ``.md``
    files. Each one is copied to the agents config directory only if no file
    with that name exists there, so user-created or user-modified agents are
    never overwritten. Runs from ``synapseForge init`` / ``update`` and at
    backend startup, so fresh installs and existing ones both get new
    bundled agents automatically.

    Returns:
        Number of agents copied (0 when the seed dir is missing or every
        bundled agent is already present). Never raises.
    """
    try:
        if not _AGENTS_SEED_DIR.is_dir():
            logger.warning("No se encontró el seed de agentes: %s", _AGENTS_SEED_DIR)
            return 0
        agents_dir = get_agents_dir()
        agents_dir.mkdir(parents=True, exist_ok=True)
        copied = 0
        for seed_file in sorted(_AGENTS_SEED_DIR.glob("*.md")):
            dest = agents_dir / seed_file.name
            if dest.exists():
                continue
            shutil.copyfile(seed_file, dest)
            copied += 1
            logger.info("Agente bundled sembrado: %s", dest)
        return copied
    except Exception as exc:
        log_error(str(exc), source="seed_collections.py:seed_agents")
        logger.warning("No se pudieron sembrar los agentes bundled: %s", exc)
        return 0


def seed_skills() -> int:
    """Copy bundled skills into the skills config directory when missing.

    Bundled skills ship in ``backend/agent/seeds/skills/`` as folders with a
    ``SKILL.md``. Each folder is copied to the skills config directory only
    if no folder with that name exists there, so user-created or
    user-modified skills are never overwritten. Runs at backend startup,
    so fresh installs and existing ones both get new bundled skills
    automatically and the skill loader discovers them with no gateway.

    Returns:
        Number of skills copied (0 when the seed dir is missing or every
        bundled skill is already present). Never raises.
    """
    try:
        if not _SKILLS_SEED_DIR.is_dir():
            logger.warning("No se encontró el seed de skills: %s", _SKILLS_SEED_DIR)
            return 0
        skills_dir = get_skills_dir()
        skills_dir.mkdir(parents=True, exist_ok=True)
        copied = 0
        for seed_folder in sorted(_SKILLS_SEED_DIR.iterdir()):
            if not seed_folder.is_dir() or not (seed_folder / "SKILL.md").is_file():
                continue
            dest = skills_dir / seed_folder.name
            if dest.exists():
                continue
            shutil.copytree(seed_folder, dest)
            copied += 1
            logger.info("Skill bundled sembrada: %s", dest)
        return copied
    except Exception as exc:
        log_error(str(exc), source="seed_collections.py:seed_skills")
        logger.warning("No se pudieron sembrar las skills bundled: %s", exc)
        return 0
