#!/bin/sh
# Container start: install config, migrate/seed the DB, register the reminder job once, run the gateway.
set -eu
: "${HERMES_HOME:=/data/hermes}" "${NUTRIMATE_DB:=/data/nutrimate.db}"
: "${TELEGRAM_BOT_TOKEN:?set in .env}" "${TELEGRAM_ALLOWED_USERS:?set in .env}" "${GEMINI_API_KEY:?set in .env}"
export HERMES_HOME NUTRIMATE_DB

mkdir -p "$HERMES_HOME/scripts"
cp /app/deploy/hermes/config.yaml "$HERMES_HOME/config.yaml"
cp /app/deploy/hermes/SOUL.md "$HERMES_HOME/SOUL.md"
cp /app/deploy/hermes/scripts/reminder_tick.py "$HERMES_HOME/scripts/reminder_tick.py"

python - <<PY
import os
from nutrimate import db, seed_test
c = db.connect(os.environ["NUTRIMATE_DB"]); db.migrate(c)
if os.environ.get("NUTRIMATE_SEED_TEST", "1") == "1":
    print("seeded test foods:", seed_test.seed(c))
PY

# One job, every 5 minutes. Our DB decides what (if anything) is due.
if ! hermes cron list 2>/dev/null | grep -q nm_reminders; then
  FIRST_USER=$(echo "$TELEGRAM_ALLOWED_USERS" | cut -d, -f1)
  hermes cron create --name nm_reminders --no-agent --script reminder_tick.py \
      --deliver "telegram:${FIRST_USER}" "*/5 * * * *"
fi

exec hermes gateway run
