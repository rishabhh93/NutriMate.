"""Meal records: log, edit, delete. All numbers computed here, snapshotted on write."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import foods
from .calc import ZERO, Nutrients, atwater_warning, D, r2, scale

DEFAULT_TZ = "Asia/Kolkata"
DEFAULT_DAY_START_HOUR = 4


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def local_date_for(when_utc: datetime, tz: str = DEFAULT_TZ,
                   day_start_hour: int = DEFAULT_DAY_START_HOUR) -> str:
    """Local calendar date, where the 'day' starts at `day_start_hour` (late snacks count for yesterday)."""
    local = when_utc.astimezone(ZoneInfo(tz))
    return (local - timedelta(hours=day_start_hour)).date().isoformat()


def infer_slot(when_utc: datetime, tz: str = DEFAULT_TZ) -> str:
    """Best-guess meal slot from the local time, used only when the caller gives none."""
    hour = when_utc.astimezone(ZoneInfo(tz)).hour
    if 4 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 16:
        return "lunch"
    if 16 <= hour < 20:
        return "snack"
    return "dinner"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _log_change(conn, entity: str, entity_id: int, action: str, before, after) -> None:
    conn.execute(
        "INSERT INTO change_log(ts_utc, entity, entity_id, action, before_json, after_json) VALUES (?,?,?,?,?,?)",
        (_iso(now_utc()), entity, entity_id, action,
         json.dumps(before) if before is not None else None,
         json.dumps(after) if after is not None else None),
    )


def _compute_item(conn, food_id: int, quantity: float, unit: str) -> dict:
    food = foods.get_food(conn, food_id)
    grams, source_kind, assumption = foods.resolve_grams(conn, food_id, quantity, unit)
    # Where the per-100 g values came from decides how the item is labelled in reports.
    source_kind = {"label": "label", "user_estimate": "llm_estimate", "user": "recipe",
                   "chatgpt_est": "llm_estimate"}.get(
        food["source"], source_kind)
    if food["source"] in ("user_estimate", "chatgpt_est"):
        assumption = "; ".join(filter(None, [assumption, "estimated value, not from a food table"]))
    per100 = Nutrients(D(food["kcal_100g"]), D(food["protein_100g"]),
                       D(food["carb_100g"]), D(food["fat_100g"]))
    n = scale(per100, grams).rounded()
    quality = food["quality"] if "quality" in food.keys() else None
    if quality == "implausible":
        warnings = [f"{food['name']}: this number looks wrong in the source data"]
    elif quality == "unverified":
        warnings = [f"{food['name']}: unverified number"]
    else:
        warnings = [w for w in [atwater_warning(per100)] if w]
    return {
        "food_id": food_id, "description_raw": food["name"], "quantity": quantity,
        "unit": unit, "grams": float(r2(grams)), "kcal": float(n.kcal),
        "protein_g": float(n.protein_g), "carb_g": float(n.carb_g), "fat_g": float(n.fat_g),
        "source_kind": source_kind, "assumptions": assumption, "warnings": warnings,
    }


def _auto_key(local_date: str, slot: str | None, items: list[dict]) -> str:
    norm = sorted((i["food_id"], float(i["quantity"]), i["unit"].lower()) for i in items)
    return hashlib.sha256(json.dumps([local_date, slot, norm]).encode()).hexdigest()[:32]


def get_meal(conn: sqlite3.Connection, meal_id: int) -> dict:
    meal = conn.execute("SELECT * FROM meal WHERE id = ?", (meal_id,)).fetchone()
    if meal is None:
        raise KeyError(f"meal {meal_id} not found")
    items = [dict(r) for r in conn.execute("SELECT * FROM meal_item WHERE meal_id = ? ORDER BY id", (meal_id,))]
    totals = _sum(items)
    return {"meal": dict(meal), "items": items, "totals": totals}


def _sum(items: list[dict]) -> dict:
    total = ZERO
    for i in items:
        total = total + Nutrients(D(i["kcal"]), D(i["protein_g"]), D(i["carb_g"]), D(i["fat_g"]))
    return total.rounded().as_floats()


def log_meal(conn: sqlite3.Connection, *, items: list[dict], slot: str | None = None,
             local_date: str | None = None, eaten_at_utc: datetime | None = None,
             idempotency_key: str | None = None, note: str | None = None) -> dict:
    """items: [{food_id, quantity, unit}]. Returns the saved meal; `duplicate` is True when
    an identical meal was already logged (nothing new is written)."""
    when = eaten_at_utc or now_utc()
    local_date = local_date or local_date_for(when)
    slot = slot or infer_slot(when)
    key = idempotency_key or _auto_key(local_date, slot, items)

    existing = conn.execute("SELECT id FROM meal WHERE idempotency_key = ?", (key,)).fetchone()
    if existing:
        return {**get_meal(conn, existing["id"]), "duplicate": True, "warnings": []}

    computed = [_compute_item(conn, i["food_id"], i["quantity"], i["unit"]) for i in items]
    with conn:
        cur = conn.execute(
            """INSERT INTO meal(local_date, slot, eaten_at_utc, note, idempotency_key, created_at_utc)
               VALUES (?,?,?,?,?,?)""",
            (local_date, slot, _iso(when), note, key, _iso(now_utc())),
        )
        meal_id = cur.lastrowid
        for c in computed:
            conn.execute(
                """INSERT INTO meal_item(meal_id, food_id, description_raw, quantity, unit, grams,
                       kcal, protein_g, carb_g, fat_g, source_kind, assumptions)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (meal_id, c["food_id"], c["description_raw"], c["quantity"], c["unit"], c["grams"],
                 c["kcal"], c["protein_g"], c["carb_g"], c["fat_g"], c["source_kind"], c["assumptions"]),
            )
        _log_change(conn, "meal", meal_id, "create", None, {"items": len(computed), "local_date": local_date})
    result = get_meal(conn, meal_id)
    warnings = [w for c in computed for w in c["warnings"]]
    return {**result, "duplicate": False, "warnings": warnings}


