import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals" / "accuracy"))
import compare  # noqa: E402

PER = {"kcal": 120, "protein_g": 3, "carb_g": 25, "fat_g": 0.5}


def src(grams=200, kcal=240, name="Boiled rice (Uble chawal)", per=PER):
    return {"kcal": kcal, "grams": grams, "foods": [{"name": name, "per_100g": per}]}


def test_pct_and_bands():
    assert compare.pct(110, 100) == 10 and compare.pct(None, 100) is None and compare.pct(5, 0) is None
    assert [compare.band(p) for p in (5, -20, 40, None)] == ["within 10%", "10-25%", "over 25%", "n/a"]


def test_matching_app_has_no_causes():
    items = [{"food": "Boiled rice (Uble chawal)", "grams": 200, "kcal": 240}]
    assert compare.causes({"say": "200 g boiled rice"}, items, src(), 250) == []


def test_portion_food_and_fat_causes():
    items = [{"food": "Rice upma", "grams": 106, "kcal": 160}]
    why = compare.causes({"say": "200 g rice with 5 g butter", "fat": True}, items, src(), 250)
    assert any(w.startswith("different food") for w in why)
    assert any(w.startswith("portion") for w in why)
    assert any("butter" in w for w in why)
    assert compare.causes({"say": "x"}, [], src(), 250) == ["app logged nothing"]


def test_source_gap_and_bad_data():
    why = compare.causes({"say": "x"}, [{"food": "Boiled rice", "grams": 200, "kcal": 240}],
                         src(kcal=100, per={"kcal": 950, "protein_g": 1, "carb_g": 1, "fat_g": 1}), 250)
    assert any("more than pure fat" in w for w in why) and any("disagree" in w for w in why)
    assert compare.implausible({"kcal": 300, "protein_g": 2, "carb_g": 2, "fat_g": 2}).startswith("300")


def test_dish_list_is_valid():
    dishes = json.loads((ROOT / "evals/accuracy/dishes.json").read_text())
    assert len(dishes) >= 30 and len({d["say"] for d in dishes}) == len(dishes)
    for d in dishes:
        assert d["say"] and d["source"] and all(g > 0 for _, g in d["source"])
        assert any(u in d["say"] for u in (" g ", " ml ")), d["say"]       # grams/ml, not katori/bowl
