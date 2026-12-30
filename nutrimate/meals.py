"""Meal records: log, edit, delete. All numbers computed here, snapshotted on write."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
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


# Day words the chat model may pass on as the user typed them. The server turns them into dates,
# because the model does not know today's date (on Dec 31, 2026 it guessed 2025).
DAY_WORDS = {"today": 0, "aaj": 0, "tonight": 0, "now": 0, "this": 0,
             "yesterday": 1, "kal": 1, "yday": 1,
             "day before yesterday": 2, "parso": 2, "parson": 2}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
# Said after the day ("yesterday night", "kal raat"): the time of day doesn't change the date.
TIME_OF_DAY = {"night", "raat", "morning", "subah", "evening", "shaam", "afternoon", "dopahar"}
MAX_DAYS_BACK = 30


def _tidy_day(day: str | None) -> str:
    words = re.sub(r"[^\w\s-]", " ", (day or "").lower().replace("_", " ")).split()
    while words and words[0] in ("the", "on", "for"):
        words = words[1:]
    if words[:1] == ["last"] and len(words) == 2 and words[1] in TIME_OF_DAY:
        return "last night"                 # "last night", "last evening": kept as one phrase
    if len(words) > 1 and words[-1] in TIME_OF_DAY:
        words = words[:-1]
    return " ".join(words)


def resolve_day(day: str | None, now: datetime | None = None, tz: str = DEFAULT_TZ) -> tuple[str | None, str | None]:
    """Turn the user's own day words into a NutriMate date (04:00 day start). Returns (date, error).

    Accepts: empty (today), today/aaj/tonight/this morning, yesterday/kal (+ night/raat...),
    day before yesterday/parso, "last night", "N days ago/back" (digits or one..ten),
    a weekday name (the latest one, today included; "last monday" = a week back if today),
    or YYYY-MM-DD within the last 30 days. Anything else, a future date or an older one,
    returns an error so the model asks the user."""
    now = now or now_utc()
    today = date.fromisoformat(local_date_for(now, tz))
    word = _tidy_day(day)
    if word == "last night":
        # the latest night already over: before 04:00 that is still today's NutriMate day
        return local_date_for(now - timedelta(hours=12), tz), None
    last = word.startswith("last ")
    if last:
        word = word[5:]
    if not word:
        return today.isoformat(), None
    back = DAY_WORDS.get(word)
    if back is None:
        m = re.fullmatch(r"(\d+|" + "|".join(NUMBER_WORDS) + r") days? (?:ago|back)", word)
        if m:
            n = m.group(1)
            back = int(n) if n.isdigit() else NUMBER_WORDS[n]
        elif word in WEEKDAYS:
            back = (today.weekday() - WEEKDAYS.index(word)) % 7 or (7 if last else 0)
        else:
            try:
                back = (today - date.fromisoformat(word)).days
            except ValueError:
                return None, (f"don't understand the day '{day}'; pass the user's own words like "
                              "'today', 'yesterday' or '2 days ago', or ask which day")
    if back < 0:
        return None, f"'{day}' is in the future; ask the user which day they mean"
    if back > MAX_DAYS_BACK:
        return None, (f"'{day}' is more than {MAX_DAYS_BACK} days ago; ask the user which day they mean "
                      "(pass their own words like 'yesterday', never compute a date)")
    return (today - timedelta(days=back)).isoformat(), None


MEAL_SLOTS = ("breakfast", "lunch", "snack", "dinner")
# Used only if the reminder_slot table has no times (it always has them after migrations).
_FALLBACK_TIMES = {"breakfast": "09:00", "lunch": "15:00", "snack": "18:00", "dinner": "22:00"}


def meal_windows(conn: sqlite3.Connection | None,
                 day_start_hour: int = DEFAULT_DAY_START_HOUR) -> list[tuple[str, int, int]]:
    """Each meal's time window, from the user's own reminder times (reminder_slot, enabled or not).
    A window runs from halfway after the previous meal's reminder to halfway before the next one;
    the first starts at the day start (04:00) and the last runs until the next day start.
    Returns [(slot, start_minute, end_minute)] with minutes counted from the day start."""
    times = dict(_FALLBACK_TIMES)
    if conn is not None:
        rows = conn.execute("SELECT name, local_time FROM reminder_slot WHERE name IN (?,?,?,?)",
                            MEAL_SLOTS).fetchall()
        times.update({r[0]: r[1] for r in rows})

    def rel(hhmm: str) -> int:
        h, m = map(int, hhmm.split(":"))
        return (h * 60 + m - day_start_hour * 60) % 1440

    order = sorted(MEAL_SLOTS, key=lambda s: rel(times[s]))
    marks = [rel(times[s]) for s in order]
    out = []
    for i, slot in enumerate(order):
        start = 0 if i == 0 else (marks[i - 1] + marks[i]) // 2
        end = 1440 if i == len(order) - 1 else (marks[i] + marks[i + 1]) // 2
        out.append((slot, start, end))
    return out


def infer_slot(conn: sqlite3.Connection | None, when_utc: datetime, tz: str = DEFAULT_TZ,
               day_start_hour: int = DEFAULT_DAY_START_HOUR) -> str:
    """Meal slot for a time when the user named none, from the user's own reminder times.
    With lunch 15:00, snack 18:00, dinner 22:00 (breakfast 09:00): breakfast 04:00-12:00,
    lunch 12:00-16:30, snack 16:30-20:00, dinner 20:00-04:00."""
    local = when_utc.astimezone(ZoneInfo(tz))
    minute = (local.hour * 60 + local.minute - day_start_hour * 60) % 1440
    for slot, start, end in meal_windows(conn, day_start_hour):
        if start <= minute < end:
            return slot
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
    slot = slot or infer_slot(conn, when)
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
