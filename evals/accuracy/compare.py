"""Pure helpers for the accuracy report (no network, no database): tested in CI."""
from __future__ import annotations

from statistics import median

FAT_WORDS = ("butter", "oil", "ghee")


def pct(a: float | None, b: float | None) -> float | None:
    """How far a is from b, in % of b."""
    if a is None or not b:
        return None
    return (a - b) / b * 100


def implausible(per100: dict) -> str | None:
    """Source values that cannot be right: more kcal than pure fat, or kcal far from 4P+4C+9F."""
    k = per100["kcal"]
    if k > 900:
        return f"{k:.0f} kcal/100 g is more than pure fat"
    expected = 4 * per100["protein_g"] + 4 * per100["carb_g"] + 9 * per100["fat_g"]
    if k >= 20 and abs(expected - k) > 0.25 * k:
        return f"{k:.0f} kcal/100 g but macros give {expected:.0f}"
    return None


def causes(dish: dict, app_items: list[dict], source: dict, gpt_kcal: float | None) -> list[str]:
    """Why the app's number differs. app_items: [{food, grams, kcal}];
    source: {kcal, grams, foods: [{name, per_100g}]}."""
    out = []
    names = " | ".join(i["food"].lower() for i in app_items)
    if not app_items:
        return ["app logged nothing"]
    missing = [f["name"] for f in source["foods"] if f["name"].lower().split(" (")[0].split(",")[0] not in names]
    if missing:
        out.append("different food: app used " + ", ".join(i["food"] for i in app_items))
    app_g = sum(i["grams"] for i in app_items)
    if source["grams"] and abs(app_g - source["grams"]) > 0.15 * source["grams"]:
        out.append(f"portion: app {app_g:.0f} g vs stated {source['grams']:.0f} g")
    if dish.get("fat") and not any(w in names for w in FAT_WORDS):
        if any(w in dish["say"].lower() for w in FAT_WORDS):
            out.append("butter/oil the user named was not added")
    for f in source["foods"]:
        bad = implausible(f["per_100g"])
        if bad:
            out.append(f"bad source data ({f['name']}: {bad})")
    gap = pct(source["kcal"], gpt_kcal)
    if gap is not None and abs(gap) > 25:
        out.append(f"source and ChatGPT disagree by {gap:+.0f}%")
    return out


def band(p: float | None) -> str:
    if p is None:
        return "n/a"
    p = abs(p)
    return "within 10%" if p <= 10 else ("10-25%" if p <= 25 else "over 25%")


def summary(rows: list[dict], key: str) -> str:
    vals = [r[key] for r in rows if r.get(key) is not None]
    if not vals:
        return f"{key}: no data"
    bands = {b: sum(band(v) == b for v in vals) for b in ("within 10%", "10-25%", "over 25%")}
    return (f"{key}: median |gap| {median(abs(v) for v in vals):.0f}%, "
            + ", ".join(f"{n} {b}" for b, n in bands.items()))
