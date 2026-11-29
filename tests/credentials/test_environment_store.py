import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from backend.agent.utils import environment_store, provider_keys


@pytest.fixture
def credential_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create an isolated credential database and redirect the store to it.

    Args:
        tmp_path: Pytest temporary directory.
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        Path to the temporary SQLite database.
    """
    database_path = tmp_path / "credentials.sqlite"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE environment_variables (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE secrets (
                name TEXT PRIMARY KEY,
                value_encrypted TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

    def get_test_connection() -> sqlite3.Connection:
        """Open a row-enabled connection to the temporary database.

        Returns:
            SQLite connection with named-column row access.
        """
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return connection

    monkeypatch.setattr(environment_store, "get_connection", get_test_connection)
    monkeypatch.setattr(environment_store, "refresh_process_environment", lambda: None)
    return database_path


def test_environment_variables_are_visible_and_can_be_renamed(
    credential_database: Path,
) -> None:
    """Store visible environment values and allow their names to change.

    Args:
        credential_database: Isolated credential database fixture.
    """
    environment_store.save_environment_variable(
        "SERVICE_ENDPOINT", "SERVICE_ENDPOINT", "https://first.example"
    )
    before_save = datetime.now()
    environment_store.save_environment_variable(
        "SERVICE_ENDPOINT", "RENAMED_ENDPOINT", "https://second.example"
    )
    after_save = datetime.now()

    credentials = environment_store.list_credentials()
    assert credentials["environment_variables"][0]["name"] == "RENAMED_ENDPOINT"
    assert credentials["environment_variables"][0]["value"] == "https://second.example"
    updated_at = datetime.fromisoformat(credentials["environment_variables"][0]["updated_at"])
    assert updated_at.tzinfo is None
    assert before_save <= updated_at <= after_save
    assert credentials["secrets"] == []


def test_secret_is_encrypted_and_never_returned_by_listing(
    credential_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Encrypt secret values and omit them from credential listings.

    Args:
        credential_database: Isolated credential database fixture.
        monkeypatch: Pytest monkeypatch fixture.
    """
    fernet = Fernet(Fernet.generate_key())
    monkeypatch.setattr(provider_keys, "_load_fernet", lambda: fernet)
    secret_value = "sensitive-test-value"

    before_save = datetime.now()
    environment_store.save_secret("SERVICE_TOKEN", "SERVICE_TOKEN", secret_value)
    after_save = datetime.now()

    credentials = environment_store.list_credentials()
    assert credentials["secrets"][0]["name"] == "SERVICE_TOKEN"
    assert "value" not in credentials["secrets"][0]
    updated_at = datetime.fromisoformat(credentials["secrets"][0]["updated_at"])
    assert updated_at.tzinfo is None
    assert before_save <= updated_at <= after_save

    with sqlite3.connect(credential_database) as connection:
        stored_value = connection.execute(
            "SELECT value_encrypted FROM secrets WHERE name = ?",
            ("SERVICE_TOKEN",),
        ).fetchone()[0]
    assert stored_value != secret_value
    assert fernet.decrypt(stored_value.encode("ascii")).decode("utf-8") == secret_value
    assert environment_store.get_runtime_environment()["SERVICE_TOKEN"] == secret_value


def test_environment_variable_and_secret_cannot_share_a_name(
    credential_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject duplicate names across environment variables and secrets.

    Args:
        credential_database: Isolated credential database fixture.
        monkeypatch: Pytest monkeypatch fixture.
    """
    fernet = Fernet(Fernet.generate_key())
    monkeypatch.setattr(provider_keys, "_load_fernet", lambda: fernet)
    environment_store.save_environment_variable("SHARED_NAME", "SHARED_NAME", "visible")

    with pytest.raises(ValueError, match="Ya existe"):
        environment_store.save_secret("SHARED_NAME", "SHARED_NAME", "secret")


def test_refresh_process_environment_applies_and_removes_managed_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Apply database-managed values and remove deleted environment values.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    name = "SYNAPSEFORGE_TEST_MANAGED_ENV"
    monkeypatch.setattr(environment_store, "_managed_environment_names", set())
    monkeypatch.setattr(
        environment_store,
        "_read_runtime_environment",
        lambda: ({name: "database-value"}, {name}),
    )
    monkeypatch.setenv(name, "inherited-value")

    environment_store.refresh_process_environment()
    assert os.environ[name] == "database-value"

    monkeypatch.setattr(environment_store, "_read_runtime_environment", lambda: ({}, set()))
    environment_store.refresh_process_environment()
    assert name not in os.environ
