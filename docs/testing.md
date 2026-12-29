# Testing NutriMate

Seven layers. The first three run in seconds with no network and run on every PR (CI).

| # | Layer | Command | Needs |
|---|-------|---------|-------|
| 1 | Unit tests (calc, search, tools, MCP tool list, slots, migrations, reports) | `python -m pytest -q` | `pip install pytest mcp==1.26.0` |
| 2 | Real-data tests (search ranking, golden meals on INDB + USDA) | see below | the private data files |
| 3 | Full-day reminder simulation (fake clock, 04:00 → 04:00) | `python -m pytest -q tests/test_day_simulation.py` | nothing |
| 4 | Bot eval with the real model (18 phrases, checked against the database) | `python evals/run_eval.py` | Gemini key, Hermes, data files |
| 5 | Deploy smoke test (on the VPS) | `sh deploy/smoke.sh` | the running container |
| 6 | CI | runs layers 1 + 3 on every PR (`.github/workflows/tests.yml`) | — |
| 7 | One-day manual check on Telegram | checklist below | your phone |
| 8 | Calorie accuracy vs ChatGPT and INDB/USDA (32 dishes, exact grams/ml) | `python evals/accuracy/run_accuracy.py` | data files; ChatGPT answers |

`tests/test_mcp_server.py` skips itself if `mcp` is missing or is 2.x (which renamed FastMCP); production pins 1.26.0.

## Layer 2: real data
The INDB sheet and USDA files are personal-use only and never committed. Point the tests at a folder holding
`INDB.xlsx`, `usda/` (the SR Legacy CSV folder) and optionally `my_estimates.csv`:
```bash
NUTRIMATE_REAL_DATA=/path/to/realdata python -m pytest -q tests/test_golden_real.py
```
Tests marked `xfail` are known search gaps (plain rice, tea, coffee, curd, paneer). When one is fixed the test
starts passing and pytest reports it as XPASS(strict) → remove the marker.

## Layer 4: bot eval
Uses a temporary database and Hermes home; never touches real data. Each phrase is a fresh session; the
result is checked in the database (foods, kcal range, slot, skipped, row counts), not by the wording.
```bash
GEMINI_API_KEY=... NUTRIMATE_REAL_DATA=/path/to/realdata python evals/run_eval.py
```
The free tier is rate-limited, so a full run takes several minutes. Add cases in `evals/phrases.json`.

## Layer 5: after every deploy
```bash
cd ~/nutrimate && git pull && docker compose -f deploy/docker-compose.yml up -d --build && sh deploy/smoke.sh
```
Checks: checkout = GitHub main; the container runs that code; SOUL.md is current; container healthy;
`nm_reminders` job exists; schema version; reminder times; food counts per source, no demo foods; every
INDB dish corrected (FAIL means: run `nutrimate.corrections_import`, see deploy/README.md); a
search → log → summary round trip on a **copy** of the database; error lines in recent logs (warning only).

## Layer 7: one-day manual check
- [ ] 15:00 lunch ask arrives (friendly, says Rishabh); 15:45 follow-up only if you didn't answer
- [ ] Log lunch by replying to the ask → saved as lunch, calories shown
- [ ] 18:00 snack ask → reply `skip` → "snack skipped", no follow-up at 18:45
- [ ] Log dinner, then correct it ("make it 3 roti") → total changes
- [ ] Send the same meal twice → logged once
- [ ] 00:00 summary arrives and its total matches what you logged
- [ ] No breakfast ask in the morning

## Layer 8: calorie accuracy vs ChatGPT
Each dish in `evals/accuracy/dishes.json` is given in exact grams/ml, so all three numbers are for
the same amount: **app** (the real bot logs it), **source** (INDB/USDA per-100 g x grams, code only)
and **ChatGPT**.
1. Get ChatGPT's numbers: `python evals/accuracy/run_accuracy.py --write-prompt` prints a message;
   paste it into ChatGPT and save its JSON reply as `evals/accuracy/chatgpt_answers.json`.
   (Or `--openai` with an `OPENAI_API_KEY` to ask the API directly.)
2. Run: `NUTRIMATE_REAL_DATA=... python evals/accuracy/run_accuracy.py` (`--no-app` skips the bot:
   seconds instead of ~1 hour on the free Gemini tier).
3. Read `evals/accuracy/report.md` (git-ignored). The "Why" column says what caused a gap:
   different food, portion (grams differ from the stated amount), butter/oil not added,
   bad source data (impossible per-100 g values), or source and ChatGPT disagree (the data, not the bot).
