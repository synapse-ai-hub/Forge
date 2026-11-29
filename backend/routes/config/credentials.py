"""Manage user environment variables and encrypted runtime secrets."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.agent.utils import environment_store
from backend.agent.utils.error_logger import log_error

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/credentials")
async def list_credentials() -> JSONResponse:
    """List visible environment variables and secret metadata only.

    Returns:
        JSON response with environment values and secret metadata.
    """
    try:
        return JSONResponse(
            status_code=200,
            content={"status": "success", **environment_store.list_credentials()},
        )
    except Exception as exc:
        log_error(str(exc), source="routes/config/credentials.py:list_credentials")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "No se pudieron cargar las credenciales."},
        )


@router.put("/credentials/environment-variables/{name}")
async def save_environment_variable(name: str, data: dict[str, Any]) -> JSONResponse:
    """Create or edit a visible environment variable.

    Args:
        name: Existing variable name, or the new name for a new variable.
        data: Request body containing the target name and visible value.

    Returns:
        JSON response describing the save result.
    """
    try:
        target_name = data.get("name", name)
        value = data.get("value")
        if not isinstance(target_name, str) or not isinstance(value, str):
            raise ValueError("Nombre y valor son obligatorios.")
        environment_store.save_environment_variable(name, target_name, value)
        return JSONResponse(
            status_code=200,
            content={"status": "success", "name": target_name},
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "message": str(exc)})
    except Exception as exc:
        log_error(str(exc), source="routes/config/credentials.py:save_environment_variable")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "No se pudo guardar la variable."},
        )


@router.delete("/credentials/environment-variables/{name}")
async def delete_environment_variable(name: str) -> JSONResponse:
    """Delete an environment variable and remove it from the running process.

    Args:
        name: Name of the variable to delete.

    Returns:
        JSON response describing the delete result.
    """
    try:
        environment_store.delete_credential("environment", name)
        return JSONResponse(status_code=200, content={"status": "success"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "message": str(exc)})
    except Exception as exc:
        log_error(str(exc), source="routes/config/credentials.py:delete_environment_variable")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "No se pudo eliminar la variable."},
        )


@router.put("/credentials/secrets/{name}")
async def save_secret(name: str, data: dict[str, Any]) -> JSONResponse:
    """Create or replace a secret without ever returning its value.

    Args:
        name: Existing secret name, or the new name for a new secret.
        data: Request body containing the target name and secret value.

    Returns:
        JSON response describing the save result without the secret value.
    """
    try:
        target_name = data.get("name", name)
        value = data.get("value")
        if not isinstance(target_name, str) or not isinstance(value, str):
            raise ValueError("Nombre y valor son obligatorios.")
        environment_store.save_secret(name, target_name, value)
        return JSONResponse(
            status_code=200,
            content={"status": "success", "name": target_name},
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "message": str(exc)})
    except Exception as exc:
        log_error(str(exc), source="routes/config/credentials.py:save_secret")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "No se pudo guardar el secret."},
        )


@router.delete("/credentials/secrets/{name}")
async def delete_secret(name: str) -> JSONResponse:
    """Delete a secret and remove it from the running process.

    Args:
        name: Name of the secret to delete.

    Returns:
        JSON response describing the delete result.
    """
    try:
        environment_store.delete_credential("secret", name)
        return JSONResponse(status_code=200, content={"status": "success"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "message": str(exc)})
    except Exception as exc:
        log_error(str(exc), source="routes/config/credentials.py:delete_secret")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "No se pudo eliminar el secret."},
        )
