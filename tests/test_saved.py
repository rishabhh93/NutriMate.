from nutrimate import saved, tools


def breakfast_items(ids):
    return [{"food_id": ids["egg"], "quantity": 3, "unit": "egg"},
            {"food_id": ids["bread"], "quantity": 2, "unit": "slice"}]


def test_ai_estimate_is_stored_once_and_always_labelled_an_estimate(conn):
    r = tools.save_food(conn, "Mom's chicken curry", 140, 12, 5, 8, basis="estimate",
                        serving_unit="katori", serving_grams=150)
    assert "food_id" in r and not r["warnings"]
    a = tools.log_meal(conn, [{"food_id": r["food_id"], "quantity": 1, "unit": "katori"}],
                       slot="lunch", local_date="2026-12-01")
    assert a["items"][0]["basis"] == "llm_estimate"
    assert "estimate" in a["items"][0]["assumption"]
    assert a["totals"]["kcal"] == 210.0                         # 150 g x 140 / 100, same every time
    b = tools.log_meal(conn, [{"food_id": r["food_id"], "quantity": 1, "unit": "katori"}],
                       slot="dinner", local_date="2026-12-01")
    assert b["totals"] == a["totals"]


def test_label_and_recipe_foods_get_their_own_basis(conn):
    lab = tools.save_food(conn, "Protein bar", 380, 30, 35, 12, basis="label", serving_unit="bar", serving_grams=60)
    rec = tools.save_food(conn, "My dal", 110, 6, 15, 3, basis="recipe", serving_unit="katori", serving_grams=150)
    assert tools.log_meal(conn, [{"food_id": lab["food_id"], "quantity": 1, "unit": "bar"}],
                          local_date="2026-12-01")["items"][0]["basis"] == "label"
    assert tools.log_meal(conn, [{"food_id": rec["food_id"], "quantity": 1, "unit": "katori"}],
                          local_date="2026-12-01")["items"][0]["basis"] == "recipe"


def test_impossible_food_values_are_rejected_not_stored(conn):
    assert "error" in tools.save_food(conn, "Magic", 1200, 1, 1, 1)
    assert "error" in tools.save_food(conn, "Negative", 100, -1, 1, 1)
    assert "error" in tools.save_food(conn, "Whatever", 100, 1, 1, 1, basis="guess")
    assert conn.execute("SELECT COUNT(*) FROM food WHERE name IN ('Magic','Negative','Whatever')").fetchone()[0] == 0


def test_inconsistent_macros_are_saved_but_warned(conn):
    r = tools.save_food(conn, "Odd", 500, 1, 1, 1)
    assert r["warnings"]


def test_saved_meal_is_not_logged_until_asked(conn, food_ids):
    tools.save_meal(conn, "usual breakfast", breakfast_items(food_ids), aliases="my breakfast, regular breakfast")
    assert conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 0
    out = tools.log_saved_meal(conn, "my breakfast", slot="breakfast", local_date="2026-12-01")
    assert out["saved_meal"] == "usual breakfast"
    assert round(out["totals"]["kcal"], 2) == 352.82           # 3 eggs 214.5 + 2 slices 138.32


def test_saved_meal_scale_and_duplicate_protection(conn, food_ids):
    tools.save_meal(conn, "usual breakfast", breakfast_items(food_ids))
    half = tools.log_saved_meal(conn, "usual breakfast", slot="breakfast", scale=0.5, local_date="2026-12-01")
    assert round(half["totals"]["kcal"], 1) == 176.4
    again = tools.log_saved_meal(conn, "usual breakfast", slot="breakfast", scale=0.5, local_date="2026-12-01")
    assert again["duplicate"] and conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 1


def test_unknown_and_ambiguous_names_return_options(conn, food_ids):
    tools.save_meal(conn, "usual breakfast", breakfast_items(food_ids))
    tools.save_meal(conn, "light breakfast", [{"food_id": food_ids["bread"], "quantity": 1, "unit": "slice"}])
    miss = tools.log_saved_meal(conn, "dinner", local_date="2026-12-01")
    assert "error" in miss and "usual breakfast" in miss["saved_meals"]
    amb = tools.log_saved_meal(conn, "breakfast", local_date="2026-12-01")
    assert "error" in amb and set(amb["options"]) == {"usual breakfast", "light breakfast"}


def test_saving_a_meal_with_a_bad_unit_or_duplicate_name_fails_cleanly(conn, food_ids):
    assert "error" in tools.save_meal(conn, "bad", [{"food_id": food_ids["egg"], "quantity": 1, "unit": "bowl"}])
    assert "error" in tools.save_meal(conn, "empty", [])
    tools.save_meal(conn, "x", breakfast_items(food_ids))
    assert "error" in tools.save_meal(conn, "X", breakfast_items(food_ids))      # name is case-insensitive unique
    assert [m["name"] for m in tools.list_saved_meals(conn)["saved_meals"]] == ["x"]
