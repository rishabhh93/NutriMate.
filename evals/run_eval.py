"""Run each phrase through the REAL bot (Hermes + model + our tools) on a temp database and check
what was stored: the foods picked and the calorie range. Needs the hermes CLI and a model key.

  NUTRIMATE_REAL_DATA=/path/with/INDB.xlsx+usda  GEMINI_API_KEY=... \
  python evals/run_eval.py [--hermes /path/to/hermes] [--python /path/to/python]

Prints one PASS/FAIL line per phrase. Costs a few model calls per phrase.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nutrimate import db, indb_import, usda_import  # noqa: E402


def build_home(tmp: Path, python: str, data: Path) -> tuple[Path, Path]:
    dbp = tmp / "eval.db"
    conn = db.connect(dbp); db.migrate(conn)
    indb_import.import_indb(conn, str(data / "INDB.xlsx"))
    usda_import.import_usda(conn, str(data / "usda"), usda_import.STARTER_FOODS)
    conn.close()
    home = tmp / "home"; (home / "scripts").mkdir(parents=True)
    cfg = (ROOT / "deploy/hermes/config.yaml").read_text()
    cfg = (cfg.replace("/opt/venv/bin/python", python).replace("PYTHONPATH: /app", f"PYTHONPATH: {ROOT}")
           .replace("/data/nutrimate.db", str(dbp)))
    (home / "config.yaml").write_text(cfg)
    shutil.copy(ROOT / "deploy/hermes/SOUL.md", home / "SOUL.md")
    return home, dbp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hermes", default="hermes")
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args()
    data = Path(os.environ["NUTRIMATE_REAL_DATA"])
    cases = json.loads((ROOT / "evals/phrases.json").read_text())
    fails = 0
    with tempfile.TemporaryDirectory() as t:
        home, dbp = build_home(Path(t), a.python, data)
        env = {**os.environ, "HERMES_HOME": str(home), "NUTRIMATE_DB": str(dbp),
               "PYTHONPATH": str(ROOT), "GEMINI_API_KEY": os.environ.get("GEMINI_API_KEY", "x")}
        for case in cases:
            c = sqlite3.connect(dbp)
            c.execute("DELETE FROM meal_item"); c.execute("DELETE FROM meal"); c.commit(); c.close()
            out = subprocess.run([a.hermes, "-z", case["say"]], env=env, capture_output=True,
                                 text=True, timeout=180).stdout.strip()
            c = sqlite3.connect(dbp)
            rows = c.execute("SELECT description_raw, kcal FROM meal_item").fetchall()
            c.close()
            names = " | ".join(r[0].lower() for r in rows)
            total = sum(r[1] for r in rows)
            missing = [f for f in case["expect_foods"] if f not in names]
            lo, hi = case["kcal"]
            ok = not missing and lo <= total <= hi
            fails += not ok
            print(f"{'PASS' if ok else 'FAIL'}  {case['say']!r}: {total:.0f} kcal; foods: {names or 'none'}"
                  + (f"; missing {missing}" if missing else "") + ("" if ok else f"\n      reply: {out[:200]}"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
