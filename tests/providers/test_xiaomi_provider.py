"""Tests for the Xiaomi MiMo provider registration."""

from backend.agent.llm.api_type import _LEGACY_API_TYPES
from backend.agent.utils.provider_keys import PROVIDER_REGISTRY, list_supported


def test_xiaomi_is_registered_as_openai_compatible() -> None:
    """Expose Xiaomi MiMo in the curated registry and API-type fallback."""
    provider = PROVIDER_REGISTRY["xiaomi"]

    assert provider["label"] == "Xiaomi MiMo"
    assert provider["api_type"] == "openai-compatible"
    assert provider["base_url"] == "https://api.xiaomimimo.com/v1"
    assert _LEGACY_API_TYPES["xiaomi"] == "openai-compatible"
    assert {
        entry["provider"]: entry["label"] for entry in list_supported()
    }["xiaomi"] == "Xiaomi MiMo"
