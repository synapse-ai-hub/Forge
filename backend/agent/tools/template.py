"""TemplateMixin — native tool template."""

import logging

from backend.agent.permissions import dict_to_ruleset, evaluate
from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.template_loader import find_template_folder

logger = logging.getLogger(__name__)


class TemplateMixin:
    """Native tool ``template``: load a document template by name from the templates directory."""

    async def template(self, name: str) -> dict:
        """Load a document template by name from the templates directory.

        Reads the ``<name>.jinja`` file and returns its full content
        formatted for injection into the agent's context.

        The requested name must be explicitly allowed in the calling
        agent's template permissions (same semantics as the catalog
        filter): without an explicit ``allow`` the call is denied,
        even when the ``template`` tool itself is enabled.

        Args:
            name: The template name (file stem under the templates/
                  folder, without the ``.jinja`` extension).

        Returns:
            dict with ``{status, message, data, usage}``.
            ``data`` contains the formatted template content (XML block).
        """
        try:
            # --- Explicit template permission check (deny by default) ---
            # A parallel-loop snapshot (ContextVar) takes precedence over
            # the shared Tools attribute. Lazy import: top-level would be
            # circular (loop_helpers -> instances -> agent -> tools).
            from backend.agent.utils.loop_helpers import _tool_call_ctx

            snapshot = _tool_call_ctx.get()
            if snapshot is not None and "template_permissions" in snapshot:
                template_perms = snapshot.get("template_permissions")
            else:
                template_perms = getattr(self, "_current_template_permissions", None)
            if template_perms is not None:
                ruleset = dict_to_ruleset(template_perms)
                if not ruleset or evaluate(name, "*", ruleset) != "allow":
                    logger.warning(
                        "Permission denied: template '%s' is not explicitly allowed.",
                        name,
                    )
                    return make_error_response(
                        message=f"Permiso denegado para el template '{name}'.",
                        usage=zero_usage(),
                    )

            # Locate the template file
            template_path = find_template_folder(name)
            if not template_path:
                return make_error_response(
                    message=f"Template '{name}' no encontrado.",
                    usage=zero_usage(),
                )

            try:
                with open(template_path, encoding="utf-8") as f:
                    content = f.read()
            except (OSError, UnicodeDecodeError) as e:
                logger.warning("Error leyendo template %s: %s", template_path, e)
                return make_error_response(
                    message=f"Error leyendo el template '{name}': {e}",
                    usage=zero_usage(),
                )

            output = (
                f"<template_content name=\"{name}\">\n"
                f"{content}\n"
                f"</template_content>"
            )

            return make_success_response(
                message=f"Template '{name}' cargado.",
                data=output,
                usage=zero_usage(),
            )
        except Exception as e:
            logger.exception("Error in template: %s", e)
            return make_error_response(
                message=f"Error loading template: {e}",
                usage=zero_usage(),
            )
