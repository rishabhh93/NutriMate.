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
