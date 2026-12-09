"""Saved foods (label values, AI estimates, home recipes) and saved meals ("my usual breakfast").

Numbers for a saved food are written once, at save time, and then reused: the same dish gets the
same value every time, which keeps daily totals stable. An AI estimate is stored with source
'user_estimate' and is always reported as an estimate, never as verified data.
"""
from __future__ import annotations

import re
import sqlite3

from . import foods, meals
from .calc import Nutrients, atwater_warning, D

# How the caller says the numbers were obtained -> food.source
BASIS_SOURCE = {"label": "label", "estimate": "user_estimate", "recipe": "user"}


def save_food(conn: sqlite3.Connection, *, name: str, kcal_100g: float, protein_100g: float,
              carb_100g: float, fat_100g: float, basis: str = "estimate", aliases: str = "",
              serving_unit: str | None = None, serving_grams: float | None = None) -> dict:
    """Store a food the tables do not have. basis: 'label' (typed from a package), 'estimate'
    (AI estimate) or 'recipe' (computed from your own ingredients)."""
    if basis not in BASIS_SOURCE:
        raise ValueError(f"basis must be one of {sorted(BASIS_SOURCE)}")
    for label, v in (("kcal", kcal_100g), ("protein", protein_100g), ("carbs", carb_100g), ("fat", fat_100g)):
        if v < 0:
            raise ValueError(f"{label} cannot be negative")
    if kcal_100g > 900:
        raise ValueError("more than 900 kcal per 100 g is not possible for food")
    units = {serving_unit.lower(): serving_grams} if serving_unit and serving_grams else None
    food_id = foods.add_food(
        conn, name=name, kcal_100g=kcal_100g, protein_100g=protein_100g, carb_100g=carb_100g,
        fat_100g=fat_100g, source=BASIS_SOURCE[basis], aliases=aliases, units=units,
        state_note=None, dataset_version=None)
    warn = atwater_warning(Nutrients(D(kcal_100g), D(protein_100g), D(carb_100g), D(fat_100g)))
    return {"food_id": food_id, "name": name, "basis": basis,
            "warnings": [warn] if warn else []}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", s.lower()).strip()


def save_meal(conn: sqlite3.Connection, name: str, items: list[dict], aliases: str = "") -> dict:
    if not items:
        raise ValueError("a saved meal needs at least one item")
    for i in items:                                  # fail early on a bad id or unit
        foods.resolve_grams(conn, i["food_id"], i["quantity"], i["unit"])
    with conn:
        cur = conn.execute("INSERT INTO saved_meal(name, aliases) VALUES (?,?)", (name.strip(), aliases))
        sid = cur.lastrowid
        for i in items:
            conn.execute("INSERT INTO saved_meal_item(saved_meal_id, food_id, quantity, unit) VALUES (?,?,?,?)",
                         (sid, i["food_id"], i["quantity"], i["unit"]))
    return {"saved_meal_id": sid, "name": name.strip(), "items": len(items)}


def _items(conn, sid: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT i.food_id, i.quantity, i.unit, f.name AS food FROM saved_meal_item i
           JOIN food f ON f.id = i.food_id WHERE i.saved_meal_id = ? ORDER BY i.id""", (sid,))]


def list_saved(conn: sqlite3.Connection) -> list[dict]:
    return [{"id": r["id"], "name": r["name"], "aliases": r["aliases"], "items": _items(conn, r["id"])}
            for r in conn.execute("SELECT * FROM saved_meal ORDER BY name")]


def find(conn: sqlite3.Connection, query: str) -> list[sqlite3.Row]:
    """Exact name/alias match wins; otherwise any saved meal whose name or alias contains the query."""
    q = _norm(query)
    rows = conn.execute("SELECT * FROM saved_meal").fetchall()
    exact = [r for r in rows if q == _norm(r["name"]) or q in [_norm(a) for a in r["aliases"].split(",")]]
    if exact:
        return exact
    return [r for r in rows if q and (q in _norm(r["name"]) or any(q in _norm(a) for a in r["aliases"].split(",")))]


def log_saved(conn: sqlite3.Connection, query: str, *, slot: str | None = None, scale: float = 1.0,
              local_date: str | None = None) -> dict:
    """Log a saved meal as eaten now (explicit act). scale=0.5 logs half of it."""
    if scale <= 0:
        raise ValueError("scale must be positive")
    matches = find(conn, query)
    if not matches:
        return {"error": f"no saved meal matches '{query}'",
                "saved_meals": [r["name"] for r in conn.execute("SELECT name FROM saved_meal ORDER BY name")]}
    if len(matches) > 1:
        return {"error": f"'{query}' matches several saved meals; ask which one",
                "options": [r["name"] for r in matches]}
    items = [{"food_id": i["food_id"], "quantity": i["quantity"] * scale, "unit": i["unit"]}
             for i in _items(conn, matches[0]["id"])]
    result = meals.log_meal(conn, items=items, slot=slot, local_date=local_date)
    return {"saved_meal": matches[0]["name"], **result}
