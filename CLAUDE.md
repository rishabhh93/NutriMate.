# NutriMate: rules for Claude

## Always: teaching-first
Follow `.claude/skills/teaching-first/SKILL.md` in every session, for every bug, error, question or change.
Investigate and explain before fixing, explain decisions while implementing, and afterwards say what
changed, why it works, what we learned and how to debug it next time. Ask Rishabh before making a
decision that is his to make.

## Project rules
- **This repo is public.** Private data never goes into git: the INDB spreadsheet, `dish_corrections.csv`,
  `my_estimates.csv`, USDA files, and `evals/accuracy/report*.md`. They live only in the VPS `data/`
  folder (git-ignored). Run `git status` and check every file before each push.
- **Secrets** (Telegram token, Gemini key) never go into chat or git. They live only in the VPS `.env`.
- **Calories and macros come from code and the database**, never from the AI model.
- **Workflow:** work on a `feature-dev/*` branch and open a PR. Rishabh merges and deploys. After a deploy:
  `cd ~/nutrimate && git pull && docker compose -f deploy/docker-compose.yml up -d --build`, wait a minute,
  then `sh deploy/smoke.sh`.
- **Tests before a PR:** `python -m pytest -q`. Real-data tests also need `NUTRIMATE_REAL_DATA=<folder>`.
- **Bot config** (`deploy/hermes/config.yaml`, `SOUL.md`) is edited in the repo only. The container copies
  it on every start, so edits on the server are lost.
