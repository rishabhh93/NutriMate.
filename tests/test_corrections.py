"""Replacing INDB dish numbers with checked corrections. Made-up numbers only: no real data."""
import csv

import pytest

from nutrimate import corrections_import, db, foods, indb_import, reports, tools
from nutrimate.calc import D, Nutrients, implausible_reason
from test_indb_import import make_xlsx

HEADER = ["indb_name", "kcal_100g", "protein_100g", "carb_100g", "fat_100g", "serving_unit", "serving_g", "source"]


def write_csv(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        w.writerows(rows)


@pytest.fixture
def xlsx(tmp_path):
    path = tmp_path / "indb.xlsx"
    make_xlsx(path)          # Hot tea (Garam Chai) 16 kcal, Instant coffee 23 kcal
    return str(path)


@pytest.fixture
def conn(tmp_path, xlsx):
    c = db.connect(tmp_path / "n.db")
    db.migrate(c)
    indb_import.import_indb(c, xlsx)
    return c


def quality(conn, name):
    return conn.execute("SELECT quality FROM food WHERE name = ?", (name,)).fetchone()[0]


def test_implausible_rule():
    assert implausible_reason(Nutrients(D(300), D(2), D(2), D(2)))
    assert implausible_reason(Nutrients(D(950), D(0), D(0), D(100)))
    assert implausible_reason(Nutrients(D(100), D(5), D(10), D(4.4))) is None
    assert implausible_reason(Nutrients(D(5), D(0), D(0), D(0))) is None   # tiny values: rounding


def test_indb_rows_start_unverified(conn):
    assert quality(conn, "Hot tea (Garam Chai)") == "unverified"


def test_import_replaces_numbers_and_adds_the_serving(conn, tmp_path):
    p = tmp_path / "c.csv"
    write_csv(p, [["Hot\xa0tea  (garam chai)", 40, 1.5, 6, 1.1, "cup", 150, "chatgpt"],   # odd spaces/case
                  ["Not in INDB", 100, 5, 10, 4.4, "bowl", 200, "chatgpt"],
                  ["Instant coffee", "", 1, 1, 1, "cup", 150, "chatgpt"]])               # missing kcal
    r = corrections_import.import_corrections(conn, str(p))
    assert r["updated"] == 1 and r["unmatched"] == ["Not in INDB"] and r["skipped"] == ["Instant coffee"]
    row = conn.execute("SELECT * FROM food WHERE name='Hot tea (Garam Chai)'").fetchone()
    assert (row["kcal_100g"], row["protein_100g"], row["carb_100g"], row["fat_100g"]) == (40, 1.5, 6, 1.1)
    assert row["quality"] == "chatgpt"
    assert foods.units_for(conn, row["id"]) == {"cup": 150}     # INDB's "tea cup" (212.5 g) is gone
    assert quality(conn, "Instant coffee") == "unverified"
    again = corrections_import.import_corrections(conn, str(p))
    assert again["updated"] == 1
    assert conn.execute("SELECT kcal_100g FROM food WHERE name='Hot tea (Garam Chai)'").fetchone()[0] == 40


def test_reimporting_indb_keeps_corrections(conn, tmp_path, xlsx):
    p = tmp_path / "c.csv"
    write_csv(p, [["Hot tea (Garam Chai)", 40, 1.5, 6, 1.1, "cup", 150, "chatgpt"]])
    corrections_import.import_corrections(conn, str(p))
    r = indb_import.import_indb(conn, xlsx)
    assert r["kept_corrected"] == 1 and r["updated"] == 1
    row = conn.execute("SELECT kcal_100g, quality FROM food WHERE name='Hot tea (Garam Chai)'").fetchone()
    assert tuple(row) == (40, "chatgpt")


def test_search_puts_checked_dishes_first(conn, tmp_path):
    for name, kcal in (("Masala tea unchecked", 30), ("Masala tea checked", 60)):
        conn.execute("INSERT INTO food(source, name, aliases, kcal_100g, protein_100g, carb_100g, fat_100g, quality) "
                     "VALUES ('indb', ?, '', ?, 1, ?, 1, ?)",
                     (name, kcal, (kcal - 13) / 4, "unverified" if kcal == 30 else "chatgpt"))
    conn.commit()
    names = [h["name"] for h in foods.search(conn, "masala tea")]
    assert names.index("Masala tea checked") < names.index("Masala tea unchecked")
    assert foods.search(conn, "masala tea")[0]["quality"] == "chatgpt"


def logged_reply(conn, name):
    fid = conn.execute("SELECT id FROM food WHERE name = ?", (name,)).fetchone()[0]
    r = tools.log_meal(conn, [{"food_id": fid, "quantity": 100, "unit": "g"}], slot="snack",
                       local_date="2026-12-29")
    return r, reports.render_logged(r)


def test_reply_warns_about_unchecked_numbers(conn):
    r, text = logged_reply(conn, "Instant coffee")
    assert r["warnings"] == ["Instant coffee: unverified number"]
    assert "⚠️ Instant coffee: unverified number" in text


def test_reply_warns_about_impossible_numbers(conn):
    conn.execute("UPDATE food SET kcal_100g=300, protein_100g=2, carb_100g=2, fat_100g=2, quality='implausible' "
                 "WHERE name='Instant coffee'")
    _, text = logged_reply(conn, "Instant coffee")
    assert "⚠️ Instant coffee: this number looks wrong in the source data" in text


def test_reply_for_a_corrected_dish_has_no_warning(conn, tmp_path):
    p = tmp_path / "c.csv"
    write_csv(p, [["Instant coffee", 40, 1.5, 6, 1.1, "cup", 150, "chatgpt"]])
    corrections_import.import_corrections(conn, str(p))
    r, text = logged_reply(conn, "Instant coffee")
    assert r["warnings"] == [] and "⚠️" not in text and r["totals"]["kcal"] == 40
