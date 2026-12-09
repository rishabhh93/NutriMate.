"""MCP (stdio) server exposing the NutriMate tools to an agent such as Hermes.

Run:  NUTRIMATE_DB=/path/to/nutrimate.db python -m nutrimate.mcp_server
Needs the `mcp` package (pip install mcp). Set NUTRIMATE_SEED_TEST=1 to load the
TEST-ONLY food list into an empty database.
"""
from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

from . import db, seed_test, tools

mcp = FastMCP("nutrimate")
_conn = None


def conn():
    global _conn
    if _conn is None:
        _conn = db.connect(os.environ.get("NUTRIMATE_DB", "nutrimate.db"))
        db.migrate(_conn)
        if os.environ.get("NUTRIMATE_SEED_TEST") == "1":
            seed_test.seed(_conn)
    return _conn


@mcp.tool()
def search_foods(query: str) -> dict:
    """Find foods by name (e.g. 'roti', 'egg'). Returns candidates with id, per-100g values and portion units. Choose an id from these; never invent one."""
    return tools.search_foods(conn(), query)


@mcp.tool()
def log_meal(items: list[dict], slot: str | None = None, local_date: str | None = None) -> dict:
    """Save a meal. items: [{"food_id": int, "quantity": number, "unit": "g" or a portion unit from search_foods}]. slot: breakfast|lunch|snack|dinner. Never pass calories; they are computed here."""
    return tools.log_meal(conn(), items, slot, local_date)


@mcp.tool()
def edit_meal_item(item_id: int, quantity: float | None = None, unit: str | None = None) -> dict:
    """Change quantity/unit of one logged item (item_id from log_meal). Numbers are recalculated."""
    return tools.edit_meal_item(conn(), item_id, quantity, unit)


@mcp.tool()
def delete_meal_item(item_id: int) -> dict:
    """Delete one logged item."""
    return tools.delete_meal_item(conn(), item_id)


@mcp.tool()
def delete_meal(meal_id: int) -> dict:
    """Delete a whole meal and its items."""
    return tools.delete_meal(conn(), meal_id)


@mcp.tool()
def get_day_summary(local_date: str | None = None) -> dict:
    """Totals (kcal, protein, carbs, fat) and per-meal breakdown for a date YYYY-MM-DD (default today)."""
    return tools.get_day_summary(conn(), local_date)


@mcp.tool()
def pending_prompt() -> dict:
    """Call this first when the user's message looks like an answer to a check-in ("3 eggs and toast"). Returns the meal slot they were last asked about, or null."""
    return tools.pending_prompt(conn())


@mcp.tool()
def skip_meal(slot: str, local_date: str | None = None) -> dict:
    """Record that a meal was not eaten. slot: breakfast|lunch|snack|dinner."""
    return tools.skip_meal(conn(), slot, local_date)


if __name__ == "__main__":
    mcp.run()
