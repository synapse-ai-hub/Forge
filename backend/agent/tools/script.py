"""ScriptMixin — native tool script."""

import asyncio
import logging
import os
import shutil
import subprocess
import sys

from backend.agent.permissions import dict_to_ruleset, evaluate
from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.packages import backend_python_env
from backend.agent.utils.skill_loader import find_skill_folder

logger = logging.getLogger(__name__)

_MAX_OUTPUT_CHARS = 8000
_MAX_STDERR_CHARS = 2000
_MAX_TIMEOUT_SECONDS = 600

_NODE_EXTENSIONS = (".js", ".cjs", ".mjs")


class ScriptMixin:
    """Native tool ``script``: run a script bundled in a skill."""

    async def script(
        self,
        skill: str,
        script: str,
        args: list[str] | None = None,
        timeout: int = 60,
    ) -> dict:
        """Run a script from a skill's ``scripts/`` folder in a terminal.

        Executes the script with the interpreter for its extension
        (Python from the instance venv for ``.py``, Node for
        ``.js``/``.cjs``/``.mjs``) and returns only its output — the
        script code itself never enters the context. Only files inside
        the skill's ``scripts/`` folder can run, and only when the skill
        is explicitly allowed in the calling agent's skill permissions
        (deny by default: without skill permissions in the call context
        the run is rejected).

        Args:
            skill: The skill folder name that owns the script.
            script: Script path relative to the skill's ``scripts/`` folder.
            args: Optional list of argument strings passed to the script.
            timeout: Maximum execution time in seconds.

        Returns:
            dict with ``{status, message, data, usage}``. On success
            ``data`` contains the script output (truncated) and its exit
            code. A non-zero exit code returns an error contract with
            the output tail in ``message``.
        """
        try:
            # --- Explicit skill permission check (deny by default) ---
            # Same semantics as the skill/reference tools, stricter:
            # this tool executes code, so a missing skill-permissions
            # context rejects the run instead of falling through. A
            # parallel-loop snapshot (ContextVar) takes precedence over
            # the shared Tools attribute. Lazy import: top-level would
            # be circular (loop_helpers -> instances -> agent -> tools).
            from backend.agent.utils.loop_helpers import _tool_call_ctx

            snapshot = _tool_call_ctx.get()
            if snapshot is not None:
                # The snapshot is authoritative when present: a context
                # without skill_permissions (e.g. a workflow tool node)
                # must NOT fall back to the shared attribute, which can
                # hold permissions of an unrelated earlier chat.
                skill_perms = snapshot.get("skill_permissions")
            else:
                skill_perms = getattr(self, "_current_skill_permissions", None)
            if skill_perms is None:
                logger.warning(
                    "Permission denied: no skill permissions in call context for skill '%s'.",
                    skill,
                )
                return make_error_response(
                    message=f"Permiso denegado para la skill '{skill}'.",
                    usage=zero_usage(),
                )
            ruleset = dict_to_ruleset(skill_perms)
            if not ruleset or evaluate(skill, "*", ruleset) != "allow":
                logger.warning(
                    "Permission denied: skill '%s' is not explicitly allowed.",
                    skill,
                )
                return make_error_response(
                    message=f"Permiso denegado para la skill '{skill}'.",
                    usage=zero_usage(),
                )

            skill_folder = find_skill_folder(skill)
            if not skill_folder:
                return make_error_response(
                    message=f"Skill '{skill}' no encontrada.",
                    usage=zero_usage(),
                )

            # Containment: the resolved path must stay inside the
            # skill's scripts/ folder. Absolute paths, parent
            # references or anything outside scripts/ are rejected.
            scripts_dir = os.path.join(skill_folder, "scripts")
            target = os.path.join(scripts_dir, script)
            try:
                base_real = os.path.realpath(scripts_dir)
                target_real = os.path.realpath(target)
                if target_real != base_real and not target_real.startswith(base_real + os.sep):
                    return make_error_response(
                        message=f"Script '{script}' fuera de scripts/ de la skill '{skill}'.",
                        usage=zero_usage(),
                    )
            except (OSError, ValueError):
                return make_error_response(
                    message=f"Script '{script}' inválido en skill '{skill}'.",
                    usage=zero_usage(),
                )

            if not os.path.isfile(target_real):
                return make_error_response(
                    message=f"Script '{script}' no existe en scripts/ de la skill '{skill}'.",
                    usage=zero_usage(),
                )

            # Interpreter by extension: the tool runs the script in a
            # terminal; the extension only picks the interpreter.
            ext = os.path.splitext(target_real)[1].lower()
            if ext == ".py":
                interpreter = sys.executable
            elif ext in _NODE_EXTENSIONS:
                interpreter = shutil.which("node")
                if not interpreter:
                    return make_error_response(
                        message=f"Node no está disponible para ejecutar '{script}'.",
                        usage=zero_usage(),
                    )
            else:
                return make_error_response(
                    message=(
                        f"Extensión no soportada para ejecutar: '{ext or script}'. "
                        "Usá scripts .py, .js, .cjs o .mjs."
                    ),
                    usage=zero_usage(),
                )

            if args is None:
                argv: list[str] = []
            elif isinstance(args, str):
                argv = [args]
            elif isinstance(args, (list, tuple)):
                argv = [str(a) for a in args]
            else:
                return make_error_response(
                    message="El argumento 'args' debe ser una lista de strings.",
                    usage=zero_usage(),
                )

            try:
                run_timeout = 60 if timeout is None else int(timeout)
            except (TypeError, ValueError):
                return make_error_response(
                    message="El argumento 'timeout' debe ser un entero de segundos.",
                    usage=zero_usage(),
                )
            run_timeout = max(1, min(run_timeout, _MAX_TIMEOUT_SECONDS))
            cmd = [interpreter, target_real] + argv

            # Run the blocking subprocess in a worker thread (same
            # pattern as the shell tool): asyncio subprocess transport
            # is unavailable on Windows SelectorEventLoop, and
            # subprocess.run enforces the timeout itself (kill + wait).
            def _run() -> subprocess.CompletedProcess:
                """Run the script in the worker thread.

                Returns:
                    The finished process.
                """
                return subprocess.run(
                    cmd,
                    shell=False,
                    cwd=base_real,
                    env=backend_python_env(),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=run_timeout,
                )

            if snapshot is not None:
                cancel_event = snapshot.get("stream_cancel_event")
            else:
                cancel_event = getattr(self, "_stream_cancel_event", None)

            run_task = asyncio.create_task(asyncio.to_thread(_run))
            cancel_task = (
                asyncio.create_task(cancel_event.wait())
                if cancel_event is not None
                else None
            )
            tasks = [run_task]
            if cancel_task is not None:
                tasks.append(cancel_task)
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if cancel_task is not None and cancel_task in done:
                for t in pending:
                    t.cancel()
                # The worker thread cannot be killed from here; it is
                # bounded by the subprocess timeout. Report cancellation.
                return make_error_response(
                    message=f"Script '{script}': ejecución cancelada por el usuario.",
                    usage=zero_usage(),
                )
            for t in pending:
                t.cancel()

            try:
                result = run_task.result()
            except subprocess.TimeoutExpired:
                return make_error_response(
                    message=(
                        f"Script '{script}' superó el tiempo límite de {run_timeout}s "
                        "y fue detenido. Si necesita más tiempo, reintentá con un timeout mayor."
                    ),
                    usage=zero_usage(),
                )

            stdout_text = result.stdout or ""
            stderr_text = result.stderr or ""
            truncated = len(stdout_text) > _MAX_OUTPUT_CHARS or len(stderr_text) > _MAX_STDERR_CHARS
            if len(stdout_text) > _MAX_OUTPUT_CHARS:
                stdout_text = stdout_text[:_MAX_OUTPUT_CHARS] + "\n...output truncated..."
            if len(stderr_text) > _MAX_STDERR_CHARS:
                stderr_text = stderr_text[-_MAX_STDERR_CHARS:]

            if result.returncode != 0:
                combined = (stdout_text + "\n" + stderr_text).strip() or "(sin salida)"
                return make_error_response(
                    message=(
                        f"Script '{script}' falló con exit {result.returncode}: "
                        f"{combined[-2000:]}"
                    ),
                    usage=zero_usage(),
                )

            return make_success_response(
                message=f"Script '{script}' ejecutado (exit {result.returncode}).",
                data={
                    "exit_code": result.returncode,
                    "stdout": stdout_text,
                    "stderr": stderr_text,
                    "truncated": truncated,
                },
                usage=zero_usage(),
            )
        except Exception as e:
            logger.exception("Error in script: %s", e)
            return make_error_response(
                message=f"Error running script: {e}",
                usage=zero_usage(),
            )
