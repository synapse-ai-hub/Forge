"""Tests for the ``script`` native tool.

Covers the fail-closed permission gate (including snapshot precedence
over the shared attribute), ``scripts/`` containment, interpreter
selection by extension, exit-code contract, argument handling and
timeout clamping.
"""

from __future__ import annotations

import asyncio
import time

import pytest

import backend.agent.tools.script as script_module
from backend.agent.tools.script import ScriptMixin
from backend.agent.utils.loop_helpers import _tool_call_ctx


@pytest.fixture()
def skill_folder(tmp_path, monkeypatch):
    """Create a fake skill with scripts and point find_skill_folder at it."""
    folder = tmp_path / "demo"
    scripts = folder / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "add.py").write_text(
        "import sys\nprint(int(sys.argv[1]) + int(sys.argv[2]))\n",
        encoding="utf-8",
    )
    (scripts / "echo.py").write_text(
        "import sys\nprint(sys.argv[1] if len(sys.argv) > 1 else '')\n",
        encoding="utf-8",
    )
    (scripts / "boom.py").write_text(
        "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n",
        encoding="utf-8",
    )
    (scripts / "sleep.py").write_text(
        "import time\ntime.sleep(5)\nprint('done')\n",
        encoding="utf-8",
    )
    (scripts / "noisy.py").write_text(
        "import sys\nsys.stderr.write('x' * 3000)\n",
        encoding="utf-8",
    )
    (scripts / "nota.txt").write_text("hola\n", encoding="utf-8")
    monkeypatch.setattr(
        script_module, "find_skill_folder", lambda name: str(folder) if name == "demo" else None
    )
    return folder


def _run(coro):
    return asyncio.run(coro)


def _with_snapshot(snapshot, coro):
    token = _tool_call_ctx.set(snapshot)
    try:
        return _run(coro)
    finally:
        _tool_call_ctx.reset(token)


def test_deny_without_context(skill_folder):
    """No snapshot and no attribute: fail-closed deny, nothing runs."""
    result = _run(ScriptMixin().script("demo", "add.py", ["2", "3"]))
    assert result["status"] == "error"
    assert "Permiso denegado" in result["message"]


def test_snapshot_without_skill_permissions_denies_despite_attribute(skill_folder):
    """A snapshot lacking skill_permissions is authoritative: the stale
    shared attribute must not grant the run (workflow tool-node case)."""
    mixin = ScriptMixin()
    mixin._current_skill_permissions = {"demo": "allow"}
    result = _with_snapshot(
        {"tool_permissions": {"script": "allow"}},
        mixin.script("demo", "add.py", ["2", "3"]),
    )
    assert result["status"] == "error"
    assert "Permiso denegado" in result["message"]


def test_deny_when_skill_not_allowed(skill_folder):
    mixin = ScriptMixin()
    mixin._current_skill_permissions = {"otra": "allow"}
    result = _run(mixin.script("demo", "add.py", ["2", "3"]))
    assert result["status"] == "error"
    assert "Permiso denegado" in result["message"]


def test_allow_via_snapshot_runs_and_returns_output(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "add.py", ["2", "3"]),
    )
    assert result["status"] == "success"
    assert result["data"]["exit_code"] == 0
    assert result["data"]["stdout"] == "5\n"
    assert result["data"]["truncated"] is False
    assert result["usage"]["total_tokens"] == 0


def test_traversal_outside_scripts_rejected(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "../fuera.py", []),
    )
    assert result["status"] == "error"
    assert "fuera de scripts/" in result["message"]


def test_missing_script(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "nope.py", []),
    )
    assert result["status"] == "error"
    assert "no existe" in result["message"]


def test_unsupported_extension(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "nota.txt", []),
    )
    assert result["status"] == "error"
    assert "Extensión no soportada" in result["message"]


def test_nonzero_exit_is_error_with_output(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "boom.py", []),
    )
    assert result["status"] == "error"
    assert "exit 3" in result["message"]
    assert "boom" in result["message"]
    assert result.get("data") is None


def test_args_string_is_single_argv(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "echo.py", "a b"),
    )
    assert result["status"] == "success"
    assert result["data"]["stdout"] == "a b\n"


def test_invalid_timeout_type(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "add.py", ["1", "2"], timeout="abc"),
    )
    assert result["status"] == "error"
    assert "timeout" in result["message"]


def test_timeout_zero_clamps_to_one_second(skill_folder):
    started = time.monotonic()
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "sleep.py", [], timeout=0),
    )
    elapsed = time.monotonic() - started
    assert result["status"] == "error"
    assert "tiempo límite de 1s" in result["message"]
    assert elapsed < 4


def test_stderr_truncation_sets_flag(skill_folder):
    result = _with_snapshot(
        {"skill_permissions": {"demo": "allow"}},
        ScriptMixin().script("demo", "noisy.py", []),
    )
    assert result["status"] == "success"
    assert result["data"]["truncated"] is True
    assert len(result["data"]["stderr"]) == 2000
