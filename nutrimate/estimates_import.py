"""Import personal calorie estimates (e.g. from ChatGPT) from a CSV into the food table.

The CSV is personal data and must stay out of git (keep it in the git-ignored data/ folder).
Columns: name, grams, kcal, protein_g, carb_g, fat_g [, aliases, note]
Each row describes ONE portion weighing `grams`; it is stored per 100 g with that portion as a
unit, so the quantity stays changeable. Rows missing grams or any macro are skipped, never
stored as zero. Stored as source 'chatgpt_est' and reported as an estimate.

Run:  NUTRIMATE_DB=... python -m nutrimate.estimates_import PATH.csv
"""
from __future__ import annotations

import csv
import os
import re
import sys

from . import db, foods


def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


_COUNT = re.compile(r"\((\d+(?:\.\d+)?)\s*([a-zA-Z]*)\)")
_NOT_COUNTS = {"g", "gm", "gram", "grams", "ml", "l", "kg", "oz"}


def count_units(name: str, grams: float) -> dict[str, float]:
    """Units implied by a count in the name, so "2 eggs" is 2 x 50 g and not 2 portions.
    "Egg whole boiled (2 eggs)", 100 g -> {"egg": 50}; "Roti (1.5)", 54 g -> {"roti": 36};
    "Bread (5 slices)" -> {"slice": 30}. Weights/volumes like "(250 ml)" add nothing."""
    m = _COUNT.search(name)
    if not m or float(m.group(1)) <= 0:
        return {}
    n, word = float(m.group(1)), m.group(2).lower()
    if word in _NOT_COUNTS:
        return {}
    if not word:                                    # "Roti (1.5)": the food itself is the unit
        word = name[:m.start()].strip().split()[0].lower() if name[:m.start()].strip() else ""
    if word.endswith("es") and word[:-2].endswith(("ch", "sh")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return {word: round(grams / n, 1)} if word else {}


def import_estimates(conn, path: str) -> dict:
    out = {"inserted": 0, "updated": 0, "skipped": 0}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("name") or "").strip()
            g = _num(row.get("grams"))
            vals = [_num(row.get(k)) for k in ("kcal", "protein_g", "carb_g", "fat_g")]
            if not name or not g or g <= 0 or any(v is None for v in vals):
                out["skipped"] += 1
                continue
            k, p, c, f = (v / g * 100 for v in vals)
            ref = name.lower()
            existing = conn.execute(
                "SELECT id FROM food WHERE source='chatgpt_est' AND source_ref=?", (ref,)).fetchone()
            alias = (row.get("aliases") or "").strip()
            note = (row.get("note") or "").strip() or None
            vals100 = (round(k, 1), round(p, 1), round(c, 1), round(f, 1))
            units = {"serving": g, **count_units(name, g)}
            if existing:
                conn.execute(
                    """UPDATE food SET kcal_100g=?, protein_100g=?, carb_100g=?, fat_100g=?,
                       aliases=?, state_note=? WHERE id=?""",
                    (*vals100, alias, note, existing["id"]))
                for u, ug in units.items():
                    conn.execute(
                        """INSERT INTO food_unit(food_id, unit_name, grams) VALUES (?,?,?)
                           ON CONFLICT(food_id, unit_name) DO UPDATE SET grams=excluded.grams""",
                        (existing["id"], u, ug))
                conn.commit()
            else:
                foods.add_food(
                    conn, name=name, kcal_100g=vals100[0], protein_100g=vals100[1],
                    carb_100g=vals100[2], fat_100g=vals100[3], source="chatgpt_est",
                    aliases=alias, source_ref=ref, state_note=note, units=units)
                conn.commit()
            out["updated" if existing else "inserted"] += 1
    return out


if __name__ == "__main__":
    c = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    db.migrate(c)
    print(import_estimates(c, sys.argv[1]))
