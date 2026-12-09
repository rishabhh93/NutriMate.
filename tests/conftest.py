import pytest

from nutrimate import db, foods


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


@pytest.fixture
def food_ids(conn):
    """TEST FIXTURE ONLY: made-up per-100 g values to check arithmetic, not real nutrition data."""
    ids = {}
    ids["egg"] = foods.add_food(conn, name="Egg, whole", aliases="anda eggs", source="test",
                                kcal_100g=143, protein_100g=12.6, carb_100g=0.7, fat_100g=9.5,
                                units={"egg": 50})
    ids["bread"] = foods.add_food(conn, name="Brown bread", aliases="bread toast", source="test",
                                  kcal_100g=247, protein_100g=13, carb_100g=41, fat_100g=3.4,
                                  units={"slice": 28})
    ids["coffee"] = foods.add_food(conn, name="Coffee, black", aliases="coffee", source="test",
                                   kcal_100g=1, protein_100g=0.1, carb_100g=0, fat_100g=0,
                                   units={"cup": 240})
    ids["roti"] = foods.add_food(conn, name="Roti", aliases="chapati phulka", source="test",
                                 kcal_100g=297, protein_100g=9.8, carb_100g=51.5, fat_100g=7.4,
                                 units={"roti": 40})
    ids["bad"] = foods.add_food(conn, name="Bad data", source="test",
                                kcal_100g=500, protein_100g=1, carb_100g=1, fat_100g=1)
    return ids
