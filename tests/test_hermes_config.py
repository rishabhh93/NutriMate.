"""The Hermes config shipped to the VPS: main model plus a rate-limit fallback on the same free key."""
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
CFG = yaml.safe_load((Path(__file__).parent.parent / "deploy/hermes/config.yaml").read_text())


def test_fallback_is_flash_lite_on_the_same_endpoint_and_key():
    main = CFG["model"]
    chain = CFG["fallback_providers"]
    assert len(chain) == 1
    fb = chain[0]
    assert fb["model"] == "gemini-2.5-flash-lite" != main["default"]
    assert fb["provider"] == "custom" and fb["base_url"] == main["base_url"]
    assert fb["key_env"] == "GEMINI_API_KEY"  # no new secret; never an inline key
    assert "api_key" not in fb


def test_only_our_tools_still():
    assert CFG["platform_toolsets"] == {"telegram": [], "cli": []}
    assert list(CFG["mcp_servers"]) == ["nutrimate"]
