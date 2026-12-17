"""Singleton module that initializes and exports Agent and Tools instances.

Instances are created at module-import time (same pattern as ProspectingAgent),
so they are ready as soon as ``backend.instances`` is imported. The model is
resolved separately via the config endpoint (``/api/config/models``) at
application startup — never directly from a helper at import time.
"""

from __future__ import annotations

import logging
import os
import sys
import threading

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Ensure the project root is in sys.path so absolute imports (backend.*)
# resolve correctly regardless of how the file is invoked.
# instances.py is at backend/ -> need 2 dirname() calls to reach root.
# ---------------------------------------------------------------------------
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(_current_dir)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.session import SessionManager
from backend.agent.agent import Agent
from backend.agent.tools import Tools
from backend.agent.utils.environment_store import refresh_process_environment

__all__ = [
    "agent",
    "tools",
    "session_manager",
]

_logger = logging.getLogger(__name__)

load_dotenv()

# ---------------------------------------------------------------------------
# Module-level singletons (created on import — no global, no async init).
# ---------------------------------------------------------------------------
session_manager = SessionManager()
# Initialize the schema and apply DB-managed credentials before external
# tools are imported by Agent/Tools constructors.
session_manager.get_config("__environment_store_initialization__")
refresh_process_environment()

agent = Agent()

# Create the canonical Tools singleton and inject it into the agent so that
# both ``agent.tools`` and ``instances.tools`` reference the same object.
tools = Tools()

_logger.info("Agent and Tools initialized successfully")


def _preload_context7() -> None:
    """Warm the internal context7 schema cache (dev only, once at startup).

    Only the tool creator uses context7, and its schemas must not enter
    the shared registry alongside the regular MCP tools. Preloading the
    cache here (one ``npx`` discovery per process) keeps the per-turn
    ``ensure_context7_in_registry`` a cache hit instead of spawning the
    server on the first tool-creator turn.

    Returns:
        None. Failures are logged and never propagate to the caller.
    """
    try:
        from backend.agent.utils.mcp_helper import get_context7_tools

        get_context7_tools()
    except Exception:
        _logger.warning("No se pudo precargar context7 al iniciar.", exc_info=True)


if os.getenv("MODE", os.getenv("VITE_MODE", "dev")).strip().lower() == "dev":
    threading.Thread(target=_preload_context7, daemon=True, name="context7-preload").start()

