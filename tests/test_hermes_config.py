"""The Hermes config shipped to the VPS (deploy/hermes/config.yaml)."""
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
CFG = yaml.safe_load((Path(__file__).parent.parent / "deploy/hermes/config.yaml").read_text())


def test_chat_resets_daily_at_day_start():
    # Hermes reads yaml["session_reset"] (top level) and silently ignores it when nested elsewhere.
    # Without it the Telegram chat grows forever and every model call re-sends all of it
    # (Dec 30: Gemini free tier, 250,000 input tokens/minute exceeded).
    assert CFG["session_reset"] == {"mode": "daily", "at_hour": 4}
    assert "session_reset" not in CFG["model"]


def test_only_our_tools():
    assert CFG["platform_toolsets"] == {"telegram": [], "cli": []}
    assert list(CFG["mcp_servers"]) == ["nutrimate"]
