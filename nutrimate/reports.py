"""Totals and summaries. Pure SUM queries over stored records; text is templated, not LLM-written."""
from __future__ import annotations

import os
import re

import sqlite3
from datetime import date, timedelta

from . import foods


def day_totals(conn: sqlite3.Connection, local_date: str) -> dict:
    rows = conn.execute(
        """SELECT m.id AS meal_id, m.slot, i.kcal, i.protein_g, i.carb_g, i.fat_g, i.assumptions
           FROM meal m JOIN meal_item i ON i.meal_id = m.id
           WHERE m.local_date = ? AND m.status = 'logged'""",
        (local_date,),
    ).fetchall()
    total = {"kcal": 0.0, "protein_g": 0.0, "carb_g": 0.0, "fat_g": 0.0}
    by_slot: dict[str, dict] = {}
    assumed_kcal = 0.0  # calories whose amount was guessed from a unit (piece, bowl), not given in grams
    for r in rows:
        slot = r["slot"] or "other"
        s = by_slot.setdefault(slot, {"kcal": 0.0, "protein_g": 0.0, "carb_g": 0.0, "fat_g": 0.0})
        for k in total:
            total[k] += r[k]
            s[k] += r[k]
        if foods.ASSUMED_MARK in (r["assumptions"] or ""):
            assumed_kcal += r["kcal"]
    rnd = lambda d: {k: round(v, 2) for k, v in d.items()}
    skipped = [r["slot"] for r in conn.execute(
        "SELECT slot FROM meal WHERE local_date = ? AND status = 'skipped'", (local_date,))]
    return {
        "local_date": local_date, "totals": rnd(total),
        "by_slot": {k: rnd(v) for k, v in by_slot.items()},
        "assumed_kcal_share": round(assumed_kcal / total["kcal"], 2) if total["kcal"] else 0.0,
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
    if t["assumed_kcal_share"]:
        lines.append(f"Heads up: {round(t['assumed_kcal_share'] * 100)}% of today's calories use assumed portions "
                     "(piece/bowl sizes). Send grams next time for an exact count.")
    return "\n".join(lines)


_OPENERS = [
    f"Nice one, {NAME} 🔥",
    f"Logged! Your future self says thanks, {NAME} 😄",
    f"Got it, {NAME}. Food diary updated 📒",
    f"Yum. Filed away, {NAME} 😋",
]


def _clean_name(name: str) -> str:
    return re.sub(r"\s*\(Includes[^)]*\)", "", name or "").strip()


def render_logged(payload: dict) -> str:
    """The friendly reply for a logged meal, written by code so the numbers and wording are fixed."""
    slot = (payload.get("slot") or "meal").capitalize()
    if payload.get("duplicate"):
        return f"Already have that one in your {slot.lower()}, {NAME} 👍 Nothing new saved."
    t = payload["totals"]
    lines = [_OPENERS[payload["meal_id"] % len(_OPENERS)],
             f"{slot} logged: {t['kcal']:.0f} kcal · P {t['protein_g']:.0f} g · "
             f"C {t['carb_g']:.0f} g · F {t['fat_g']:.0f} g", ""]
    for i in payload["items"]:
        lines.append(f"• {_clean_name(i['food'])} · {i['grams']:g} g · {i['kcal']:.0f} kcal")
    notes = []
    for i in payload["items"]:
        a = (i.get("assumption") or "").replace(foods.ASSUMED_MARK, "")
        if a and a not in notes:
            notes.append(a)
    if notes:
        lines += ["", "Assumed: " + "; ".join(notes) + ". Tell me if any of that is off!"]
    for w in payload.get("warnings") or []:
        lines.append(f"⚠️ {w}")
    return "\n".join(lines)
