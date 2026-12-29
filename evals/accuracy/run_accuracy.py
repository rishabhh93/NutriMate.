"""Calorie accuracy: our bot vs ChatGPT vs our own sources (INDB/USDA), for the same weights.

  NUTRIMATE_REAL_DATA=/path/with/INDB.xlsx+usda GEMINI_API_KEY=... \
  python evals/accuracy/run_accuracy.py [--hermes hermes] [--python python] [--no-app] [--only TEXT]

ChatGPT numbers come from evals/accuracy/chatgpt_answers.json (paste ChatGPT's reply to the
prompt from --write-prompt), or with --openai from the OpenAI API (needs OPENAI_API_KEY).
Source numbers are computed by code: per-100 g values x the stated grams. Nothing from the LLM.
Writes evals/accuracy/report.md (git-ignored: it contains INDB numbers).
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from run_eval import build_home, reset  # noqa: E402
import compare  # noqa: E402

PROMPT = ("For each food below, give calories and protein for EXACTLY the weight or volume stated, "
          "home-style Indian cooking with normal oil. Reply with ONLY a JSON array, no other text, one "
          "object per food, same order:\n"
          '{"say": "<the food text exactly as given>", "kcal": <number>, "protein_g": <number>}\n\n')


def source_numbers(conn, dish: dict) -> dict:
    foods, kcal, grams, prot = [], 0.0, 0.0, 0.0
    for name, g in dish["source"]:
        r = conn.execute("SELECT kcal_100g, protein_100g, carb_100g, fat_100g FROM food "
                         "WHERE trim(name) = ?", (name,)).fetchone()
        if r is None:
            raise SystemExit(f"source food not in the database: {name!r}")
        per = {"kcal": r[0], "protein_g": r[1], "carb_g": r[2], "fat_g": r[3]}
        foods.append({"name": name, "per_100g": per})
        kcal += per["kcal"] * g / 100
        prot += per["protein_g"] * g / 100
        grams += g
    return {"kcal": kcal, "grams": grams, "foods": foods, "protein_g": prot}


def ask_openai(dishes: list[dict], model: str) -> dict:
    body = json.dumps({"model": model, "temperature": 0, "messages": [
        {"role": "user", "content": PROMPT + "\n".join(d["say"] for d in dishes)}]}).encode()
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", body, {
        "Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', 'x')}"})
    text = json.load(urllib.request.urlopen(req, timeout=120))["choices"][0]["message"]["content"]
    text = text[text.index("["): text.rindex("]") + 1]
    return {a["say"]: a for a in json.loads(text)}


def app_numbers(env, hermes, dbp, say) -> list[dict]:
    reset(dbp, {})
    subprocess.run([hermes, "-z", say], env=env, capture_output=True, text=True, timeout=240)
    c = sqlite3.connect(dbp)
    rows = c.execute("SELECT i.description_raw, i.grams, i.kcal FROM meal_item i JOIN meal m "
                     "ON m.id = i.meal_id WHERE m.status = 'logged'").fetchall()
    c.close()
    return [{"food": r[0], "grams": r[1], "kcal": r[2]} for r in rows]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--hermes", default="hermes"); a.add_argument("--python", default=sys.executable)
    a.add_argument("--no-app", action="store_true", help="only compare sources with ChatGPT")
    a.add_argument("--openai", action="store_true"); a.add_argument("--model", default="gpt-4o-mini")
    a.add_argument("--write-prompt", action="store_true"); a.add_argument("--only", default="")
    a.add_argument("--dishes", default=str(HERE / "dishes.json"))
    a.add_argument("--answers", default=str(HERE / "chatgpt_answers.json"))
    a.add_argument("--report", default=str(HERE / "report.md"))
    a = a.parse_args()
    dishes = json.loads(Path(a.dishes).read_text())
    if a.only:
        dishes = [d for d in dishes if any(o in d["say"] for o in a.only.split(","))]
    if a.write_prompt:
        print(PROMPT + "\n".join(d["say"] for d in dishes)); return
    if a.openai:
        gpt = ask_openai(dishes, a.model)
    else:
        f = Path(a.answers)
        gpt = {x["say"]: x for x in json.loads(f.read_text())} if f.exists() else {}
    data = Path(os.environ["NUTRIMATE_REAL_DATA"])
    rows = []
    with tempfile.TemporaryDirectory() as t:
        home, dbp = build_home(Path(t), a.python, data)
        env = {**os.environ, "HERMES_HOME": str(home), "NUTRIMATE_DB": str(dbp),
               "PYTHONPATH": str(HERE.parent.parent), "GEMINI_API_KEY": os.environ.get("GEMINI_API_KEY", "x")}
        conn = sqlite3.connect(dbp)
        for d in dishes:
            src = source_numbers(conn, d)
            g = gpt.get(d["say"], {}).get("kcal")
            gp = gpt.get(d["say"], {}).get("protein_g")
            items = [] if a.no_app else app_numbers(env, a.hermes, dbp, d["say"])
            app = sum(i["kcal"] for i in items) if items else None
            row = {"say": d["say"], "app": app, "source": src["kcal"], "chatgpt": g,
                   "app_vs_source": compare.pct(app, src["kcal"]), "app_vs_chatgpt": compare.pct(app, g),
                   "source_vs_chatgpt": compare.pct(src["kcal"], g),
                   "protein_source": src["protein_g"], "protein_chatgpt": gp,
                   "protein_source_vs_chatgpt": compare.pct(src["protein_g"], gp),
                   "app_foods": ", ".join(f"{i['food']} {i['grams']:.0f} g" for i in items),
                   "why": [] if a.no_app else compare.causes(d, items, src, g)}
            if a.no_app:
                row["why"] = [c for c in compare.causes(d, [{"food": f["name"], "grams": gr, "kcal": 0}
                              for f, (_, gr) in zip(src["foods"], d["source"])], src, g)]
            rows.append(row)
            print(f"{d['say'][:42]:42} app {fmt(app):>5}  source {fmt(src['kcal']):>5}  chatgpt {fmt(g):>5}"
                  f"  {'; '.join(row['why'])}", flush=True)
        conn.close()
    lines = ["# Calorie accuracy: NutriMate vs ChatGPT vs INDB/USDA", "",
             "Same weight for all three. Source = per-100 g data x grams (code only).", "",
             "| Dish | App kcal | Source kcal | ChatGPT kcal | App vs source | App vs ChatGPT | Source vs ChatGPT | Protein source / ChatGPT | Why |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['say']} | {fmt(r['app'])} | {fmt(r['source'])} | {fmt(r['chatgpt'])} | "
                     f"{fp(r['app_vs_source'])} | {fp(r['app_vs_chatgpt'])} | {fp(r['source_vs_chatgpt'])} | "
                     f"{fmt(r['protein_source'])} / {fmt(r['protein_chatgpt'])} g | "
                     f"{'; '.join(r['why']) or 'ok'} |")
    lines += ["", "## Summary", ""] + [f"- {compare.summary(rows, k)}"
                                       for k in ("app_vs_source", "app_vs_chatgpt", "source_vs_chatgpt",
                                                 "protein_source_vs_chatgpt")]
    Path(a.report).write_text("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines[-4:]) + f"\n\nReport: {a.report}")


def fmt(v):
    return "-" if v is None else f"{v:.0f}"


def fp(v):
    return "-" if v is None else f"{v:+.0f}%"


if __name__ == "__main__":
    main()
