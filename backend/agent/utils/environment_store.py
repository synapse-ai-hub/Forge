"""Persistent environment variables and encrypted runtime credentials."""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
from datetime import datetime

from backend.agent.utils.db import get_connection
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.queries import load_query

logger = logging.getLogger(__name__)

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_RESERVED_NAMES = {
    "APP_SECRET_KEY",
    "COMSPEC",
    "HOMEDRIVE",
    "HOMEPATH",
    "PATH",
    "PATHEXT",
    "PYTHONHOME",
    "PYTHONPATH",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "VIRTUAL_ENV",
    "WINDIR",
    "XDG_CONFIG_HOME",
}
_environment_lock = threading.RLock()
_managed_environment_names: set[str] = set()


def _validate_name(name: str) -> str:
    """Validate and normalize a managed environment variable name.

    Args:
        name: Name supplied by the user.

    Returns:
        The trimmed, validated name.

    Raises:
        ValueError: If the name is invalid or reserved by the operating system.
    """
    cleaned = (name or "").strip()
    if not _NAME_RE.fullmatch(cleaned):
        raise ValueError("El nombre debe ser una variable de entorno válida.")
    if cleaned.upper() in _RESERVED_NAMES:
        raise ValueError(f"'{cleaned}' está reservado por el sistema.")
    return cleaned


def _timestamp() -> str:
    """Return the current local time in ISO format.

    Returns:
        A naive ISO timestamp in the application's local-time convention.
    """
    return datetime.now().isoformat()


def _ensure_name_available(
    conn: sqlite3.Connection,
    name: str,
    current_table: str,
    current_name: str | None,
) -> None:
    """Ensure a name is unique across environment variables and secrets.

    Args:
        conn: Open database connection.
        name: Name to check.
        current_table: Table containing the credential being edited.
        current_name: Existing name being edited, or ``None`` for a new entry.

    Raises:
        ValueError: If another credential already uses the name.
        sqlite3.Error: If the name cannot be checked in the database.
    """
    for table in ("environment_variables", "secrets"):
        row = conn.execute(
            f"SELECT name FROM {table} WHERE name = ? COLLATE NOCASE LIMIT 1",
            (name,),
        ).fetchone()
        if row is None:
            continue
        is_current = (
            table == current_table
            and current_name is not None
            and str(row["name"]).casefold() == current_name.casefold()
        )
        if not is_current:
            raise ValueError("Ya existe una variable o credencial con ese nombre.")


def list_credentials() -> dict[str, list[dict[str, str]]]:
    """Return visible environment values and secret metadata.

    Secret values are never returned.

    Returns:
        Environment variables with their values and secrets with metadata only.

    Raises:
        sqlite3.Error: If credentials cannot be read from the database.
    """
    conn = get_connection()
    try:
        environment_variables = [
            dict(row)
            for row in conn.execute(load_query("environment_variables/list.sql"))
        ]
        secrets = [
            dict(row)
            for row in conn.execute(load_query("secrets/list.sql"))
        ]
        return {
            "environment_variables": environment_variables,
            "secrets": secrets,
        }
    finally:
        conn.close()


def save_environment_variable(
    original_name: str,
    name: str,
    value: str,
) -> None:
    """Create or edit a visible environment variable and apply it to this process.

    Args:
        original_name: Existing name, or the new name for a new variable.
        name: Name to store.
        value: Visible environment variable value.

    Raises:
        ValueError: If a name or value is invalid, or the requested entry is missing.
        sqlite3.Error: If the database operation fails.
    """
    old_name = _validate_name(original_name)
    new_name = _validate_name(name)
    if not isinstance(value, str) or not value:
        raise ValueError("El valor de la variable no puede estar vacío.")

    conn = get_connection()
    try:
        with conn:
            existing = conn.execute(
                "SELECT name FROM environment_variables WHERE name = ? COLLATE NOCASE",
                (old_name,),
            ).fetchone()
            if old_name != new_name and existing is None:
                raise ValueError("No se encontró la variable que se quiere editar.")
            _ensure_name_available(
                conn,
                new_name,
                "environment_variables",
                old_name if existing is not None else None,
            )
            if existing is not None and old_name != new_name:
                conn.execute(
                    load_query("environment_variables/delete.sql"),
                    (existing["name"],),
                )
            conn.execute(
                load_query("environment_variables/upsert.sql"),
                (new_name, value, _timestamp()),
            )
    finally:
        conn.close()
    refresh_process_environment()


