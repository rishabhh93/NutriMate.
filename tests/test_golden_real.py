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


# Known gaps found by these tests (Dec 2026). Each must be fixed in its own PR; strict xfail
# turns red the moment it starts passing, so the marker gets removed with the fix.
@pytest.mark.xfail(strict=True, reason="plain boiled rice ranks below rice dishes")
def test_rice_finds_plain_boiled_rice_first(real):
    assert top(real, "rice", 1)[0].startswith("boiled rice")


@pytest.mark.xfail(strict=True, reason="hot tea ranks below iced tea")
def test_tea_finds_hot_tea_first(real):
    assert top(real, "tea", 1)[0].startswith("hot tea")


@pytest.mark.xfail(strict=True, reason="'Coffee drops' (a sweet) ranks above coffee drinks")
def test_coffee_finds_a_coffee_drink_first(real):
    assert "drops" not in top(real, "coffee", 1)[0]


@pytest.mark.xfail(strict=True, reason="no plain curd/dahi: INDB has only curd dishes, USDA yogurt has no curd alias")
def test_curd_finds_plain_curd(real):
    assert any(n.startswith(("yogurt, plain", "curd (")) or n == "curd" for n in top(real, "curd", 3))


@pytest.mark.xfail(strict=True, reason="no plain paneer in INDB or the USDA starter list")
def test_paneer_finds_plain_paneer(real):
    assert top(real, "paneer", 1)[0] in ("paneer", "paneer (cottage cheese)")
