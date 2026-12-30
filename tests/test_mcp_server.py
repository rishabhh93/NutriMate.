"""The tools the model can call. A renamed tool or argument silently breaks the bot, so pin them."""
import asyncio
import json

import pytest

mcp_server = pytest.importorskip("nutrimate.mcp_server")

EXPECTED = {
    "search_foods": {"query"},
    "log_meal": {"items", "meal_word", "day"},
    "edit_meal_item": {"item_id", "quantity", "unit"},
    "delete_meal_item": {"item_id"},
    "delete_meal": {"meal_id"},
    "get_day_summary": {"day"},
    "pending_prompt": set(),
    "skip_meal": {"slot", "day"},
    "save_food": None,                      # many arguments; only the name is pinned
    "save_meal": {"name", "items", "aliases", "meal_id"},
    "list_saved_meals": set(),
    "log_saved_meal": {"name", "meal_word", "scale", "day"},
}


def test_every_tool_is_registered_with_its_arguments():
    tools = {t.name: t for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert set(tools) == set(EXPECTED)
    for name, args in EXPECTED.items():
        if args is not None:
            assert set(tools[name].inputSchema.get("properties", {})) == args, name


def test_a_tool_call_goes_through_mcp_to_the_database(tmp_path, monkeypatch):
    monkeypatch.setenv("NUTRIMATE_DB", str(tmp_path / "n.db"))
    monkeypatch.setattr(mcp_server, "_conn", None)
    from nutrimate import foods, meals
    foods.add_food(mcp_server.conn(), name="Egg, boiled", kcal_100g=155, protein_100g=12.6,
                   carb_100g=1.1, fat_100g=10.6, source="usda", units={"large": 50})

    def call(name, args):
        result = asyncio.run(mcp_server.mcp.call_tool(name, args))
        content = result[0] if isinstance(result, tuple) else result
        return json.loads(content[0].text)

    hit = call("search_foods", {"query": "eggs"})["results"][0]
    out = call("log_meal", {"items": [{"food_id": hit["id"], "quantity": 2, "unit": "large"}],
                            "meal_word": "dinner", "day": "yesterday"})
    assert out["totals"]["kcal"] == 155.0 and "Rishabh" in out["reply_text"]
    assert out["slot"] == "dinner" and out["local_date"] == meals.resolve_day("yesterday")[0]
    assert call("get_day_summary", {"day": "yesterday"})["totals"]["kcal"] == 155.0
    assert call("get_day_summary", {})["totals"]["kcal"] == 0