def save_secret(original_name: str, name: str, value: str) -> None:
    """Create or replace an encrypted secret without returning its value.

    Args:
        original_name: Existing name, or the new name for a new secret.
        name: Name to store.
        value: Secret value to encrypt.

    Raises:
        ValueError: If a name or value is invalid, or the requested entry is missing.
        RuntimeError: If secret encryption is unavailable.
        sqlite3.Error: If the database operation fails.
    """
    old_name = _validate_name(original_name)
    new_name = _validate_name(name)
    if not isinstance(value, str) or not value:
        raise ValueError("El valor del secret no puede estar vacío.")

    from backend.agent.utils.provider_keys import _load_fernet

    fernet = _load_fernet()
    if fernet is None:
        raise RuntimeError("El cifrado no está disponible.")
    encrypted_value = fernet.encrypt(value.encode("utf-8")).decode("ascii")

    conn = get_connection()
    try:
        with conn:
            existing = conn.execute(
                "SELECT name FROM secrets WHERE name = ? COLLATE NOCASE",
                (old_name,),
            ).fetchone()
            if old_name != new_name and existing is None:
                raise ValueError("No se encontró el secret que se quiere editar.")
            _ensure_name_available(
                conn,
                new_name,
                "secrets",
                old_name if existing is not None else None,
            )
            if existing is not None and old_name != new_name:
                conn.execute(load_query("secrets/delete.sql"), (existing["name"],))
            conn.execute(
                load_query("secrets/upsert.sql"),
                (new_name, encrypted_value, _timestamp()),
            )
    finally:
        conn.close()
    refresh_process_environment()


def delete_credential(kind: str, name: str) -> None:
    """Delete a visible environment variable or an encrypted secret.

    Args:
        kind: ``"environment"`` or ``"secret"``.
        name: Credential name.

    Raises:
        ValueError: If the name or credential type is invalid.
        sqlite3.Error: If the database operation fails.
    """
    cleaned_name = _validate_name(name)
    queries = {
        "environment": "environment_variables/delete.sql",
        "secret": "secrets/delete.sql",
    }
    if kind not in queries:
        raise ValueError("Tipo de credencial inválido.")

    conn = get_connection()
    try:
        with conn:
            conn.execute(load_query(queries[kind]), (cleaned_name,))
    finally:
        conn.close()
    refresh_process_environment()


def _read_runtime_environment() -> tuple[dict[str, str], set[str]]:
    """Read managed values and names from the database.

    Returns:
        A pair containing runtime values and all managed names.

    Raises:
        sqlite3.Error: If managed values cannot be read from the database.
    """
    conn = get_connection()
    try:
        environment_rows = conn.execute(
            "SELECT name, value FROM environment_variables"
        ).fetchall()
        secret_rows = conn.execute(load_query("secrets/get_all_encrypted.sql")).fetchall()
    finally:
        conn.close()

    values = {str(row["name"]): str(row["value"]) for row in environment_rows}
    managed_names = set(values)
    if secret_rows:
        from backend.agent.utils.provider_keys import _load_fernet

        fernet = _load_fernet()
        for row in secret_rows:
            name = str(row["name"])
            managed_names.add(name)
            try:
                if fernet is None:
                    raise RuntimeError("El cifrado no está disponible.")
                values[name] = fernet.decrypt(
                    str(row["value_encrypted"]).encode("ascii")
                ).decode("utf-8")
            except Exception as exc:
                log_error(
                    str(exc),
                    source="environment_store.py:_read_runtime_environment",
                )
                logger.error("No se pudo descifrar un credential almacenado.")
    return values, managed_names


def get_runtime_environment() -> dict[str, str]:
    """Return database-managed values for child processes.

    Returns:
        Environment values for child processes such as stdio MCP servers.

    Raises:
        sqlite3.Error: If managed values cannot be read from the database.
    """
    values, _ = _read_runtime_environment()
    return values


def refresh_process_environment() -> None:
    """Apply database-managed values and remove deleted managed names.

    Raises:
        sqlite3.Error: If managed values cannot be read from the database.
    """
    global _managed_environment_names
    with _environment_lock:
        values, managed_names = _read_runtime_environment()
        for name in _managed_environment_names | managed_names:
            os.environ.pop(name, None)
        os.environ.update(values)
        _managed_environment_names = managed_names
