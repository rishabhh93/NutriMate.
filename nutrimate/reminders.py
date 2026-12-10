"""Proactive check-ins as a database-backed state machine. No LLM, no network.

`due_messages` is called on a timer (every few minutes). It is idempotent: the
UNIQUE(local_date, slot) row is inserted *before* a message is returned, so a
repeat call, an overlapping process or a restart can never return it twice.
Trade-off: if delivery fails after the row is written, that reminder is lost
(at-most-once). A missed check-in is preferred over a duplicate one.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import reports
from .meals import DEFAULT_DAY_START_HOUR, DEFAULT_TZ, local_date_for

CATCHUP = timedelta(hours=2)     # a reminder later than this after its time is dropped
FOLLOWUP_CATCHUP = timedelta(hours=1)   # a follow-up later than this after it was due is dropped
PROMPT_WINDOW = timedelta(hours=6)

NAME = os.environ.get("NUTRIMATE_NAME", "Rishabh")

# Several wordings per meal so it doesn't feel like a robot; picked by date (stable within a day).
ASK = {
    "breakfast": [
        f"Rise and shine, {NAME} ☀️ What did you have for breakfast?",
        f"Good morning {NAME}! Breakfast report, please 🍳",
        f"Morning {NAME}! Your stomach has filed a request: what did you eat? 😄",
    ],
    "lunch": [
        f"Lunch time, {NAME} 🍛 What's on the plate?",
        f"Hope lunch was good, {NAME}! Spill the details 👀",
        f"Hey {NAME}, did you eat or are we pretending lunch didn't happen? 😅",
    ],
    "snack": [
        f"Snack check, {NAME} 🍪 Anything tasty since lunch?",
        f"Any tea, coffee or sneaky snacks this afternoon, {NAME}? 👀",
        f"Hey {NAME}, no judgement, but did anything snack-shaped happen today? 😏",
    ],
    "dinner": [
        f"Dinner time 🌙 What did you eat, {NAME}?",
        f"Last big meal of the day, {NAME}! What was on the menu? 🍽️",
        f"Hey {NAME}, how was dinner? Tell me everything 😋",
    ],
}


def _ask_text(name: str, local_date: str) -> str:
    options = ASK[name]
    return options[sum(map(ord, local_date)) % len(options)]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _slot_done(conn: sqlite3.Connection, local_date: str, slot: str) -> bool:
    """True if the meal for this slot is already logged or marked skipped."""
    return conn.execute("SELECT 1 FROM meal WHERE local_date = ? AND slot = ? LIMIT 1",
                        (local_date, slot)).fetchone() is not None


def due_messages(conn: sqlite3.Connection, now_utc: datetime, tz: str = DEFAULT_TZ) -> list[dict]:
    """Messages to send right now: [{slot, kind: 'ask'|'followup'|'summary', text}]."""
    zone = ZoneInfo(tz)
    now_local = now_utc.astimezone(zone)
    date_s = local_date_for(now_utc, tz)          # same 04:00 day boundary as meals
    today = datetime.fromisoformat(date_s).date()
    out: list[dict] = []

    slots = conn.execute(
        "SELECT * FROM reminder_slot WHERE enabled = 1 ORDER BY local_time").fetchall()
    for s in slots:
        hh, mm = map(int, s["local_time"].split(":"))
        scheduled = datetime(today.year, today.month, today.day, hh, mm, tzinfo=zone)
        if (hh, mm) < (DEFAULT_DAY_START_HOUR, 0):
            scheduled += timedelta(days=1)   # e.g. a 00:00 summary: just after midnight, same 'day'
        if now_local < scheduled:
            continue
        name = s["name"]
        event = conn.execute("SELECT * FROM reminder_event WHERE local_date = ? AND slot = ?",
                             (date_s, name)).fetchone()

        if event is None:
            if now_local - scheduled > CATCHUP:
                continue                                   # too late: drop it, do not nag
            is_meal = name != "summary"
            state = "answered" if is_meal and _slot_done(conn, date_s, name) else "sent"
            cur = conn.execute(
                "INSERT INTO reminder_event(local_date, slot, state, sent_at_utc) VALUES (?,?,?,?) "
                "ON CONFLICT(local_date, slot) DO NOTHING",
                (date_s, name, state, _iso(now_utc)))
            conn.commit()
            if cur.rowcount != 1 or state == "answered":
                continue                                   # lost the race, or nothing to ask
            if name == "summary":
                out.append({"slot": name, "kind": "summary",
                            "text": reports.render_daily(conn, date_s, _target(conn, date_s))})
            else:
                out.append({"slot": name, "kind": "ask", "text": _ask_text(name, date_s)})
            continue

        # follow-up, at most once, only while still unanswered
        if event["state"] == "sent" and s["followup_after_min"] and name != "summary":
            sent_at = datetime.fromisoformat(event["sent_at_utc"])
            due_at = sent_at + timedelta(minutes=s["followup_after_min"])
            if now_utc >= due_at:
                if _slot_done(conn, date_s, name):
                    conn.execute("UPDATE reminder_event SET state='answered' WHERE id=?", (event["id"],))
                    conn.commit()
                    continue
                if now_utc - due_at > FOLLOWUP_CATCHUP:      # e.g. long outage: do not nag hours later
                    conn.execute("UPDATE reminder_event SET state='followed_up' WHERE id=?", (event["id"],))
                    conn.commit()
                    continue
                cur = conn.execute(
                    "UPDATE reminder_event SET state='followed_up', followup_sent_at_utc=? "
                    "WHERE id=? AND state='sent'", (_iso(now_utc), event["id"]))
                conn.commit()
                if cur.rowcount == 1:
                    out.append({"slot": name, "kind": "followup",
                                "text": f"Psst {NAME} 👀 I'm still waiting on your {name}. "
                                        f"Tell me what you had, or just say 'skip' if you didn't eat. "
                                        f"I promise not to judge (much) 😄"})
    return out


def _target(conn: sqlite3.Connection, local_date: str) -> dict | None:
    row = conn.execute("SELECT * FROM target WHERE effective_from <= ? "
                       "ORDER BY effective_from DESC LIMIT 1", (local_date,)).fetchone()
    return dict(row) if row else None


def pending_prompt(conn: sqlite3.Connection, now_utc: datetime, tz: str = DEFAULT_TZ) -> dict | None:
    """The meal slot the user was most recently asked about and has not answered yet."""
    cutoff = _iso(now_utc - PROMPT_WINDOW)
    rows = conn.execute(
        "SELECT * FROM reminder_event WHERE slot != 'summary' AND state IN ('sent','followed_up') "
        "AND COALESCE(followup_sent_at_utc, sent_at_utc) >= ? "
        "ORDER BY COALESCE(followup_sent_at_utc, sent_at_utc) DESC", (cutoff,)).fetchall()
    for r in rows:
        if not _slot_done(conn, r["local_date"], r["slot"]):
            return {"slot": r["slot"], "local_date": r["local_date"],
                    "asked_at_utc": r["followup_sent_at_utc"] or r["sent_at_utc"]}
    return None


def skip_meal(conn: sqlite3.Connection, slot: str | None = None, local_date: str | None = None,
              now_utc: datetime | None = None) -> dict:
    """Record that a meal was not eaten, so it is not asked about again.

    With no slot, skips the meal the user was last asked about (the reminder is sent by a cron job,
    so the chat model cannot see it); raises ValueError if nothing is pending."""
    now_utc = now_utc or datetime.now(timezone.utc)
    slot = (slot or "").strip().lower()
    if not slot:
        pending = pending_prompt(conn, now_utc)
        if pending is None:
            raise ValueError("no meal is waiting for an answer; ask the user which meal to skip")
        slot, local_date = pending["slot"], local_date or pending["local_date"]
    if slot.endswith("s") and conn.execute("SELECT 1 FROM reminder_slot WHERE name = ?",
                                           (slot[:-1],)).fetchone():
        slot = slot[:-1]                     # "snacks" -> "snack"
    if conn.execute("SELECT 1 FROM reminder_slot WHERE name = ?", (slot,)).fetchone() is None \
            or slot == "summary":
        raise ValueError(f"unknown meal slot '{slot}'")
    date_s = local_date or local_date_for(now_utc)
    conn.execute(
        "INSERT INTO meal(local_date, slot, eaten_at_utc, status, idempotency_key, created_at_utc) "
        "VALUES (?,?,?,'skipped',?,?) ON CONFLICT(idempotency_key) DO NOTHING",
        (date_s, slot, _iso(now_utc), f"skip:{date_s}:{slot}", _iso(now_utc)))
    conn.commit()
    return {"skipped": slot, "local_date": date_s}
