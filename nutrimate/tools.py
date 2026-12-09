"""LLM-facing tool functions: a thin, JSON-safe layer over the domain core.

The model supplies food IDs, quantities and units only. It never supplies
nutrition numbers; those are computed in `meals.log_meal`.
"""
from __future__ import annotations

import sqlite3

from . import foods, meals, reminders, reports
from .foods import UnknownUnit


def search_foods(conn: sqlite3.Connection, query: str) -> dict:
    """Find foods by name. Returns candidates with id, per-100 g values and known portion units."""
    return {"results": foods.search(conn, query)}


def log_meal(conn: sqlite3.Connection, items: list[dict], slot: str | None = None,
             local_date: str | None = None) -> dict:
    """Save a meal. items = [{food_id, quantity, unit}]. unit is 'g' or a portion unit from search_foods."""
    try:
        r = meals.log_meal(conn, items=items, slot=slot, local_date=local_date)
    except UnknownUnit as e:
        return {"error": str(e), "known_units": e.known,
                "hint": "ask the user for the weight in grams or pick a known unit"}
    except KeyError as e:
        return {"error": f"unknown food id: {e}"}
    return {
        "meal_id": r["meal"]["id"], "duplicate": r["duplicate"], "slot": r["meal"]["slot"],
        "local_date": r["meal"]["local_date"], "totals": r["totals"], "warnings": r["warnings"],
        "items": [{"item_id": i["id"], "food": i["description_raw"], "grams": i["grams"],
                   "kcal": i["kcal"], "protein_g": i["protein_g"], "carb_g": i["carb_g"],
                   "fat_g": i["fat_g"], "basis": i["source_kind"], "assumption": i["assumptions"]}
                  for i in r["items"]],
    }


def edit_meal_item(conn: sqlite3.Connection, item_id: int, quantity: float | None = None,
                   unit: str | None = None) -> dict:
    """Change the quantity or unit of one logged item; numbers are recalculated."""
    try:
        r = meals.edit_meal_item(conn, item_id, quantity=quantity, unit=unit)
    except (KeyError, ValueError, UnknownUnit) as e:
        return {"error": str(e)}
    return {"meal_id": r["meal"]["id"], "totals": r["totals"]}


def delete_meal_item(conn: sqlite3.Connection, item_id: int) -> dict:
    try:
        meals.delete_meal_item(conn, item_id)
    except KeyError as e:
        return {"error": str(e)}
    return {"deleted_item_id": item_id}


def delete_meal(conn: sqlite3.Connection, meal_id: int) -> dict:
    try:
        meals.delete_meal(conn, meal_id)
    except KeyError as e:
        return {"error": str(e)}
    return {"deleted_meal_id": meal_id}


def get_day_summary(conn: sqlite3.Connection, local_date: str | None = None) -> dict:
    """Totals and per-meal breakdown for a day (default: today)."""
    d = local_date or meals.local_date_for(meals.now_utc())
    return reports.day_totals(conn, d)


def pending_prompt(conn: sqlite3.Connection) -> dict:
    """Which meal the user was last asked about (and has not answered), or null."""
    return {"pending": reminders.pending_prompt(conn, meals.now_utc())}


def skip_meal(conn: sqlite3.Connection, slot: str, local_date: str | None = None) -> dict:
    """Record that a meal (breakfast|lunch|snack|dinner) was not eaten."""
    try:
        return reminders.skip_meal(conn, slot, local_date)
    except ValueError as e:
        return {"error": str(e)}
