"""MCP (stdio) server exposing the NutriMate tools to an agent such as Hermes.

Run:  NUTRIMATE_DB=/path/to/nutrimate.db python -m nutrimate.mcp_server
Needs the `mcp` package (pip install mcp)..
"""
from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

from . import db, tools

mcp = FastMCP("nutrimate")
_conn = None


def conn():
    global _conn
    if _conn is None:
        _conn = db.connect(os.environ.get("NUTRIMATE_DB", "nutrimate.db"))
        db.migrate(_conn)
    return _conn


@mcp.tool()
def search_foods(query: str) -> dict:
    """Find foods by name (e.g. 'roti', 'egg'). Returns candidates with id, per-100g values and portion units. Choose an id from these; never invent one."""
    return tools.search_foods(conn(), query)


@mcp.tool()
def log_meal(items: list[dict], meal_word: str | None = None, day: str | None = None) -> dict:
    """Save a meal. items: [{"food_id": int, "quantity": number, "unit": "g" or a portion unit from search_foods}]. meal_word: ONLY the meal word the user literally typed ("breakfast", "lunch", "snack", "dinner", "nashta"...); otherwise leave it empty and the server picks the meal (a waiting reminder, else Rishabh's own reminder times). Never pass calories; they are computed here. day: the user's own words for the day ("yesterday", "kal", "2 days ago"), or empty for today; never compute a date."""
    return tools.log_meal(conn(), items, meal_word=meal_word, day=day)


@mcp.tool()
def edit_meal_item(item_id: int, quantity: float | None = None, unit: str | None = None) -> dict:
    """Change quantity/unit of one logged item (item_id from log_meal or get_day_summary's meals). For "3 roti not 2" set quantity=3. Result names the edited food."""
    return tools.edit_meal_item(conn(), item_id, quantity, unit)


@mcp.tool()
def delete_meal_item(item_id: int) -> dict:
    """Delete one logged item (item_id from log_meal or get_day_summary's meals). Result names the food actually removed and what is left."""
    return tools.delete_meal_item(conn(), item_id)


@mcp.tool()
def delete_meal(meal_id: int) -> dict:
    """Delete a whole meal and its items."""
    return tools.delete_meal(conn(), meal_id)


@mcp.tool()
def get_day_summary(day: str | None = None) -> dict:
    """Totals and the day's meals for one day (call once per day asked about). day: the user's own words for the day ("today", "yesterday", "kal", "2 days ago", "monday"), or empty for today. Never compute or write a date yourself: the server knows the date and the 04:00 day start. `meals` lists every meal with meal_id, slot and items (item_id, food, quantity, grams, kcal): use it to find ids before editing, deleting or saving."""
    return tools.get_day_summary(conn(), day=day)


@mcp.tool()
def pending_prompt() -> dict:
    """Call this first when the user's message looks like an answer to a check-in ("3 eggs and toast"). Returns the meal slot they were last asked about, or null."""
    return tools.pending_prompt(conn())


@mcp.tool()
def skip_meal(slot: str | None = None, day: str | None = None) -> dict:
    """Record that a meal was not eaten. slot: breakfast|lunch|snack|dinner. If the user did not name a meal (just "skip"), leave slot empty: it skips the meal they were last asked about, and the result says which one. day: the user's own words for the day ("yesterday", "kal", "2 days ago"), or empty for today; never compute a date."""
    return tools.skip_meal(conn(), slot, day=day)


@mcp.tool()
def save_food(name: str, kcal_per_100g: float, protein_per_100g: float, carbs_per_100g: float,
              fat_per_100g: float, basis: str = "estimate", aliases: str = "",
              serving_unit: str | None = None, serving_grams: float | None = None) -> dict:
    """Save a food that search_foods could not find, so it gets the same numbers every time. basis: 'estimate' (your own estimate, will be labelled as an estimate), 'label' (values the user read from a package) or 'recipe'. Optional serving_unit/serving_grams, e.g. 'plate'/300. Prefer logging known ingredients instead when you can."""
    return tools.save_food(conn(), name, kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
                           basis, aliases, serving_unit, serving_grams)


@mcp.tool()
def save_meal(name: str, items: list[dict] | None = None, aliases: str = "", meal_id: int | None = None) -> dict:
    """Save a named reusable meal such as 'usual breakfast'. For "save this", pass meal_id of the logged meal (copies its items); otherwise items: [{"food_id", "quantity", "unit"}]. Saving does NOT log it as eaten."""
    return tools.save_meal(conn(), name, items, aliases, meal_id)


@mcp.tool()
def list_saved_meals() -> dict:
    """List the user's saved meals and their items."""
    return tools.list_saved_meals(conn())


@mcp.tool()
def log_saved_meal(name: str, meal_word: str | None = None, scale: float = 1.0, day: str | None = None) -> dict:
    """Log a saved meal as eaten (e.g. user says 'usual breakfast'). scale 0.5 = half. Only call when the user says they had it. meal_word: only a meal word the user typed for WHEN they ate it ("had my usual shake for dinner" -> "dinner"); otherwise empty and the server picks the meal. day: the user's own words for the day ("yesterday", "kal", "2 days ago"), or empty for today; never compute a date."""
    return tools.log_saved_meal(conn(), name, scale=scale, meal_word=meal_word, day=day)


if __name__ == "__main__":
    mcp.run()
