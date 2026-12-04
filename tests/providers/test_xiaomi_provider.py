"""Tests for the Xiaomi MiMo provider registration.

Xiaomi offers four endpoints: the pay-as-you-go API and the three Token
Plan clusters (China, Singapore, Europe). The region cannot be derived
from the API key, so each endpoint is its own registry provider.
"""

from backend.agent.llm.api_type import _LEGACY_API_TYPES
from backend.agent.utils.model_catalog import _MODELS_DEV_SOURCE
from backend.agent.utils.provider_keys import PROVIDER_REGISTRY, list_supported

_XIAOMI_VARIANTS = {
    "xiaomi": ("Xiaomi MiMo", "https://api.xiaomimimo.com/v1"),
    "xiaomi-token-cn": (
        "Xiaomi MiMo Token Plan (China)",
        "https://token-plan-cn.xiaomimimo.com/v1",
    ),
    "xiaomi-token-sgp": (
        "Xiaomi MiMo Token Plan (Singapore)",
        "https://token-plan-sgp.xiaomimimo.com/v1",
    ),
    "xiaomi-token-ams": (
        "Xiaomi MiMo Token Plan (Europe)",
        "https://token-plan-ams.xiaomimimo.com/v1",
    ),
}


def test_xiaomi_variants_are_registered_as_openai_compatible() -> None:
    """Expose the four Xiaomi endpoints in the registry and API-type fallback."""
    for pid, (label, base_url) in _XIAOMI_VARIANTS.items():
        provider = PROVIDER_REGISTRY[pid]
        assert provider["label"] == label
        assert provider["api_type"] == "openai-compatible"
        assert provider["base_url"] == base_url
        assert _LEGACY_API_TYPES[pid] == "openai-compatible"


def test_xiaomi_variants_appear_in_list_supported() -> None:
    """The four Xiaomi endpoints show up in the UI provider list."""
    labels = {entry["provider"]: entry["label"] for entry in list_supported()}
    for pid, (label, _) in _XIAOMI_VARIANTS.items():
        assert labels[pid] == label


def test_token_plan_variants_sync_catalog_from_xiaomi() -> None:
    """Token Plan clusters re-key the models.dev ``xiaomi`` catalog rows."""
    for pid in ("xiaomi-token-cn", "xiaomi-token-sgp", "xiaomi-token-ams"):
        assert _MODELS_DEV_SOURCE[pid] == "xiaomi"
    # The pay-as-you-go provider uses its own models.dev entry directly.
    assert "xiaomi" not in _MODELS_DEV_SOURCE


def test_other_openai_compatible_providers_are_unchanged() -> None:
    """Existing OpenAI-compatible providers keep their original base URL."""
    assert PROVIDER_REGISTRY["groq"]["base_url"] == "https://api.groq.com/openai/v1"
    assert PROVIDER_REGISTRY["openai"]["base_url"] == "https://api.openai.com/v1"
    assert PROVIDER_REGISTRY["deepseek"]["base_url"] == "https://api.deepseek.com/v1"
