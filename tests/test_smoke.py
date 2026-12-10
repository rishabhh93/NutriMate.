from nutrimate import db, foods, smoke


def test_smoke_passes_on_a_healthy_database(tmp_path):
    p = tmp_path / "n.db"
    c = db.connect(p); db.migrate(c)
    for src in ("indb", "usda", "chatgpt_est"):
        foods.add_food(c, name=f"Egg ({src})", kcal_100g=155, protein_100g=12.6, carb_100g=1.1,
                       fat_100g=10.6, source=src)
    c.commit(); c.close()
    results = smoke.run(str(p))
    assert all(ok for ok, _ in results), [m for ok, m in results if not ok]
    c = db.connect(p)
    assert c.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 0      # live DB untouched


def test_smoke_flags_demo_foods_and_missing_data(tmp_path):
    p = tmp_path / "n.db"
    c = db.connect(p); db.migrate(c)
    foods.add_food(c, name="Egg", kcal_100g=143, protein_100g=12.6, carb_100g=0.7, fat_100g=9.5, source="test")
    c.commit(); c.close()
    failed = [m for ok, m in smoke.run(str(p)) if not ok]
    assert any("demo foods" in m for m in failed) and any("indb" in m for m in failed)
