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
import sys

from . import db, foods


def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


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
            if existing:
                conn.execute(
                    """UPDATE food SET kcal_100g=?, protein_100g=?, carb_100g=?, fat_100g=?,
                       aliases=?, state_note=? WHERE id=?""",
                    (*vals100, alias, note, existing["id"]))
                conn.execute(
                    """INSERT INTO food_unit(food_id, unit_name, grams) VALUES (?,?,?)
                       ON CONFLICT(food_id, unit_name) DO UPDATE SET grams=excluded.grams""",
                    (existing["id"], "serving", g))
                conn.commit()
            else:
                foods.add_food(
                    conn, name=name, kcal_100g=vals100[0], protein_100g=vals100[1],
                    carb_100g=vals100[2], fat_100g=vals100[3], source="chatgpt_est",
                    aliases=alias, source_ref=ref, state_note=note, units={"serving": g})
                conn.commit()
            out["updated" if existing else "inserted"] += 1
    return out


if __name__ == "__main__":
    c = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    db.migrate(c)
    print(import_estimates(c, sys.argv[1]))
