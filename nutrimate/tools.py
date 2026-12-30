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


# Words the user may type for a meal. The model passes the word on; the server picks the slot.
MEAL_WORDS = {
    "breakfast": "breakfast", "nashta": "breakfast", "naashta": "breakfast", "morning": "breakfast",
    "lunch": "lunch", "dopahar": "lunch", "afternoon": "lunch",
    "snack": "snack", "snacks": "snack", "evening": "snack", "shaam": "snack",
    "dinner": "dinner", "supper": "dinner", "raat": "dinner", "night": "dinner",
}


def _day(day: str | None, local_date: str | None):
    """The chat model passes `day` (the user's words); code callers pass `local_date`. Returns (date, error)."""
    if day is None or local_date is not None:
        return local_date, None
    if not day.strip():
        return None, None             # empty = default (today, or the day a reminder is waiting on)
    return meals.resolve_day(day)


def _past_day_needs_meal(day: str | None, local_date: str | None, named: str | None) -> dict | None:
    """A day before today with no meal named: ask, never borrow today's reminder or clock."""
    if day is None or not local_date or (named or "").strip():
        return None
    if local_date < meals.local_date_for(meals.now_utc()):
        return {"error": f"which meal was it on {local_date}? ask the user, then pass meal_word "
                         "(breakfast, lunch, snack or dinner) together with day"}
    return None


def resolve_slot(conn: sqlite3.Connection, meal_word: str | None, local_date: str | None):
    """Which meal to file under. Order: the meal word the user typed; else the meal a reminder
    is waiting on; else the user's own reminder times (meals.infer_slot).
    Returns (slot, local_date, error)."""
    word = (meal_word or "").strip().lower()
    if word:
        for w in word.replace("-", " ").split():
            if w in MEAL_WORDS:
                return MEAL_WORDS[w], local_date, None
        return None, local_date, (f"'{meal_word}' is not a meal; ask the user which meal it was "
                                  "(breakfast, lunch, snack or dinner), or leave meal_word empty")
    now = meals.now_utc()
    pending = reminders.pending_prompt(conn, now)
    if pending is not None:
        return pending["slot"], local_date or pending["local_date"], None
    return meals.infer_slot(conn, now), local_date, None


def log_meal(conn: sqlite3.Connection, items: list[dict], slot: str | None = None,
             local_date: str | None = None, meal_word: str | None = None, day: str | None = None) -> dict:
    """Save a meal. items = [{food_id, quantity, unit}]. unit is 'g' or a portion unit from search_foods.
    The chat model passes only meal_word and day (what the user typed); `slot`/`local_date` are for code callers."""
    local_date, err = _day(day, local_date)
    if err:
        return {"error": err}
    if slot is None and (ask := _past_day_needs_meal(day, local_date, meal_word)):
        return ask
    if slot is None:
        slot, local_date, err = resolve_slot(conn, meal_word, local_date)
        if err:
            return {"error": err}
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
    edited = next(_item(i) for i in r["items"] if i["id"] == item_id)
    return {"edited": edited, **_meal_view(r)}


def delete_meal_item(conn: sqlite3.Connection, item_id: int) -> dict:
    """Delete one item. The result names the food that was removed and what is left in the meal."""
    row = conn.execute("SELECT * FROM meal_item WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        return {"error": f"meal item {item_id} not found"}
    meals.delete_meal_item(conn, item_id)
    return {"deleted": _item(row), **_meal_view(meals.get_meal(conn, row["meal_id"]))}


def _item(i) -> dict:
    return {"item_id": i["id"], "food": i["description_raw"], "quantity": i["quantity"],
            "unit": i["unit"], "grams": i["grams"], "kcal": i["kcal"]}


def _meal_view(r: dict) -> dict:
    m = r["meal"]
    return {"meal_id": m["id"], "slot": m["slot"], "local_date": m["local_date"],
            "items": [_item(i) for i in r["items"]], "totals": r["totals"]}


def day_meals(conn: sqlite3.Connection, local_date: str) -> list[dict]:
    """Every meal of the day with its items and ids (what edit/delete/save need)."""
    out = []
    for m in conn.execute("SELECT id, status FROM meal WHERE local_date = ? ORDER BY eaten_at_utc, id",
                          (local_date,)):
        v = _meal_view(meals.get_meal(conn, m["id"]))
        v["status"] = m["status"]
        out.append(v)
    return out


def delete_meal(conn: sqlite3.Connection, meal_id: int) -> dict:
    try:
        meals.delete_meal(conn, meal_id)
    except KeyError as e:
        return {"error": str(e)}
    return {"deleted_meal_id": meal_id}


def get_day_summary(conn: sqlite3.Connection, local_date: str | None = None, day: str | None = None) -> dict:
    """Totals and per-meal breakdown for a day (default: today)."""
    local_date, err = _day(day, local_date)
    if err:
        return {"error": err}
    d = local_date or meals.local_date_for(meals.now_utc())
    out = reports.day_totals(conn, d)
    out["meals"] = day_meals(conn, d)
    out["reply_text"] = reports.render_daily(conn, d)
    return out


def pending_prompt(conn: sqlite3.Connection) -> dict:
    """Which meal the user was last asked about (and has not answered), or null."""
    return {"pending": reminders.pending_prompt(conn, meals.now_utc())}


def skip_meal(conn: sqlite3.Connection, slot: str | None = None, local_date: str | None = None,
              day: str | None = None) -> dict:
    """Record that a meal (breakfast|lunch|snack|dinner) was not eaten. No slot = the meal last asked about."""
    local_date, err = _day(day, local_date)
    if err:
        return {"error": err}
    if ask := _past_day_needs_meal(day, local_date, slot):
        return ask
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


def save_meal(conn: sqlite3.Connection, name: str, items: list[dict] | None = None, aliases: str = "",
              meal_id: int | None = None) -> dict:
    """Save a named meal ("usual breakfast") from items [{food_id, quantity, unit}], or copy the
    items of an already logged meal (meal_id). Does not log it."""
    try:
        if meal_id is not None:
            items = [{"food_id": i["food_id"], "quantity": i["quantity"], "unit": i["unit"]}
                     for i in meals.get_meal(conn, meal_id)["items"] if i["food_id"] is not None]
        if not items:
            return {"error": "nothing to save: give items or the meal_id of a logged meal"}
        return saved.save_meal(conn, name, items, aliases)
    except (ValueError, KeyError, UnknownUnit, sqlite3.IntegrityError) as e:
        return {"error": f"could not save meal: {e}"}


def list_saved_meals(conn: sqlite3.Connection) -> dict:
    return {"saved_meals": saved.list_saved(conn)}


def log_saved_meal(conn: sqlite3.Connection, name: str, slot: str | None = None, scale: float = 1.0,
                   local_date: str | None = None, meal_word: str | None = None, day: str | None = None) -> dict:
    """Log a saved meal as eaten. Only call when the user says they had it."""
    local_date, err = _day(day, local_date)
    if err:
        return {"error": err}
    if slot is None and (ask := _past_day_needs_meal(day, local_date, meal_word)):
        return ask
    if slot is None:
        slot, local_date, err = resolve_slot(conn, meal_word, local_date)
        if err:
            return {"error": err}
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