def edit_meal_item(conn: sqlite3.Connection, item_id: int, *, quantity: float | None = None,
                   unit: str | None = None) -> dict:
    row = conn.execute("SELECT * FROM meal_item WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise KeyError(f"meal item {item_id} not found")
    if row["food_id"] is None:
        raise ValueError("custom items cannot be recalculated; delete and re-add")
    new_q = quantity if quantity is not None else row["quantity"]
    new_u = unit if unit is not None else row["unit"]
    c = _compute_item(conn, row["food_id"], new_q, new_u)
    before = dict(row)
    with conn:
        conn.execute(
            """UPDATE meal_item SET quantity=?, unit=?, grams=?, kcal=?, protein_g=?, carb_g=?,
                      fat_g=?, source_kind=?, assumptions=? WHERE id=?""",
            (new_q, new_u, c["grams"], c["kcal"], c["protein_g"], c["carb_g"], c["fat_g"],
             c["source_kind"], c["assumptions"], item_id),
        )
        _log_change(conn, "meal_item", item_id, "update", before,
                    {"quantity": new_q, "unit": new_u, "kcal": c["kcal"]})
    return get_meal(conn, row["meal_id"])


def delete_meal_item(conn: sqlite3.Connection, item_id: int) -> None:
    row = conn.execute("SELECT * FROM meal_item WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise KeyError(f"meal item {item_id} not found")
    with conn:
        conn.execute("DELETE FROM meal_item WHERE id = ?", (item_id,))
        _log_change(conn, "meal_item", item_id, "delete", dict(row), None)


def delete_meal(conn: sqlite3.Connection, meal_id: int) -> None:
    data = get_meal(conn, meal_id)
    with conn:
        conn.execute("DELETE FROM meal WHERE id = ?", (meal_id,))
        _log_change(conn, "meal", meal_id, "delete", {"meal": data["meal"], "items": data["items"]}, None)
