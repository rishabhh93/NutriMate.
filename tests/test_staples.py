"""foods.STAPLES: a plain word finds the plain food before dishes. Made-up numbers, test only."""
from nutrimate import foods


def _add(conn, name, source="indb", aliases=""):
    return foods.add_food(conn, name=name, source=source, aliases=aliases,
                          kcal_100g=100, protein_100g=5, carb_100g=10, fat_100g=4)


def names(conn, q, n=5):
    return [r["name"] for r in foods.search(conn, q, n)]


def test_staple_ranks_above_dishes(conn):
    _add(conn, "Iced tea"); _add(conn, "Kashmiri tea (Kehwa)"); _add(conn, "Hot tea (Garam Chai)")
    assert names(conn, "tea")[0] == "Hot tea (Garam Chai)"
    assert names(conn, "chai")[0] == "Hot tea (Garam Chai)"


def test_own_estimate_stays_above_the_staple(conn):
    _add(conn, "Rice upma"); _add(conn, "Boiled rice (Uble chawal)")
    _add(conn, "Cooked rice (3 katori)", source="chatgpt_est", aliases="rice")
    assert names(conn, "rice")[:2] == ["Cooked rice (3 katori)", "Boiled rice (Uble chawal)"]


def test_staple_found_even_when_the_word_is_not_in_its_name(conn):
    _add(conn, "Curd dip"); _add(conn, "Yogurt, plain, whole milk", source="usda")
    assert names(conn, "curd")[0] == "Yogurt, plain, whole milk"
    assert names(conn, "dahi") == ["Yogurt, plain, whole milk"]       # no dish has "dahi"


def test_missing_staple_and_other_words_are_unchanged(conn):
    _add(conn, "Coffee drops")
    assert names(conn, "coffee") == ["Coffee drops"]                    # no instant coffee row: no crash
    _add(conn, "Egg, whole")
    assert names(conn, "eggs") == ["Egg, whole"]
