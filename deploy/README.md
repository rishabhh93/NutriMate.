# Deploying the NutriMate prototype to the VPS

Runs one container: the Hermes gateway (Telegram bot) plus our nutrition tools and a reminder job.
Data (the SQLite file and Hermes state) is kept in `./data`. Foods come from INDB, a USDA starter list and
your own estimates, imported into `./data` (never into git).

## One-time setup (on the VPS)

1. In Telegram, open @BotFather, send `/revoke`, pick `my_nutrimate_bot`, and keep the new token.
   (The old token was shown in a chat, so replace it.)
2. Get Docker running on the VPS (in Hostinger's panel choose the Docker OS template, or install Docker).
3. Get the code and make the data folder:
   ```bash
   git clone -b feauture-dev/first-iteration https://github.com/rishabhh93/NutriMate. nutrimate
   cd nutrimate
   mkdir -p data && sudo chown 1000:1000 data
   cp .env.example .env && chmod 600 .env
   ```
4. Open `.env` in an editor and fill in `TELEGRAM_BOT_TOKEN` and `GEMINI_API_KEY`.
   `TELEGRAM_ALLOWED_USERS` is already set to your Telegram ID.
5. Start it:
   ```bash
   docker compose -f deploy/docker-compose.yml up -d --build
   docker compose -f deploy/docker-compose.yml logs -f
   ```
6. In Telegram, message `@my_nutrimate_bot`: "3 eggs, 2 slices of brown bread and a coffee for breakfast".

## Daily use / maintenance
- Update: `git pull && docker compose -f deploy/docker-compose.yml up -d --build`, then check it:
  ```bash
  sh deploy/smoke.sh
  ```
  Every line should say PASS and it ends with `ALL GOOD`. A FAIL line says what to do.
  Run it right after the update: it waits (up to 2 minutes) for the container's first health check.
- After an update that changes the USDA starter list, add the new foods (safe to re-run):
  ```bash
  docker compose -f deploy/docker-compose.yml exec nutrimate python -m nutrimate.usda_import /data/usda --starter
  ```
- Corrected dish numbers: INDB counts frying oil and cooking water wrongly for about half its dishes,
  so its numbers are replaced from the private `data/dish_corrections.csv` (checked ChatGPT estimates,
  never in git). After copying a new version of that file into `./data`, run (safe to re-run; re-importing
  INDB never overwrites corrected dishes):
  ```bash
  docker compose -f deploy/docker-compose.yml exec -T nutrimate python -m nutrimate.corrections_import /data/dish_corrections.csv
  ```
  Until a dish is corrected, the bot adds "⚠️ unverified number" (or "⚠️ this number looks wrong in the
  source data") under the meal.
- Logs: `docker compose -f deploy/docker-compose.yml logs --tail 100`
- Stop: `docker compose -f deploy/docker-compose.yml down` (the bot just goes quiet; data stays in `./data`)
- Change the AI model: edit `model:` in `deploy/hermes/config.yaml`, rebuild. No code change needed.
- Chat memory: the bot starts a fresh Telegram chat every day at 04:00 (`session_reset` in
  `deploy/hermes/config.yaml`). Every model call re-sends the whole chat, so a never-ending chat hits
  Gemini's free limit (250,000 input tokens/minute) and the bot answers "rate-limiting". Meals are in the
  database and are not affected. To clear the chat right away, send `/new` (or `/reset`) to the bot.
- Reminder times: lunch 15:00, snack 18:00, dinner 22:00, summary 00:00 (IST; no breakfast ask), with one
  follow-up after 45 min. They live in the `reminder_slot` table of `./data/nutrimate.db`.

## Not covered
No backups (by choice): if the VPS disk is lost, the food history is lost. Copy `./data/nutrimate.db`
somewhere now and then if you want a safety net.
