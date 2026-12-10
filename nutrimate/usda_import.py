"""Import plain foods (eggs, milk, chicken breast, fruit...) from USDA FoodData Central.

USDA FoodData Central is public domain. Download the "SR Legacy" or "Foundation Foods" CSV zip
on your own computer (fdc.nal.usda.gov/download-datasets), unzip, and copy the folder to the
VPS data/ directory. Needs food.csv, food_nutrient.csv in that folder; food_portion.csv and measure_unit.csv (if
present) supply portion sizes such as 'large' egg = 50 g.

Use --starter for a ready-made list of common plain foods. Importing everything floods search with ~7,000 rows, so pass --only with comma-separated words:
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


# Plain foods most people log, as exact (comma-containing) USDA description starts.
STARTER_FOODS = [
    "egg, whole, cooked, hard-boiled", "egg, whole, cooked, scrambled", "egg, whole, cooked, fried",
    "egg, white, raw, fresh",  # SR Legacy has no cooked egg white; per-100 g values are close
    "milk, whole, 3.25", "milk, lowfat, fluid, 1%", "bananas, raw",
    "chicken, broilers or fryers, breast, meat only, cooked, roasted",
    "chicken, broiler or fryers, breast, skinless, boneless, meat only, raw", "apples, raw, with skin",
    "oranges, raw, all commercial varieties", "oil, olive, salad or cooking", "butter, salted",
    "yogurt, plain, whole milk", "cheese, cottage, lowfat, 2% milkfat", "nuts, almonds,",
    "peanut butter, smooth style, with salt",
    "cereals, oats, regular and quick, not fortified, dry",
]


def _alias(name: str) -> str:
    """'Bananas, raw' -> 'banana', so a plain search for the main word ranks it first."""
    head = name.split(",")[0].strip().lower()
    return head[:-1] if head.endswith("s") and not head.endswith("ss") else head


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
    units: dict[str, dict[str, float]] = {}
    pdir = os.path.join(folder, "food_portion.csv")
    if os.path.exists(pdir):
        mnames = {}
        mp = os.path.join(folder, "measure_unit.csv")
        if os.path.exists(mp):
            with open(mp, newline="", encoding="utf-8-sig") as fh:
                mnames = {r["id"]: r["name"] for r in csv.DictReader(fh)}
        with open(pdir, newline="", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r["fdc_id"] not in wanted:
                    continue
                try:
                    g = float(r["gram_weight"]) / (float(r["amount"]) or 1.0)
                except (ValueError, ZeroDivisionError):
                    continue
                label = (r.get("modifier") or r.get("portion_description")
                         or mnames.get(r.get("measure_unit_id"), "")).strip().lower()
                if label and label != "undetermined" and g > 0:
                    units.setdefault(r["fdc_id"], {}).setdefault(label, round(g, 1))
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
            for u, g in units.get(fdc_id, {}).items():
                conn.execute(
                    """INSERT INTO food_unit(food_id, unit_name, grams) VALUES (?,?,?)
                       ON CONFLICT(food_id, unit_name) DO UPDATE SET grams=excluded.grams""",
                    (row["id"], u, g))
            out["updated"] += 1
        else:
            foods.add_food(conn, name=name, kcal_100g=v["kcal"], protein_100g=v["protein"],
                           carb_100g=v["carb"], fat_100g=v["fat"], source="usda",
                           source_ref=fdc_id, dataset_version="usda-fdc", aliases=_alias(name),
                           units=units.get(fdc_id))
            out["inserted"] += 1
    conn.commit()
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--starter" in args:
        only = STARTER_FOODS
    else:
        only = args[args.index("--only") + 1].split(",") if "--only" in args else []
    if not args or not only:
        sys.exit("usage: python -m nutrimate.usda_import FOLDER (--starter | --only 'egg,milk')")
    c = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    db.migrate(c)
    print(import_usda(c, args[0], only))
