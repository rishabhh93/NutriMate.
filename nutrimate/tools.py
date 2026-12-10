"""LLM-facing tool functions: a thin, JSON-safe layer over the domain core.

The model supplies food IDs, quantities and units only. It never supplies
nutrition numbers; those are computed in `meals.log_meal`.
"""
from __future__ import annotations

import sqlite3

from . import foods, meals, reminders, reports, saved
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
    return log_meal_payload(r)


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
    out = reports.day_totals(conn, d)
    out["reply_text"] = reports.render_daily(conn, d)
    return out


def pending_prompt(conn: sqlite3.Connection) -> dict:
    """Which meal the user was last asked about (and has not answered), or null."""
    return {"pending": reminders.pending_prompt(conn, meals.now_utc())}


def skip_meal(conn: sqlite3.Connection, slot: str | None = None, local_date: str | None = None) -> dict:
    """Record that a meal (breakfast|lunch|snack|dinner) was not eaten. No slot = the meal last asked about."""
    try:
        return reminders.skip_meal(conn, slot, local_date)
    except ValueError as e:
        return {"error": str(e)}


def save_food(conn: sqlite3.Connection, name: str, kcal_per_100g: float, protein_per_100g: float,
              carbs_per_100g: float, fat_per_100g: float, basis: str = "estimate", aliases: str = "",
              serving_unit: str | None = None, serving_grams: float | None = None) -> dict:
    """Save a food that search_foods could not find, so the same dish gets the same numbers next time."""
    try:
        return saved.save_food(conn, name=name, kcal_100g=kcal_per_100g, protein_100g=protein_per_100g,
                               carb_100g=carbs_per_100g, fat_100g=fat_per_100g, basis=basis,
                               aliases=aliases, serving_unit=serving_unit, serving_grams=serving_grams)
    except ValueError as e:
        return {"error": str(e)}


def save_meal(conn: sqlite3.Connection, name: str, items: list[dict], aliases: str = "") -> dict:
    """Save a named meal ("usual breakfast") from items [{food_id, quantity, unit}]. Does not log it."""
    try:
        return saved.save_meal(conn, name, items, aliases)
    except (ValueError, KeyError, UnknownUnit, sqlite3.IntegrityError) as e:
        return {"error": f"could not save meal: {e}"}


def list_saved_meals(conn: sqlite3.Connection) -> dict:
    return {"saved_meals": saved.list_saved(conn)}


def log_saved_meal(conn: sqlite3.Connection, name: str, slot: str | None = None, scale: float = 1.0,
                   local_date: str | None = None) -> dict:
    """Log a saved meal as eaten. Only call when the user says they had it."""
    try:
        r = saved.log_saved(conn, name, slot=slot, scale=scale, local_date=local_date)
    except ValueError as e:
        return {"error": str(e)}
    if "error" in r:
        return r
    return {"saved_meal": r["saved_meal"], **log_meal_payload(r)}


def log_meal_payload(r: dict) -> dict:
    """Same JSON shape as tools.log_meal, from a meals.log_meal result."""
    payload = {
        "meal_id": r["meal"]["id"], "duplicate": r["duplicate"], "slot": r["meal"]["slot"],
        "local_date": r["meal"]["local_date"], "totals": r["totals"], "warnings": r["warnings"],
        "items": [{"item_id": i["id"], "food": i["description_raw"], "grams": i["grams"],
                   "kcal": i["kcal"], "protein_g": i["protein_g"], "carb_g": i["carb_g"],
                   "fat_g": i["fat_g"], "basis": i["source_kind"], "assumption": i["assumptions"]}
                  for i in r["items"]],
    }
    payload["reply_text"] = reports.render_logged(payload)
    return payload
