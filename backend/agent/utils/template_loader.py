"""Load document templates from an external ``templates/`` folder.

Templates are Jinja files (``<name>.jinja``) stored in
``~/.config/synapseForge/templates/``. Each template may have a first-line
comment with ``description:`` used for listings.
"""

from __future__ import annotations

import logging
import os
import sys

_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(os.path.dirname(_current_dir)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.utils.config_dir import get_templates_dir
from backend.agent.utils.error_logger import log_error

logger = logging.getLogger(__name__)


def _parse_description(content: str) -> str:
    """Extract a short description from a template file.

    Looks for ``description:`` in the first 10 lines (Jinja comment or
    YAML-like header). Falls back to the first non-empty line.

    Args:
        content: Template file text.

    Returns:
        Description string (may be empty).
    """
    try:
        lines = content.splitlines()[:10]
        for line in lines:
            stripped = line.strip()
            if "description:" in stripped.lower():
                idx = stripped.lower().find("description:")
                return stripped[idx + len("description:"):].strip().strip("\"' ")[:200]
        for line in content.splitlines():
            s = line.strip()
            if s and not s.startswith("{#") and not s.startswith("#"):
                return s[:200]
    except Exception:
        pass
    return ""


def list_templates() -> list[dict[str, str]]:
    """List available templates (name + description).

    Returns:
        List of ``{"name", "description"}`` dicts.
    """
    templates_dir = get_templates_dir()
    if not templates_dir.is_dir():
        return []
    result: list[dict[str, str]] = []
    try:
        for entry in sorted(os.listdir(str(templates_dir))):
            if not entry.endswith(".jinja"):
                continue
            name = entry[:-6]
            if not name:
                continue
            path = templates_dir / entry
            try:
                with open(str(path), encoding="utf-8") as f:
                    content = f.read()
            except (OSError, UnicodeDecodeError) as e:
                logger.warning("Error leyendo %s: %s", path, e)
                continue
            result.append({"name": name, "description": _parse_description(content)})
    except OSError as e:
        log_error(str(e), source="template_loader.py:list_templates")
    return result


def find_template_folder(template_name: str) -> str | None:
    """Locate a template file by name.

    Args:
        template_name: Template name without extension.

    Returns:
        Full path to the ``.jinja`` file, or None.
    """
    if not template_name or not isinstance(template_name, str):
        return None
    if "/" in template_name or "\\" in template_name or ".." in template_name:
        return None
    templates_dir = get_templates_dir()
    candidate = templates_dir / f"{template_name}.jinja"
    if candidate.is_file():
        try:
            base_real = os.path.realpath(str(templates_dir))
            target_real = os.path.realpath(str(candidate))
            if target_real == base_real or target_real.startswith(base_real + os.sep):
                return str(candidate)
        except (OSError, ValueError):
            return None
    return None


def format_templates_section(
    templates_dir: str | None = None,
    template_permissions: dict | None = None,
) -> str:
    """Format templates for prompt injection, filtered by permissions.

    Args:
        templates_dir: Optional override path.
        template_permissions: Mapping ``{name: allow/deny}``. None means no filtering.

    Returns:
        Markdown section string.
    """
    from backend.agent.permissions import filter_templates

    base = templates_dir or str(get_templates_dir())
    if not base or not os.path.isdir(base):
        return ""
    entries: list[str] = []
    for item in sorted(os.listdir(base)):
        if not item.endswith(".jinja"):
            continue
        name = item[:-6]
        path = os.path.join(base, item)
        try:
            with open(path, encoding="utf-8") as f:
                content = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        desc = _parse_description(content)
        entries.append(f"### {name}\n- **Descripción**: {desc}")
    return filter_templates("\n\n".join(entries), template_permissions)
