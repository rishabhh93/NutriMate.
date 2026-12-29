from datetime import datetime, timezone

import pytest

from nutrimate import calc, foods, meals, reports
from nutrimate.foods import UnknownUnit


def approx(x, y, tol=0.011):
    return abs(x - y) <= tol


# ---- calculator -----------------------------------------------------------------------------

def test_scale_is_exact_decimal_arithmetic():
    per100 = calc.Nutrients(calc.D(143), calc.D("12.6"), calc.D("0.7"), calc.D("9.5"))
    n = calc.scale(per100, 150).rounded()          # 3 eggs of 50 g
    assert (float(n.kcal), float(n.protein_g), float(n.carb_g), float(n.fat_g)) == (214.5, 18.9, 1.05, 14.25)


def test_atwater_flags_inconsistent_data_and_passes_consistent():
    good = calc.Nutrients(calc.D(247), calc.D(13), calc.D(41), calc.D("3.4"))
    bad = calc.Nutrients(calc.D(500), calc.D(1), calc.D(1), calc.D(1))
    assert calc.atwater_warning(good) is None
    assert calc.atwater_warning(bad) is not None


# ---- units and search -----------------------------------------------------------------------

def test_unit_resolution_grams_and_portions(conn, food_ids):
    assert foods.resolve_grams(conn, food_ids["bread"], 100, "g")[1] == "db_exact"
    grams, kind, why = foods.resolve_grams(conn, food_ids["bread"], 2, "slices")
    assert float(grams) == 56 and kind == "db_portion" and "assumed" in why


def test_unknown_unit_raises_so_the_agent_can_ask(conn, food_ids):
    with pytest.raises(UnknownUnit) as e:
        foods.resolve_grams(conn, food_ids["bread"], 1, "bowl")
    assert "slice" in e.value.known


def test_search_matches_aliases(conn, food_ids):
    names = [r["name"] for r in foods.search(conn, "chapati")]
    assert names == ["Roti"]
    assert foods.search(conn, "") == []


# ---- logging, golden meal -------------------------------------------------------------------

BREAKFAST = lambda ids: [
    {"food_id": ids["egg"], "quantity": 3, "unit": "egg"},
    {"food_id": ids["bread"], "quantity": 2, "unit": "slice"},
    {"food_id": ids["coffee"], "quantity": 1, "unit": "cup"},
]


def test_breakfast_totals_match_hand_calculation(conn, food_ids):
    res = meals.log_meal(conn, items=BREAKFAST(food_ids), slot="breakfast", local_date="2026-12-01")
    t = res["totals"]
    # hand-computed from the fixture per-100 g values
    assert approx(t["kcal"], 355.22) and approx(t["protein_g"], 26.42)
    assert approx(t["carb_g"], 24.01) and approx(t["fat_g"], 16.15)
    assert not res["duplicate"]
    assert all(i["assumptions"] for i in res["items"])        # portion assumptions are recorded


def test_same_meal_twice_is_a_duplicate_not_a_second_row(conn, food_ids):
    a = meals.log_meal(conn, items=BREAKFAST(food_ids), slot="breakfast", local_date="2026-12-01")
    b = meals.log_meal(conn, items=BREAKFAST(food_ids), slot="breakfast", local_date="2026-12-01")
    assert b["duplicate"] and b["meal"]["id"] == a["meal"]["id"]
    assert conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 1


def test_bad_food_data_produces_a_warning(conn, food_ids):
    res = meals.log_meal(conn, items=[{"food_id": food_ids["bad"], "quantity": 100, "unit": "g"}],
                         local_date="2026-12-01")
    assert res["warnings"]


def test_failed_log_writes_nothing(conn, food_ids):
    with pytest.raises(UnknownUnit):
        meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 1, "unit": "egg"},
                                    {"food_id": food_ids["bread"], "quantity": 1, "unit": "bowl"}],
                       local_date="2026-12-01")
    assert conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 0


# ---- edit / delete / change log -------------------------------------------------------------

def test_edit_recalculates_and_is_audited(conn, food_ids):
    res = meals.log_meal(conn, items=BREAKFAST(food_ids), slot="breakfast", local_date="2026-12-01")
    egg_item = next(i for i in res["items"] if i["unit"] == "egg")
    out = meals.edit_meal_item(conn, egg_item["id"], quantity=2)
    assert approx(out["totals"]["kcal"], 355.22 - 71.5)              # one egg = 71.5 kcal less
    log = conn.execute("SELECT action FROM change_log WHERE entity='meal_item'").fetchall()
    assert [r["action"] for r in log] == ["update"]


def test_delete_item_and_meal(conn, food_ids):
    res = meals.log_meal(conn, items=BREAKFAST(food_ids), slot="breakfast", local_date="2026-12-01")
    meals.delete_meal_item(conn, res["items"][0]["id"])
    assert len(meals.get_meal(conn, res["meal"]["id"])["items"]) == 2
    meals.delete_meal(conn, res["meal"]["id"])
    assert conn.execute("SELECT COUNT(*) FROM meal_item").fetchone()[0] == 0
    actions = [r["action"] for r in conn.execute("SELECT action FROM change_log ORDER BY id")]
    assert actions == ["create", "delete", "delete"]    # meal created, item deleted, meal deleted


# ---- day boundary and reports ---------------------------------------------------------------

def test_day_boundary_late_snack_counts_for_previous_day():
    # 00:30 IST on 2 Dec = 19:00 UTC on 1 Dec -> still the 1 Dec "day" (day starts 04:00)
    late = datetime(2026, 12, 1, 19, 0, tzinfo=timezone.utc)
    morning = datetime(2026, 12, 2, 4, 0, tzinfo=timezone.utc)   # 09:30 IST on 2 Dec
    assert meals.local_date_for(late) == "2026-12-01"
    assert meals.local_date_for(morning) == "2026-12-02"


