"""Food records, portion units and search. Reads and writes the `food` tables."""
from __future__ import annotations

import re
import sqlite3

from .calc import GRAM_UNITS, D


class UnknownUnit(ValueError):
    """The unit has no gram weight for this food; the caller must ask the user."""

    def __init__(self, food_name: str, unit: str, known: list[str]):
        self.food_name, self.unit, self.known = food_name, unit, known
        super().__init__(
            f"no gram weight for '{unit}' of {food_name}; known units: {', '.join(known) or 'only grams'}"
        )


def add_food(
    conn: sqlite3.Connection,
    *,
    name: str,
    kcal_100g: float,
    protein_100g: float,
    carb_100g: float,
    fat_100g: float,
    source: str,
    aliases: str = "",
    source_ref: str | None = None,
    fiber_100g: float | None = None,
    state_note: str | None = None,
    dataset_version: str | None = None,
    units: dict[str, float] | None = None,
) -> int:
    cur = conn.execute(
        """INSERT INTO food(source, source_ref, name, aliases, kcal_100g, protein_100g,
                            carb_100g, fat_100g, fiber_100g, state_note, dataset_version)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (source, source_ref, name, aliases, kcal_100g, protein_100g, carb_100g,
         fat_100g, fiber_100g, state_note, dataset_version),
    )
    food_id = cur.lastrowid
    for unit, grams in (units or {}).items():
        conn.execute(
            "INSERT INTO food_unit(food_id, unit_name, grams) VALUES (?,?,?)",
            (food_id, unit.lower(), grams),
        )
    conn.commit()
    return food_id


def get_food(conn: sqlite3.Connection, food_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM food WHERE id = ?", (food_id,)).fetchone()
    if row is None:
        raise KeyError(f"food {food_id} not found")
    return row


def units_for(conn: sqlite3.Connection, food_id: int) -> dict[str, float]:
    rows = conn.execute("SELECT unit_name, grams FROM food_unit WHERE food_id = ?", (food_id,))
    return {r["unit_name"]: r["grams"] for r in rows}


# Plain words that should find the plain food before dishes that contain the word
# (names only, matched exactly; a name missing from the database is skipped).
STAPLES: dict[str, list[str]] = {
    "rice": ["boiled rice (uble chawal)"], "chawal": ["boiled rice (uble chawal)"],
    "tea": ["hot tea (garam chai)"], "chai": ["hot tea (garam chai)"],
    "coffee": ["instant coffee"],
    "curd": ["yogurt, plain, whole milk"], "dahi": ["yogurt, plain, whole milk"],
    "yogurt": ["yogurt, plain, whole milk"],
    "paneer": ["paneer", "paneer (100 g)"],
}


def _whole_word(name: str, aliases: str, phrase: str) -> bool:
    text = " " + re.sub(r"[/(),]", " ", name.lower()) + " " + (aliases or "").lower() + " "
    return f" {phrase} " in re.sub(r"\s+", " ", text)


def search(conn: sqlite3.Connection, query: str, limit: int = 8) -> list[dict]:
    """Full-text search over names and aliases. The caller (LLM) picks one id.
    Order: exact name, the user's own estimates, staple foods (STAPLES), then the rest, where
    unchecked INDB numbers (quality unverified/implausible) come after checked ones."""
    tokens = re.findall(r"[a-z0-9]+", query.lower())
    # "eggs" -> "egg", "bananas" -> "banana": names are stored in the singular
    tokens = [t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t for t in tokens]
    if not tokens:
        return []
    phrase = " ".join(tokens)
    match = " OR ".join(f'"{t}"*' for t in tokens)
    rows = conn.execute(
        """SELECT f.* FROM food_fts JOIN food f ON f.id = food_fts.rowid
           WHERE food_fts MATCH ? ORDER BY (lower(trim(f.name)) = ?) DESC,
                    (instr(' ' || replace(replace(replace(replace(lower(f.name),'/',' '),'(',' '),')',' '),',',' ') || ' ' || lower(f.aliases) || ' ',
                           ' ' || ? || ' ') > 0) DESC,
                    (coalesce(f.quality, '') IN ('unverified', 'implausible')),
                    (f.source != 'indb') DESC, bm25(food_fts), length(f.name) LIMIT ?""",
        (match, phrase, phrase, limit),
    ).fetchall()
    staples = []
    for name in STAPLES.get(phrase, []):
        r = conn.execute("SELECT * FROM food WHERE lower(trim(name)) = ?", (name,)).fetchone()
        if r is not None:
            staples.append(r)
    if staples:
        exact = [r for r in rows if r["name"].lower().strip() == phrase]
        own = [r for r in rows if r["source"] == "chatgpt_est" and _whole_word(r["name"], r["aliases"], phrase)]
        merged, seen = [], set()
        for r in exact + own + staples + list(rows):
            if r["id"] not in seen:
                seen.add(r["id"])
                merged.append(r)
        rows = merged[:limit]
    return [_row(conn, r) for r in rows]


def _row(conn: sqlite3.Connection, r) -> dict:
    return {
        "id": r["id"], "name": r["name"], "source": r["source"],
        "state_note": r["state_note"],
        "quality": r["quality"] if "quality" in r.keys() else None,
        "per_100g": {"kcal": r["kcal_100g"], "protein_g": r["protein_100g"],
                     "carb_g": r["carb_100g"], "fat_g": r["fat_100g"]},
        "units": units_for(conn, r["id"]),
    }


# Ends every "portion was guessed" note ("1 piece = 35 g (assumed)"). reports.py counts and strips it,
# so this marker is the one place that says "the amount was assumed, not given in grams".
ASSUMED_MARK = " (assumed)"


def resolve_grams(conn: sqlite3.Connection, food_id: int, quantity: float, unit: str):
    """Convert (quantity, unit) to grams. Returns (grams, source_kind, assumption|None)."""
    unit_n = unit.strip().lower()
    if unit_n in GRAM_UNITS:
        return D(quantity), "db_exact", None
    units = units_for(conn, food_id)
    candidates = [unit_n, unit_n.rstrip("s"), unit_n + "s"]
    for cand in candidates:
        if cand in units:
            grams = D(quantity) * D(units[cand])
            return grams, "db_portion", f"1 {cand} = {units[cand]:g} g{ASSUMED_MARK}"
    raise UnknownUnit(get_food(conn, food_id)["name"], unit, sorted(units))
