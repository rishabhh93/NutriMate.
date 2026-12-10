"""Import plain foods (eggs, milk, chicken breast, fruit...) from USDA FoodData Central.

USDA FoodData Central is public domain. Download the "SR Legacy" or "Foundation Foods" CSV zip
on your own computer (fdc.nal.usda.gov/download-datasets), unzip, and copy the folder to the
VPS data/ directory. Needs food.csv, food_nutrient.csv in that folder.

Importing everything floods search with ~7,000 rows, so pass --only with comma-separated words:
  python -m nutrimate.usda_import /data/usda --only "egg,milk,banana,chicken breast"
Only foods whose description contains one of the words are imported (source 'usda').
Nutrient ids: 1008 energy kcal, 1003 protein, 1005 carbohydrate, 1004 total fat (per 100 g).
"""
from __future__ import annotations

import csv
import os
import sys

from . import db, foods

NUTRIENTS = {"1008": "kcal", "1003": "protein", "1005": "carb", "1004": "fat"}


def import_usda(conn, folder: str, only: list[str]) -> dict:
    words = [w.strip().lower() for w in only if w.strip()]
    out = {"inserted": 0, "updated": 0, "skipped": 0}
    wanted = {}
    with open(os.path.join(folder, "food.csv"), newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            d = (r.get("description") or "").strip()
            if d and any(w in d.lower() for w in words):
                wanted[r["fdc_id"]] = d
    vals: dict[str, dict] = {}
    with open(os.path.join(folder, "food_nutrient.csv"), newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r["fdc_id"] in wanted and r["nutrient_id"] in NUTRIENTS:
                try:
                    vals.setdefault(r["fdc_id"], {})[NUTRIENTS[r["nutrient_id"]]] = float(r["amount"])
                except ValueError:
                    pass
    for fdc_id, name in wanted.items():
        v = vals.get(fdc_id, {})
        if len(v) < 4:
            out["skipped"] += 1
            continue
        row = conn.execute("SELECT id FROM food WHERE source='usda' AND source_ref=?", (fdc_id,)).fetchone()
        v = {k: round(x, 1) for k, x in v.items()}
        if row:
            conn.execute("""UPDATE food SET name=?, kcal_100g=?, protein_100g=?, carb_100g=?, fat_100g=?
                            WHERE id=?""", (name, v["kcal"], v["protein"], v["carb"], v["fat"], row["id"]))
            out["updated"] += 1
        else:
            foods.add_food(conn, name=name, kcal_100g=v["kcal"], protein_100g=v["protein"],
                           carb_100g=v["carb"], fat_100g=v["fat"], source="usda",
                           source_ref=fdc_id, dataset_version="usda-fdc")
            out["inserted"] += 1
    conn.commit()
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    only = args[args.index("--only") + 1].split(",") if "--only" in args else []
    if not args or not only:
        sys.exit("usage: python -m nutrimate.usda_import FOLDER --only 'egg,milk'")
    c = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    db.migrate(c)
    print(import_usda(c, args[0], only))