def test_report_totals_equal_sum_of_stored_items(conn, food_ids):
    meals.log_meal(conn, items=BREAKFAST(food_ids), slot="breakfast", local_date="2026-12-01")
    meals.log_meal(conn, items=[{"food_id": food_ids["roti"], "quantity": 3, "unit": "roti"}],
                   slot="lunch", local_date="2026-12-01")
    stored = conn.execute("SELECT SUM(kcal) FROM meal_item i JOIN meal m ON m.id=i.meal_id "
                          "WHERE m.local_date='2026-12-01'").fetchone()[0]
    t = reports.day_totals(conn, "2026-12-01")
    assert approx(t["totals"]["kcal"], stored)
    assert set(t["by_slot"]) == {"breakfast", "lunch"}
    text = reports.render_daily(conn, "2026-12-01", {"kcal": 2000, "protein_g": 100})
    assert "Not logged: snack, dinner" in text


def test_range_summary_average_and_top_day(conn, food_ids):
    for d, n in (("2026-12-01", 1), ("2026-12-02", 3)):
        meals.log_meal(conn, items=[{"food_id": food_ids["roti"], "quantity": n, "unit": "roti"}],
                       slot="lunch", local_date=d)
    s = reports.range_summary(conn, "2026-12-01", "2026-12-03")
    assert s["days_logged"] == 2 and s["highest_calorie_day"] == "2026-12-02"
    assert approx(s["average_per_logged_day"]["kcal"], (118.8 + 356.4) / 2)


def test_meal_without_a_slot_gets_one_from_the_time_of_day(conn, food_ids):
    morning = datetime(2026, 12, 1, 3, 30, tzinfo=timezone.utc)          # 09:00 IST
    evening = datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc)          # 21:30 IST
    a = meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 1, "unit": "egg"}], eaten_at_utc=morning)
    b = meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 1, "unit": "egg"}], eaten_at_utc=evening)
    assert a["meal"]["slot"] == "breakfast" and b["meal"]["slot"] == "dinner"


def test_search_handles_plural_words(conn):
    foods.add_food(conn, name="Egg, boiled", kcal_100g=155, protein_100g=12.6, carb_100g=1.1,
                   fat_100g=10.6, source="usda")
    assert foods.search(conn, "eggs")[0]["name"] == "Egg, boiled"


def _ist(hhmm):
    from datetime import timedelta
    h, m = map(int, hhmm.split(":"))
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime(2026, 12, 1, h, m, tzinfo=ist).astimezone(timezone.utc)


# Rishabh's reminder times: breakfast 09:00 (off), lunch 15:00, snack 18:00, dinner 22:00.
@pytest.mark.parametrize("hhmm,slot", [
    ("04:00", "breakfast"), ("11:59", "breakfast"), ("12:00", "lunch"), ("16:29", "lunch"),
    ("16:30", "snack"), ("19:59", "snack"), ("20:00", "dinner"), ("23:59", "dinner"),
    ("02:00", "dinner"), ("03:59", "dinner"),
])
def test_infer_slot_follows_the_users_reminder_times(conn, hhmm, slot):
    assert meals.infer_slot(conn, _ist(hhmm)) == slot


def test_slot_windows_move_when_a_reminder_time_changes(conn):
    conn.execute("UPDATE reminder_slot SET local_time = '13:00' WHERE name = 'lunch'")
    # breakfast 09:00 / lunch 13:00 -> lunch from 11:00; lunch 13:00 / snack 18:00 -> snack from 15:30
    assert meals.infer_slot(conn, _ist("11:00")) == "lunch"
    assert meals.infer_slot(conn, _ist("15:29")) == "lunch"
    assert meals.infer_slot(conn, _ist("15:30")) == "snack"


@pytest.mark.parametrize("hhmm,day", [("03:59", "2026-11-30"), ("04:00", "2026-12-01"), ("23:59", "2026-12-01")])
def test_day_starts_at_four_am_ist(hhmm, day):
    from datetime import timedelta
    h, m = map(int, hhmm.split(":"))
    ist = timezone(timedelta(hours=5, minutes=30))
    assert meals.local_date_for(datetime(2026, 12, 1, h, m, tzinfo=ist).astimezone(timezone.utc)) == day


def test_daily_summary_with_target_shows_remaining(conn, food_ids):
    conn.execute("INSERT INTO target(effective_from, kcal, protein_g, carb_g, fat_g) "
                 "VALUES ('2026-01-01', 2000, 120, 200, 60)"); conn.commit()
    meals.log_meal(conn, items=[{"food_id": food_ids["roti"], "quantity": 2, "unit": "roti"}],
                   slot="lunch", local_date="2026-12-01")
    target = dict(conn.execute("SELECT * FROM target").fetchone())
    text = reports.render_daily(conn, "2026-12-01", target)
    assert "Remaining: 1762 kcal" in text and "Not logged: snack, dinner" in text
    assert "breakfast" not in text                     # breakfast is no longer asked


def test_logged_reply_mentions_assumptions_and_warnings(conn, food_ids):
    from nutrimate import tools
    out = tools.log_meal(conn, [{"food_id": food_ids["bad"], "quantity": 100, "unit": "g"},
                                {"food_id": food_ids["egg"], "quantity": 1, "unit": "egg"}],
                         slot="snack", local_date="2026-12-01")
    text = out["reply_text"]
    assert "Snack logged:" in text and "Assumed: 1 egg = 50 g" in text and "⚠️" in text
