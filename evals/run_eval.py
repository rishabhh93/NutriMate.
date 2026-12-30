"""Run each case through the REAL bot (Hermes + model + our tools) on a temp database and check
what was STORED (foods, kcal, slot, skips, row counts), not the wording. Each message is a fresh
one-shot session, so cases also prove the bot works without chat memory.

  NUTRIMATE_REAL_DATA=/path/with/INDB.xlsx+usda  GEMINI_API_KEY=... \
  python evals/run_eval.py [--hermes hermes] [--python python] [--only NAME]

Case keys: say (list of messages), setup.pending (a slot just asked by a reminder), expect:
  foods / no_foods (substrings of stored item names), kcal [lo, hi], slot ("by_time" = from the
  reminder times at run time), skipped, rows,
  min_rows, meals (logged meals), saved (saved meal name), reply_has (in the last reply),
  or_saved_estimate (with rows: pass if the bot saved an estimate instead).
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nutrimate import corrections_import, db, estimates_import, indb_import, meals, usda_import  # noqa: E402


def build_home(tmp: Path, python: str, data: Path, model: str | None = None) -> tuple[Path, Path]:
    dbp = tmp / "eval.db"
    conn = db.connect(dbp); db.migrate(conn)
    indb_import.import_indb(conn, str(data / "INDB.xlsx"))
    usda_import.import_usda(conn, str(data / "usda"), usda_import.STARTER_FOODS)
    if (data / "my_estimates.csv").exists():
        estimates_import.import_estimates(conn, str(data / "my_estimates.csv"))
    if (data / "dish_corrections.csv").exists():
        corrections_import.import_corrections(conn, str(data / "dish_corrections.csv"))
    conn.close()
    home = tmp / "home"; (home / "scripts").mkdir(parents=True)
    cfg = (ROOT / "deploy/hermes/config.yaml").read_text()
    cfg = (cfg.replace("/opt/venv/bin/python", python).replace("PYTHONPATH: /app", f"PYTHONPATH: {ROOT}")
           .replace("/data/nutrimate.db", str(dbp)))
    if model:  # test one model on its own: swap the main model and drop the fallback chain
        cfg = re.sub(r"default: \S+", f"default: {model}", cfg, count=1)
        cfg = re.sub(r"\nfallback_providers:\n(?:  .*\n)+", "\n", cfg)
    (home / "config.yaml").write_text(cfg)
    shutil.copy(ROOT / "deploy/hermes/SOUL.md", home / "SOUL.md")
    return home, dbp


def reset(dbp: Path, setup: dict):
    c = sqlite3.connect(dbp)
    for t in ("meal_item", "meal", "reminder_event", "saved_meal_item", "saved_meal"):
        c.execute(f"DELETE FROM {t}")
    c.execute("DELETE FROM food WHERE source IN ('user', 'user_estimate', 'label')")
    if setup.get("pending"):
        now = datetime.now(timezone.utc)
        c.execute("INSERT INTO reminder_event(local_date, slot, state, sent_at_utc) VALUES (?,?,?,?)",
                  (meals.local_date_for(now), setup["pending"], "sent", now.isoformat()))
    c.commit(); c.close()


def check(dbp: Path, exp: dict, reply: str) -> list[str]:
    c = sqlite3.connect(dbp)
    items = c.execute("SELECT lower(i.description_raw), i.kcal, m.slot FROM meal_item i "
                      "JOIN meal m ON m.id = i.meal_id WHERE m.status='logged'").fetchall()
    skipped = [r[0] for r in c.execute("SELECT slot FROM meal WHERE status='skipped'")]
    n_meals = c.execute("SELECT COUNT(*) FROM meal WHERE status='logged'").fetchone()[0]
    saved = [r[0].lower() for r in c.execute("SELECT name FROM saved_meal")]
    estimates = c.execute("SELECT COUNT(*) FROM food WHERE source IN ('user', 'user_estimate')").fetchone()[0]
    c.close()
    names = " | ".join(i[0] for i in items)
    total = sum(i[1] for i in items)
    bad = []
    for f in exp.get("foods", []):
        if f not in names: bad.append(f"missing food {f!r}")
    for f in exp.get("no_foods", []):
        if f in names: bad.append(f"unexpected food {f!r}")
    if "kcal" in exp and not exp["kcal"][0] <= total <= exp["kcal"][1]:
        bad.append(f"kcal {total:.0f} not in {exp['kcal']}")
    want_slot = exp.get("slot")
    if want_slot == "by_time":                       # no meal named, no reminder: the user's own times
        c = sqlite3.connect(dbp)
        want_slot = meals.infer_slot(c, meals.now_utc())
        c.close()
    if want_slot and any(i[2] != want_slot for i in items):
        bad.append(f"slot {[i[2] for i in items]} != {want_slot}")
    if "skipped" in exp and exp["skipped"] not in skipped:
        bad.append(f"{exp['skipped']} not skipped (skipped={skipped})")
    if "rows" in exp and len(items) != exp["rows"] and not (exp.get("or_saved_estimate") and estimates):
        bad.append(f"{len(items)} items stored, expected {exp['rows']}")
    if "min_rows" in exp and len(items) < exp["min_rows"]:
        bad.append(f"only {len(items)} items stored")
    if "meals" in exp and n_meals != exp["meals"]:
        bad.append(f"{n_meals} meals stored, expected {exp['meals']}")
    if "saved" in exp and exp["saved"] not in saved:
        bad.append(f"saved meal {exp['saved']!r} missing (saved={saved})")
    for s in exp.get("reply_has", []):
        if s.lower() not in reply.lower(): bad.append(f"reply lacks {s!r}")
    return bad, names, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hermes", default="hermes")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--only")
    ap.add_argument("--pause", type=float, default=0,
                    help="seconds to wait between cases, to stay under free-tier per-minute limits")
    ap.add_argument("--model", help="run on this model alone, e.g. gemini-2.5-flash-lite (no fallback)")
    a = ap.parse_args()
    data = Path(os.environ["NUTRIMATE_REAL_DATA"])
    cases = json.loads((ROOT / "evals/phrases.json").read_text())
    if a.only:
        cases = [c for c in cases if any(o in c["name"] for o in a.only.split(","))]
    passed = 0
    with tempfile.TemporaryDirectory() as t:
        home, dbp = build_home(Path(t), a.python, data, a.model)
        env = {**os.environ, "HERMES_HOME": str(home), "NUTRIMATE_DB": str(dbp),
               "PYTHONPATH": str(ROOT), "GEMINI_API_KEY": os.environ.get("GEMINI_API_KEY", "x")}
        for n, case in enumerate(cases):
            if n and a.pause:
                time.sleep(a.pause)
            reset(dbp, case.get("setup", {}))
            reply, replies = "", []
            for i, msg in enumerate(case["say"]):
                # later messages continue the same conversation, like a Telegram chat does
                cmd = [a.hermes, "-z", msg] + (["--continue"] if i else [])
                reply = subprocess.run(cmd, env=env, capture_output=True,
                                       text=True, timeout=240).stdout.strip()
                replies.append(reply)
            bad, names, total = check(dbp, case["expect"], reply)
            passed += not bad
            print(f"{'PASS' if not bad else 'FAIL'}  {case['name']}: {total:.0f} kcal; {names or 'no items'}"
                  + ("" if not bad else f"\n      {'; '.join(bad)}" + "".join(f"\n      reply {n + 1}: {r[:220]!r}" for n, r in enumerate(replies))), flush=True)
    print(f"\n{passed}/{len(cases)} passed")
    sys.exit(0 if passed == len(cases) else 1)


if __name__ == "__main__":
    main()
