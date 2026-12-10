"""TEST-ONLY food list for development and model evals.

The numbers are approximate, hand-entered stand-ins so we can exercise food
selection, portions and arithmetic. They are NOT the authoritative IFCT/INDB/USDA
values and must never be used for real tracking. Real imports come in Phase 1b.
"""
from __future__ import annotations

import sqlite3

from . import foods

# name, aliases, kcal, protein, carb, fat, units(g per unit), note
TEST_FOODS = [
    ("Egg, whole", "egg eggs anda boiled omelette", 143, 12.6, 0.7, 9.5, {"egg": 50}, "raw/boiled"),
    ("Brown bread", "bread toast slice brown", 247, 13, 41, 3.4, {"slice": 28}, None),
    ("Coffee with milk, no sugar", "coffee", 30, 1.5, 2.5, 1.5, {"cup": 200}, None),
    ("Tea with milk and sugar", "tea chai", 55, 1.6, 8.5, 1.8, {"cup": 150}, None),
    ("Roti (wheat chapati)", "roti chapati phulka", 297, 9.8, 51.5, 7.4, {"roti": 40}, "cooked"),
    ("Rice, cooked white", "rice chawal", 130, 2.7, 28, 0.3, {"katori": 150, "cup": 160, "plate": 250}, "cooked"),
    ("Dal, cooked (toor, home style)", "dal toor lentil", 105, 6, 14, 3, {"katori": 150}, "cooked"),
    ("Paneer", "paneer cottage cheese", 265, 18, 1.2, 20, {"cube": 15}, None),
    ("Chicken curry, home style", "chicken curry", 150, 14, 4, 8.5, {"katori": 150}, "cooked"),
    ("Whey protein powder", "whey protein shake scoop", 400, 80, 8, 6, {"scoop": 30}, None),
    ("Milk, full fat", "milk doodh", 62, 3.2, 4.8, 3.3, {"glass": 250, "cup": 200}, None),
    ("Banana", "banana kela", 89, 1.1, 23, 0.3, {"banana": 118}, None),
    ("Cooking oil", "oil ghee tadka", 884, 0, 0, 100, {"tsp": 4.5, "tbsp": 13.5}, None),
    ("Idli", "idli idly", 130, 4, 26, 0.5, {"idli": 40}, "cooked"),
    ("Dosa, plain", "dosa dosai", 168, 4, 29, 3.7, {"dosa": 90}, "cooked"),
]


def seed(conn: sqlite3.Connection) -> int:
    if conn.execute("SELECT COUNT(*) FROM food").fetchone()[0]:
        return 0
    for name, aliases, kcal, p, c, f, units, note in TEST_FOODS:
        foods.add_food(conn, name=name, aliases=aliases, kcal_100g=kcal, protein_100g=p,
                       carb_100g=c, fat_100g=f, source="test", units=units, state_note=note,
                       dataset_version="test-seed")
    return len(TEST_FOODS)
