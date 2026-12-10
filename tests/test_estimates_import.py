from nutrimate import estimates_import, foods, meals


def _csv(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("name,grams,kcal,protein_g,carb_g,fat_g\n"
                 "Chicken breast cooked,250,300,60,0,6\n"
                 "Mystery bar,,200,,,\n")
    return str(p)


def test_import_idempotent_and_scaled(conn, tmp_path):
    path = _csv(tmp_path)
    assert estimates_import.import_estimates(conn, path) == {"inserted": 1, "updated": 0, "skipped": 1}
    assert estimates_import.import_estimates(conn, path) == {"inserted": 0, "updated": 1, "skipped": 1}
    hit = foods.search(conn, "chicken breast")[0]
    assert hit["source"] == "chatgpt_est" and hit["per_100g"]["kcal"] == 120.0
    res = meals.log_meal(conn, items=[{"food_id": hit["id"], "quantity": 100, "unit": "g"}])
    it = res["items"][0]
    assert it["kcal"] == 120.0 and it["source_kind"] == "llm_estimate"
    assert "estimated" in it["assumptions"]


def test_count_in_name_becomes_a_unit(conn, tmp_path):
    from nutrimate import estimates_import, foods, meals
    from nutrimate.estimates_import import count_units
    assert count_units("Egg whole boiled (2 eggs)", 100) == {"egg": 50.0}
    assert count_units("Roti (1.5)", 54) == {"roti": 36.0}
    assert count_units("Bread (5 slices)", 150) == {"slice": 30.0}
    assert count_units("Shake (250 ml)", 250) == {} and count_units("Burrito", 249) == {}
    p = tmp_path / "e.csv"
    p.write_text("name,grams,kcal,protein_g,carb_g,fat_g\nEgg whole boiled (2 eggs),100,144,13,1,10\n")
    estimates_import.import_estimates(conn, str(p))
    estimates_import.import_estimates(conn, str(p))                 # re-import keeps both units
    fid = conn.execute("SELECT id FROM food WHERE source='chatgpt_est'").fetchone()[0]
    assert foods.units_for(conn, fid) == {"serving": 100, "egg": 50}
    r = meals.log_meal(conn, items=[{"food_id": fid, "quantity": 2, "unit": "egg"}], slot="snack",
                       local_date="2025-01-01")
    assert r["totals"]["kcal"] == 144                                # 2 eggs, not 2 x (2 eggs)
