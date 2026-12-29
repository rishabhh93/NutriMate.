"""Replace INDB dish numbers with checked corrections (ChatGPT estimates) from a private CSV.

INDB recipes often count all frying oil as eaten, or cooking water as food, so about half of its
dishes are far off. The corrections CSV is personal data: keep it in the git-ignored data/ folder.

Columns: indb_name, kcal_100g, protein_100g, carb_100g, fat_100g, serving_unit, serving_g, source
  - indb_name matches an INDB food name exactly (spaces and case ignored)
  - values are per 100 g as served; serving_unit/serving_g give one typical portion, which
    replaces INDB's own portion weights for that dish (they came from the same wrong recipes)
  - source is 'chatgpt' (the only kind for now)
Matched rows get the new numbers and quality='chatgpt'; re-importing INDB never overwrites them.
Rows with a missing number, kcal over 900 or no matching INDB food are reported and skipped.
Idempotent: running it twice gives the same database.

Run:  NUTRIMATE_DB=... python -m nutrimate.corrections_import PATH.csv
"""
from __future__ import annotations

import csv
import os
import re
import sys

from . import db
from .calc import Nutrients, D, implausible_reason


def norm(name: str) -> str:
    """INDB names contain non-breaking spaces; compare names without them."""
    return re.sub(r"\s+", " ", name.replace("\xa0", " ")).strip().lower()


def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def import_corrections(conn, path: str) -> dict:
    by_name = {norm(r["name"]): r["id"] for r in
               conn.execute("SELECT id, name FROM food WHERE source = 'indb'")}
    out = {"updated": 0, "skipped": [], "unmatched": [], "check": []}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("indb_name") or "").strip()
            vals = [_num(row.get(k)) for k in ("kcal_100g", "protein_100g", "carb_100g", "fat_100g")]
            if not name or any(v is None or v < 0 for v in vals) or vals[0] > 900:
                out["skipped"].append(name or "(no name)")
                continue
            food_id = by_name.get(norm(name))
            if food_id is None:
                out["unmatched"].append(name)
                continue
            kcal, prot, carb, fat = vals
            reason = implausible_reason(Nutrients(D(kcal), D(prot), D(carb), D(fat)))
            if reason:                                # stored anyway (e.g. alcohol), but listed
                out["check"].append(f"{name}: {reason}")
            source = (row.get("source") or "chatgpt").strip().lower()
            conn.execute("UPDATE food SET kcal_100g=?, protein_100g=?, carb_100g=?, fat_100g=?, "
                         "quality='chatgpt', dataset_version=? WHERE id=?",
                         (kcal, prot, carb, fat, f"correction-{source}", food_id))
            unit = (row.get("serving_unit") or "").strip().lower()
            grams = _num(row.get("serving_g"))
            if unit and grams and grams > 0 and unit not in ("g", "gram", "grams"):
                # INDB's own portion weights came from its wrong recipes (cooking water, whole batches:
                # 1 boiled egg = 151 g, 1 plate pakora = 674 g), so the checked serving replaces them.
                conn.execute("DELETE FROM food_unit WHERE food_id = ?", (food_id,))
                conn.execute("INSERT INTO food_unit(food_id, unit_name, grams) VALUES (?,?,?)",
                             (food_id, unit, grams))
            out["updated"] += 1
    conn.commit()
    return out


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m nutrimate.corrections_import PATH/TO/dish_corrections.csv")
    conn = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    db.migrate(conn)
    r = import_corrections(conn, sys.argv[1])
    left = dict(conn.execute("SELECT quality, COUNT(*) FROM food WHERE source='indb' GROUP BY quality").fetchall())
    print(f"updated {r['updated']} INDB dishes")
    for key, label in (("skipped", "skipped (missing/impossible numbers)"), ("unmatched", "no INDB food with this name"),
                       ("check", "stored, but macros don't add up (check)")):
        if r[key]:
            print(f"{label}: {len(r[key])}")
            for x in r[key]:
                print(f"  - {x}")
    print("INDB dishes by quality:", left)
    return 0


if __name__ == "__main__":
    sys.exit(main())
