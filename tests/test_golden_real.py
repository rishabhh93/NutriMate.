"""Golden meals against the REAL food data (INDB + USDA). Skipped unless the data is available.

  NUTRIMATE_REAL_DATA=/path/to/folder  (containing INDB.xlsx and a usda/ folder with food.csv etc.)
The data is never in git; these tests catch a bad import or a search-ranking regression.
"""
import os
from pathlib import Path

import pytest

from nutrimate import db, foods, indb_import, meals, usda_import

ROOT = os.environ.get("NUTRIMATE_REAL_DATA")
pytestmark = pytest.mark.skipif(
    not ROOT or not (Path(ROOT) / "INDB.xlsx").exists() or not (Path(ROOT) / "usda" / "food.csv").exists(),
    reason="set NUTRIMATE_REAL_DATA to a folder with INDB.xlsx and usda/")


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    conn = db.connect(tmp_path_factory.mktemp("real") / "n.db")
    db.migrate(conn)
    indb_import.import_indb(conn, str(Path(ROOT) / "INDB.xlsx"))
    usda_import.import_usda(conn, str(Path(ROOT) / "usda"), usda_import.STARTER_FOODS)
    return conn


def top(conn, query, n=3):
    return [r["name"].strip().lower() for r in foods.search(conn, query, n)]


@pytest.mark.parametrize("query", ["egg", "eggs"])
def test_egg_search_finds_the_plain_usda_eggs(real, query):
    assert all(n.startswith("egg, ") for n in top(real, query, 3)), top(real, query, 3)


@pytest.mark.parametrize("query,expected", [
    ("milk", "milk, whole"),
    ("banana", "bananas, raw"),
    ("chicken breast", "chicken, broilers or fryers, breast"),
    ("chicken curry", "chicken curry"),
])
def test_search_puts_the_obvious_food_first(real, query, expected):
    assert top(real, query, 1)[0].startswith(expected)


def test_roti_is_in_the_top_three(real):
    assert any("chapati/roti" in n for n in top(real, "roti", 3))


def _kcal(conn, query, quantity, unit_prefix):
    hits = foods.search(conn, query, 8)
    pick = {"egg": "egg, whole, cooked, hard-boiled", "roti": "chapati/roti"}.get(query)
    hit = next((h for h in hits if pick and h["name"].strip().lower().startswith(pick)), hits[0])
    unit = next((u for u in hit["units"] if u.lower().startswith(unit_prefix)), None) \
        if unit_prefix != "g" else "g"
    assert unit, f"no {unit_prefix!r} portion for {hit['name']}: {list(hit['units'])}"
    r = meals.log_meal(conn, items=[{"food_id": hit["id"], "quantity": quantity, "unit": unit}],
                       slot="lunch", local_date="2030-01-01")
    return r["totals"]["kcal"]


@pytest.mark.parametrize("query,qty,unit,expected_kcal", [
    ("egg", 100, "g", 155),            # USDA: hard-boiled egg 155 kcal / 100 g
    ("banana", 1, "medium", 105),      # 118 g x 89 kcal / 100 g
    ("milk", 1, "cup", 149),           # 244 g x 61 kcal / 100 g
    ("chicken breast", 100, "g", 165), # USDA: roasted breast 165 kcal / 100 g
    ("roti", 1, "chapati", 73),        # INDB: 36 g x 202 kcal / 100 g
])
def test_golden_kcal_within_two_percent(real, query, qty, unit, expected_kcal):
    # each case logs on its own day so the duplicate guard never interferes
    real.execute("DELETE FROM meal_item"); real.execute("DELETE FROM meal"); real.commit()
    assert _kcal(real, query, qty, unit) == pytest.approx(expected_kcal, rel=0.02)


def test_usda_starter_list_imports_every_term_and_nothing_else(real):
    names = [r[0].lower() for r in real.execute("SELECT name FROM food WHERE source='usda'")]
    for term in usda_import.STARTER_FOODS:
        assert any(n.startswith(term) for n in names), f"starter term matched nothing: {term}"
    assert len(names) < 40                                  # the 3,813-row accident cannot recur


@pytest.mark.parametrize("query,expected", [
    ("rotis", "chapati/roti"), ("anda", "boiled egg"), ("chawal", "boiled rice"), ("poha", "poha"),
    ("idli", "idli"), ("chai", "hot tea"), ("bananas", "bananas, raw"), ("oats", "cereals, oats"),
])
def test_everyday_words_find_the_plain_food_in_the_top_three(real, query, expected):
    assert any(n.startswith(expected) for n in top(real, query, 3)), top(real, query, 3)


# Gaps found by these tests (Dec 2026), fixed with foods.STAPLES.
def test_rice_finds_own_estimate_or_plain_boiled_rice_first(real):
    names = top(real, "rice", 2)
    assert names[0].startswith(("boiled rice", "cooked rice")) and any(n.startswith("boiled rice") for n in names)


def test_chawal_finds_plain_boiled_rice_first(real):
    assert top(real, "chawal", 1)[0].startswith("boiled rice")


def test_tea_finds_hot_tea_first(real):
    assert top(real, "tea", 1)[0].startswith("hot tea")
    assert top(real, "chai", 1)[0].startswith("hot tea")


def test_coffee_finds_milk_coffee_first(real):
    assert top(real, "coffee", 1)[0] == "instant coffee"


def test_curd_and_dahi_find_plain_yogurt(real):
    for q in ("curd", "dahi"):
        assert top(real, q, 1)[0] == "yogurt, plain, whole milk", q


def test_paneer_finds_plain_paneer(real):
    if not real.execute("SELECT 1 FROM food WHERE lower(name) IN ('paneer', 'paneer (100 g)')").fetchone():
        pytest.skip("no plain paneer row (add it to my_estimates.csv)")
    assert top(real, "paneer", 1)[0] in ("paneer", "paneer (100 g)")


CORRECTIONS = Path(ROOT or ".") / "dish_corrections.csv"


@pytest.mark.skipif(not CORRECTIONS.exists(), reason="no dish_corrections.csv in NUTRIMATE_REAL_DATA")
def test_every_indb_dish_is_corrected_and_logs_the_new_numbers(tmp_path):
    import csv

    from nutrimate import corrections_import, tools
    conn = db.connect(tmp_path / "c.db")
    db.migrate(conn)
    indb_import.import_indb(conn, str(Path(ROOT) / "INDB.xlsx"))
    r = corrections_import.import_corrections(conn, str(CORRECTIONS))
    assert not r["unmatched"] and not r["skipped"]
    left = conn.execute("SELECT COUNT(*) FROM food WHERE source='indb' AND quality IS NOT 'chatgpt'").fetchone()[0]
    assert left == 0
    want = {corrections_import.norm(row["indb_name"]): float(row["kcal_100g"])
            for row in csv.DictReader(open(CORRECTIONS, encoding="utf-8-sig"))}
    for query in ("masala vada", "urad dal", "samosa"):
        hit = next(h for h in foods.search(conn, query) if h["source"] == "indb")
        out = tools.log_meal(conn, [{"food_id": hit["id"], "quantity": 200, "unit": "g"}],
                             slot="snack", local_date="2000-01-01")
        assert out["totals"]["kcal"] == pytest.approx(2 * want[corrections_import.norm(hit["name"])], abs=1)
        assert out["warnings"] == []
