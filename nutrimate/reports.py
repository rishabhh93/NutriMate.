"""Totals and summaries. Pure SUM queries over stored records; text is templated, not LLM-written."""
from __future__ import annotations

import os

import sqlite3
from datetime import date, timedelta


def day_totals(conn: sqlite3.Connection, local_date: str) -> dict:
    rows = conn.execute(
        """SELECT m.id AS meal_id, m.slot, i.kcal, i.protein_g, i.carb_g, i.fat_g, i.source_kind
           FROM meal m JOIN meal_item i ON i.meal_id = m.id
           WHERE m.local_date = ? AND m.status = 'logged'""",
        (local_date,),
    ).fetchall()
    total = {"kcal": 0.0, "protein_g": 0.0, "carb_g": 0.0, "fat_g": 0.0}
    by_slot: dict[str, dict] = {}
    estimated_kcal = 0.0
    for r in rows:
        slot = r["slot"] or "other"
        s = by_slot.setdefault(slot, {"kcal": 0.0, "protein_g": 0.0, "carb_g": 0.0, "fat_g": 0.0})
        for k in total:
            total[k] += r[k]
            s[k] += r[k]
        if r["source_kind"] in ("llm_estimate", "db_portion"):
            estimated_kcal += r["kcal"]
    rnd = lambda d: {k: round(v, 2) for k, v in d.items()}
    skipped = [r["slot"] for r in conn.execute(
        "SELECT slot FROM meal WHERE local_date = ? AND status = 'skipped'", (local_date,))]
    return {
        "local_date": local_date, "totals": rnd(total),
        "by_slot": {k: rnd(v) for k, v in by_slot.items()},
        "estimated_kcal_share": round(estimated_kcal / total["kcal"], 2) if total["kcal"] else 0.0,
        "skipped_slots": skipped,
    }


def range_summary(conn: sqlite3.Connection, start: str, end: str) -> dict:
    """Per-day totals plus averages over days that have any logged food (inclusive range)."""
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    days = []
    d = d0
    while d <= d1:
        t = day_totals(conn, d.isoformat())
        if t["totals"]["kcal"] > 0:
            days.append(t)
        d += timedelta(days=1)
    n = len(days)
    avg = {k: round(sum(x["totals"][k] for x in days) / n, 2) for k in
           ("kcal", "protein_g", "carb_g", "fat_g")} if n else None
    top = max(days, key=lambda x: x["totals"]["kcal"])["local_date"] if n else None
    return {"start": start, "end": end, "days_logged": n, "days": days,
            "average_per_logged_day": avg, "highest_calorie_day": top}


NAME = os.environ.get("NUTRIMATE_NAME", "Rishabh")


def render_daily(conn: sqlite3.Connection, local_date: str, target: dict | None = None) -> str:
    t = day_totals(conn, local_date)
    tot = t["totals"]
    lines = [f"📊 Your day, {NAME} ({local_date})",
             f"🔥 Total: {tot['kcal']:.0f} kcal · P {tot['protein_g']:.0f} g · "
             f"C {tot['carb_g']:.0f} g · F {tot['fat_g']:.0f} g"]
    for slot, v in t["by_slot"].items():
        lines.append(f"- {slot}: {v['kcal']:.0f} kcal")
    if target:
        lines.append(f"Remaining: {target['kcal'] - tot['kcal']:.0f} kcal · "
                     f"protein {target['protein_g'] - tot['protein_g']:.0f} g")
    asked = [r[0] for r in conn.execute(
        "SELECT name FROM reminder_slot WHERE enabled = 1 AND name != 'summary' ORDER BY local_time")]
    missing = [s for s in asked if s not in t["by_slot"] and s not in t["skipped_slots"]]
    if missing:
        lines.append("Not logged: " + ", ".join(missing) + " (the mystery meals 🤷)")
    if t["estimated_kcal_share"]:
        lines.append(f"Heads up: {round(t['estimated_kcal_share'] * 100)}% of these calories are estimates or assumed portions, so think of it as a close guess, not an exact count.")
    return "\n".join(lines)
