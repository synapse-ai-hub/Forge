from __future__ import annotations

from pathlib import Path

from backend.agent.session import SessionManager


def test_clear_provider_models_hides_provider_and_preserves_references(tmp_path: Path) -> None:
    manager = SessionManager(str(tmp_path / "agent.db"))
    assert manager.save_providers([
        {"provider": "xiaomi", "label": "Xiaomi MiMo", "models": ["mimo-v2.6-flash"]},
        {"provider": "google", "label": "Google Gemini", "models": ["gemini-test"]},
    ])["status"] == "success"

    conn = manager._get_connection()
    try:
        conn.execute(
            "CREATE TABLE provider_references (provider TEXT REFERENCES providers(provider))"
        )
        conn.execute("INSERT INTO provider_references (provider) VALUES (?)", ("xiaomi",))
        conn.commit()
    finally:
        conn.close()

    assert manager.clear_provider_models("xiaomi")["status"] == "success"

    providers = manager.get_providers()
    assert [provider["provider"] for provider in providers] == ["google"]

    conn = manager._get_connection()
    try:
        cached_models = conn.execute(
            "SELECT models FROM providers WHERE provider = ?", ("xiaomi",)
        ).fetchone()
        reference = conn.execute(
            "SELECT provider FROM provider_references WHERE provider = ?", ("xiaomi",)
        ).fetchone()
        assert cached_models["models"] == "[]"
        assert reference["provider"] == "xiaomi"
    finally:
        conn.close()
