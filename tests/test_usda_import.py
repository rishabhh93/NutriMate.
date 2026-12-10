from nutrimate import foods, usda_import


def test_usda_import_filters_and_is_idempotent(conn, tmp_path):
    (tmp_path / "food.csv").write_text(
        "fdc_id,data_type,description\n1,sr_legacy,\"Egg, whole, cooked, hard-boiled\"\n2,sr_legacy,Kale\n3,sr_legacy,Egg broken\n")
    (tmp_path / "food_nutrient.csv").write_text(
        "fdc_id,nutrient_id,amount\n1,1008,155\n1,1003,12.6\n1,1005,1.1\n1,1004,10.6\n2,1008,35\n3,1008,10\n")
    r = usda_import.import_usda(conn, str(tmp_path), ["egg"])
    assert r == {"inserted": 1, "updated": 0, "skipped": 1}
    assert usda_import.import_usda(conn, str(tmp_path), ["egg"])["updated"] == 1
    hit = foods.search(conn, "egg")[0]
    assert hit["source"] == "usda" and hit["per_100g"]["kcal"] == 155.0
