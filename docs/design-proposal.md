# NutriMate: Design Proposal (for review, no code yet)

Status: **DRAFT for approval.** Written against `pitch.md` v1.0.

## 0. Read this first

**Verification status of the Hermes Agent assumptions.** "Hemes Agent" is read as **Hermes Agent** (Nous Research, MIT licence). The official docs host (`hermes-agent.nousresearch.com`) was not reachable from my sandbox, so everything below about Hermes comes from search-result summaries only. Those summaries describe a messaging gateway (including Telegram), a built-in cron scheduler, persistent memory files, skills, and `hermes gateway install` for running as a systemd service. Anything more specific, such as MCP support, cron persistence semantics, the user allowlist or the toolset restrictions, is **unverified**. I have therefore made **Phase 0 a Hermes spike with a go/no-go gate** (section 8). I designed the system so that the part that matters (database, nutrition maths, reminder state) does not depend on Hermes internals. If the spike fails, replacing Hermes costs days, not a rewrite.

**LLM provider.** The provider (Anthropic, OpenAI, Gemini, Grok or another) is deliberately undecided and will be chosen near the end. Nothing in the design depends on it: the database, nutrition maths and reminder state live in our own tool package, and the model and key are config values only. Hermes' provider support is unverified (Phase 0 checks it). Cost figures in section I assume a small Claude model and will change with the provider.

**Pricing status.** Claude price figures come from third-party pricing sites. They are not from Anthropic's page. Re-check them before relying on the cost section.

---

## A. Product review

### A.1 What is good
The pitch is already disciplined. The strongest points are "LLM interprets, code calculates", "history in the database is the source of truth", and "remembering a meal is not consuming it".

### A.2 Missing requirements and ambiguities (needs your decision)
| # | Gap | Why it matters | My proposed default |
|---|---|---|---|
| 1 | **Targets**: how are calorie/macro targets set? | Daily progress needs them. | You give me numbers (kcal, P, C, F). I will not compute TDEE or give medical advice. Stored with an `effective_from` date so history stays correct when targets change. |
| 2 | **Day boundary**: is a 12:30 AM snack yesterday's or today's? | Affects every daily total. | Configurable "day starts at" (default 04:00 IST). |
| 3 | **Language**: do you write "2 roti aur dal" (Hinglish/Hindi)? Will voice be Hindi? | Parsing quality and the choice of speech-to-text model. | Assume English plus Hinglish text. Voice language to be decided in Phase 6. |
| 4 | **Weekly report**: the pitch lists it under "future". Your brief to me lists weekly summaries as required. | Scope. | Include in MVP. With deterministic summaries it is nearly free once range queries exist. |
| 5 | **Reminder rules**: how many follow-ups, quiet hours, snooze ("ask me in 30 min"), different weekend times, travel/timezone change. | Annoyance and reliability. | Max 1 follow-up per slot, 45 min after the first. Snooze supported. Per-weekday times are post-MVP. |
| 6 | **Late or back-dated logging** ("yesterday's dinner was...") | Common in practice. | Supported through an optional date on the log tool. |
| 7 | **Water, supplements, alcohol** | Whether they count as entries. | Water is not tracked. Supplements and alcohol are ordinary food items. |
| 8 | **Fibre / sugar / sodium** | The pitch needs only 4 numbers. | Store fibre when the source has it (cheap, useful). Do not display it in MVP. |
| 9 | **"Reasonably accurate"** is untestable | You cannot approve what you cannot measure. | DB-backed items must match a hand-computed reference within ±2% (this is arithmetic). Whole-meal estimates for homemade food are realistically ±15–25%. We will show assumptions, not hide the uncertainty. |
| 10 | **Packaged and restaurant food** | A big share of real intake. | Packaged: you type the label once and it is saved as a `label` item. Restaurant: marked as a low-confidence estimate. |
| 11 | **Data export** | Ownership. | One CSV/JSON export command (a few lines of code). |
| 12 | **Privacy** | Food descriptions go to Anthropic. | Assumed acceptable. Say so if not. |

### A.3 Things I would challenge or cut
- **`calculate_nutrition` as an LLM-callable tool.** Remove it. If the LLM can call a calculator, it can also pass its own numbers. The calculation happens *inside* `log_meal`, and the LLM only supplies food IDs and quantities.
- **`generate_daily_report` as an LLM task.** The report is numbers, so render it from a template in code. The LLM adds nothing except cost and the risk of changing a digit. An optional one-line comment is the only AI part.
- **Free-form "historical queries".** Do not give the LLM raw SQL access. Provide a few parameterised query tools (range totals, averages, top days, meals for a date). They answer every example in the pitch and cannot damage data.
- **Nine fine-grained tools.** Fewer, coarser tools mean fewer model round-trips and a smaller prompt. See section F.
- **"Personal food memory" as a separate subsystem.** It is just `saved_meal` and `food` rows with `source = user`, plus aliases. No vector store needed.
- **Hermes' own memory and self-created skills as a data store.** Useful for tone and preferences. Never a store of foods, meals or totals.

---

## B. Recommended architecture

```
 You (Telegram app)
        │   outbound HTTPS only (long polling): no open port, no domain, no TLS cert
        ▼
┌───────────────────────── Hostinger KVM4, Docker Compose ───────────────────────────┐
│  hermes  (gateway + agent loop + cron)                                             │
│    ├─ Telegram adapter  ── allowlist: only your numeric Telegram user id           │
│    ├─ LLM provider ─────────────────────────► Anthropic API (Haiku default)        │
│    ├─ (Phase 6) speech-to-text: local faster-whisper, no API cost                  │
│    └─ MCP client ──stdio──►  nutrimate-tools  (our Python code; the real product)  │
│                               ├─ food search + unit/portion resolution             │
│                               ├─ deterministic nutrition calculator                │
│                               ├─ meal CRUD, duplicate guard, change log            │
│                               ├─ reminder state machine ("what is due, was it sent")│
│                               └─ report/summary renderer (templates, no LLM)       │
│                                       │                                            │
│                              SQLite (WAL) on a bind-mounted volume: ./data         │
│  heartbeat: ping healthchecks.io every few minutes (alerts you if the bot goes silent)│
└────────────────────────────────────────────────────────────────────────────────────┘
```

**Component roles**

| Component | Role | Needs an LLM? |
|---|---|---|
| Hermes gateway | Receives Telegram messages and sends replies. Runs the model/tool loop. | The loop does. |
| Hermes cron | Triggers reminder checks (see Decision D1). | Depends on D1. |
| `nutrimate-tools` | **All logic and data.** Independent Python package with its own tests. Hermes sees it only as a set of tools. | No |
| SQLite | Single file. Source of truth. | No |
| Heartbeat | Tells you if the bot silently stops. | No |

**Key principle:** `nutrimate-tools` is a normal Python library with an MCP wrapper about 50 lines thick. It is unit-testable with no Hermes, no Telegram and no LLM. That is where your reliability comes from.

### Decision D1: who sends the reminders?
| | Option 1: Hermes cron sends them | Option 2: our own tiny scheduler sends them |
|---|---|---|
| How | A cron job per slot (or one 10-minute reconciler) prompts the agent, which calls `reminder_due()` and then speaks. | A small loop in our code checks `reminder_due()` every minute and calls Telegram `sendMessage` with a templated text. Hermes only handles *replies*. |
| LLM cost per reminder | One model call (about 10k tokens) per fire, unless Hermes supports script-only jobs. | Zero. |
| Reply context | The reminder is part of the Hermes conversation, so "3 eggs and bread" is understood. | Hermes did not "say" it, so the reply needs a `pending_prompt()` tool to learn what was asked. Easy, but one more moving part. |
| Reliability | Depends on Hermes cron semantics (persistence, catch-up, duplicates). **Unverified.** | We control exactly-once through `UNIQUE(local_date, slot)`. |
| Complexity | Lowest if Hermes cron is good. | About 100 more lines and one more process. |

**Recommendation:** **Option 1 if the Phase 0 spike passes**, because it is the simplest and uses what you chose. Pass criteria: jobs survive restart, timezone is honoured, no duplicate fire after restart, and the job can be a cheap deterministic check. **Otherwise Option 2.** In both options the *state* (`reminder_event` table) lives in our database, so switching is cheap.

### Decision D2: is an agent framework needed at all?
Honest answer: for this product a plain Python app would also work. Telegram library plus scheduler plus a ~40-line tool-calling loop on the Anthropic SDK is about 600 lines. You have chosen Hermes, and it does give you the gateway, cron, voice plumbing and an existing deployment path for free, so I accept it. I would **not** adopt LangGraph or any multi-agent orchestration. A single conversational agent with tools and a deterministic core is sufficient. The risk of Hermes is its breadth: it is a general self-improving agent with shell, file and web tools. See the hardening list in section G.

---

## C. Technology evaluation

| Concern | Choice | Problem solved | Alternatives | Complexity justified? |
|---|---|---|---|---|
| Language | **Python 3.12** | Hermes is a Python project. Fast to iterate. Good typing with pydantic. | Node/TS, Go | Yes. One language. |
| Tool layer | Plain Python package + **MCP (stdio)** wrapper | Decouples our code from Hermes versions. | Hermes-native Python plugin | MCP is the thin portable seam. If Hermes has no MCP support, we use its plugin API behind the same functions. Verify in Phase 0. |
| Agent framework | **Hermes Agent** (your decision), no LangGraph | Gateway, cron, tool loop, voice plumbing. | Own tool loop; LangGraph | LangGraph: no. There is no multi-step graph here. Hermes: accepted, gated by the spike. |
| Database | **SQLite (WAL mode)** | One writer, megabytes of data, zero ops. | PostgreSQL | Postgres adds a container, credentials, upgrades and a dump routine, and gives you nothing at this scale. Revisit only if you add a multi-client web dashboard. |
| DB access | stdlib `sqlite3` + pydantic + a ~30-line SQL migration runner | Boring and debuggable. | SQLAlchemy/Alembic | An ORM is optional. Plain SQL is fine at about 10 tables. |
| Search | SQLite **FTS5** with synonyms and aliases, then **the LLM picks from the top-k candidates** | "chapati/roti/phulka" mapping. | Embeddings/vector DB | No vector DB. FTS5 plus an alias table plus LLM re-ranking of 5–8 candidates is sufficient. |
| Scheduling | Hermes cron (D1) or our loop | Proactive messages. | systemd timers, APScheduler, Celery | Celery/Redis: no. |
| Telegram | Hermes gateway, **long polling**, user-id allowlist | No inbound endpoint. | Webhooks | Webhooks would force a domain and HTTPS for nothing. **No HTTPS needed anywhere in MVP.** |
| LLM | **Provider and model not fixed (your decision, to be made at the end).** Working assumption for estimates: a small, cheap Claude model (Haiku). | Interprets food text and picks tools. | Anthropic, OpenAI, Gemini or Grok keys, in any mix | Keep it swappable: model and key live only in config. The Phase 2 eval set is what lets you compare models fairly. |
| Voice (Phase 6) | **faster-whisper `small` locally** | Transcription at ₹0, fits easily in 16 GB. | Groq/OpenAI Whisper API | Local is free. A hosted Whisper API costs cents per month and is a fallback if Hindi accuracy is poor. |
| Deployment | **Docker Compose**, one VPS | Reproducible, easy redeploy. | systemd + venv | Compose is justified: pinned versions, restart policy, easy rollback. |
| Logs | JSON logs to stdout, Docker log rotation | Basic debuggability. | ELK/Loki | No. `docker logs` plus `grep` is enough. |
| Monitoring | Container healthcheck + dead-man's-switch ping (healthchecks.io free tier) | Know when it is silently dead. | Prometheus/Grafana | No. |
| Backups | **None (your decision)**: this is a one-person mini project | n/a | Nightly `sqlite3 .backup` copy | Left out by choice. The cost is that a lost or wiped VPS means a lost food history. It can be added later in about 10 lines. |

---

## D. Nutrition data strategy

### D.1 Sources (loaded **locally**, queried at runtime with no network calls)
| Source | Use | Notes |
|---|---|---|
| **IFCT 2017** (NIN-ICMR) | Primary for Indian ingredients (grains, pulses, vegetables, meats, eggs) | Mostly **raw** foods. It contains no composite dishes. A community npm package (`ifct2017`) exposes ~528 foods. The official release is a PDF. Check licensing and transcribe or import carefully. |
| **INDB** (Indian Nutrient Databank, Emory, open access) | **Cooked dishes and recipes** (dal, curries, roti, rice dishes) | Derived mainly from IFCT 2017. Best open source for cooked Indian meals. Verify licence and quality before importing. |
| **USDA FoodData Central** | Non-Indian staples, whey, bread, oils and branded items | Free API key, public domain. Used **at import time**, not per request. |
| **Open Food Facts** | Packaged items by name/barcode, if useful | Crowd-sourced. Quality varies. Optional. |
| **Your own entries** (`source = user` / `label`) | Packaged food from labels, your usual shake, your home recipes | Highest priority when they match. |

Paid APIs (Nutritionix, Edamam, FatSecret) are **not needed**. They add cost and a runtime dependency without better Indian coverage.

### D.2 Pipeline for "3 eggs, 2 slices brown bread, one cup coffee"
1. **LLM parse** → `[{name:"egg", qty:3, unit:"piece", prep:null}, {name:"brown bread", qty:2, unit:"slice"}, {name:"coffee", qty:1, unit:"cup", modifiers:["milk?","sugar?"]}]`. This is the first place the LLM is needed.
2. **`search_foods`** returns candidates with IDs and per-100 g values. The LLM selects an ID (it never writes numbers).
3. **Portion resolution (code)**: `food_unit` gives grams per unit (1 large egg ≈ 50 g edible; 1 slice brown bread ≈ 25–30 g; 1 medium roti ≈ 35–40 g; 1 katori dal ≈ 150 g). If a unit is unknown, it is an **assumption**, recorded and shown.
4. **Calculation (code)**: `grams × per-100g / 100`, summed. Integers/Decimal, then rounded only for display.
5. **Snapshot**: the computed values are stored on the item, so later changes to the food table never rewrite your history.
6. **Sanity check (code)**: `4·P + 4·C + 9·F` should be within about 15% of kcal for the item. Flag it if not.
7. **Reply**: breakdown with grams, source and any assumptions. Corrections are one sentence away.

### D.3 Clarify vs assume
Ask only when the **calorie impact is large** and cannot be defaulted sensibly. Examples: "chicken curry with rice" needs the rice quantity and whether it is a restaurant curry. "Coffee" needs milk and sugar only if the cup is not your saved usual. Use saved defaults and state them ("assuming 1 tsp sugar, tell me if not"). Everything else uses a documented default.

### D.4 Homemade meals and cooking oil
- A homemade dish is a **recipe**: ingredient list in grams, **oil/ghee as an explicit ingredient**, and a cooked yield. Per-100 g and per-serving values are computed by code. Raw-versus-cooked weight matters (dry rice vs cooked rice is a 2–3× difference), so the unit table says which one it is.
- First time you describe a dish, the assistant proposes a recipe with its assumptions. You confirm or edit, and it is saved as "your dal" and reused.
- Oil is the biggest hidden error in Indian cooking. The assistant asks once per new dish ("how much oil/ghee for the whole pot, and how many servings?") and then remembers.
- Restaurant dishes: use INDB or typical-portion values and label them `estimate`.

### D.5 Confidence tiers (stored on every item and shown in replies)
`label` (typed from a package) > `db_exact` (food and grams both known) > `db_portion` (food known, portion assumed) > `recipe` (your saved recipe) > `llm_estimate` (no data found). The last tier is allowed only with an explicit "~estimate" mark, and is never silently mixed into reports. Daily summaries show how many calories came from estimates.

### D.6 Corrections
"Make the rice 150 g", "that was 2 rotis not 3", "delete the coffee", "add a banana to breakfast". All edit by item. The stored values are recalculated in code and every change is written to `change_log` (before/after), so there is an undo trail.

---

## E. Database design (SQLite)

```
settings(key PK, value)                      -- timezone, day_start, default model flags
target(id PK, effective_from, kcal, protein_g, carb_g, fat_g)
reminder_slot(id PK, name UNIQUE, local_time, followup_after_min, enabled)
reminder_event(id PK, local_date, slot_id FK, state, sent_at, followup_sent_at,
               UNIQUE(local_date, slot_id))   -- the exactly-once guard
               -- state: pending | sent | answered | skipped | followed_up | expired

food(id PK, source, source_ref, name, aliases, kcal_100g, protein_100g, carb_100g,
     fat_100g, fiber_100g NULL, state_note, dataset_version)
food_fts  (FTS5 virtual table over name + aliases)
food_unit(food_id FK, unit_name, grams, confidence, UNIQUE(food_id, unit_name))
recipe(id PK, food_id FK UNIQUE, cooked_yield_g, servings, notes)
recipe_ingredient(recipe_id FK, ingredient_food_id FK, grams)

meal(id PK, local_date, slot_id FK NULL, eaten_at_utc, status,   -- status: logged | skipped
     note, idempotency_key UNIQUE, created_at_utc)
meal_item(id PK, meal_id FK, food_id FK NULL, description_raw, quantity, unit, grams,
          kcal, protein_g, carb_g, fat_g,        -- snapshot, written once by code
          source_kind, assumptions)              -- label|db_exact|db_portion|recipe|llm_estimate
saved_meal(id PK, name UNIQUE, aliases);  saved_meal_item(saved_meal_id FK, food_id FK, grams)

change_log(id PK, ts_utc, entity, entity_id, action, before_json, after_json)
```

**Relationships:** `meal 1—N meal_item`, `meal_item N—1 food`, `recipe 1—1 food` (a recipe *is* a food with per-100 g computed from its ingredients), `reminder_event N—1 reminder_slot`.
**Design notes**
- **No stored daily totals.** Totals are `SUM()` queries, so reports can never drift from entries.
- Timestamps are stored in UTC plus a derived `local_date` (IST has no DST, which keeps this simple).
- Hard deletes plus `change_log`, not soft-delete flags, so every query stays simple while undo is still possible.
- The 12-table size is the minimum I can justify. `recipe*` and `saved_meal*` can slip to a later phase if you prefer.
- Everything is a single-user schema. There is no `user_id` column anywhere, deliberately.

---

## F. Agent / workflow design

### F.1 Which tasks need an LLM
| Needs the LLM | Plain code |
|---|---|
| Parse free text into items and quantities | Scheduling, reminder state, duplicates, retries |
| Choose the right food from 5–8 candidates | **All arithmetic and unit conversion** |
| Decide whether to ask a clarifying question and word it | Totals, averages, rankings, targets, remaining |
| Turn "what was my average protein this week?" into a tool call | **Daily and weekly report text** (templated) |
| Conversational phrasing, understanding "same as yesterday" | Validation, sanity checks, change log, export |

### F.2 Tool surface (what Hermes can call)
`search_foods` · `log_meal` · `edit_meal_item` · `delete_meal` / `delete_meal_item` · `get_meals(date|range)` · `get_summary(range)` · `reminder_status` / `mark_skipped` / `snooze` · `save_food` / `save_recipe` · `get_saved_meals` · `set_target` / `set_reminder_time`.
Every write tool takes an **idempotency key** (`date + slot + normalised items`), and returns the computed breakdown plus warnings (possible duplicate, estimate used, unusually large value).

### F.3 End to end: message → saved meal → summary
```
[Telegram] "3 eggs, 2 slices brown bread and a cup of coffee"
   → Hermes gateway (allowlisted user only)
   → LLM: needs context → reminder_status(today)  → breakfast is "sent, pending"
   → LLM: parse items → search_foods ×3            (FTS5 → top candidates)
   → LLM: picks IDs, asks nothing (coffee defaults to saved "usual coffee")
   → log_meal(slot=breakfast, items=[{food_id, qty, unit}...], idempotency_key)
         code: resolve grams → compute → sanity check → duplicate check → INSERT → change_log
         → returns {items:[...], totals, assumptions, warnings}
   → LLM: renders a concise reply from the returned numbers
   ← "Logged breakfast: 450 kcal · P 27 · C 35 · F 21. Assumed: 1 slice = 28 g, coffee with 100 ml milk, no sugar."

[22:00 reminder] summary job → get_summary(today) → template renders totals, per-meal table,
                              vs target, remaining, missing meals, % from estimates → sent
```
Error paths: LLM or Anthropic failure leaves the DB untouched and the user gets "I'll retry in 5 minutes". A Telegram send failure is retried with backoff and `reminder_event` is only marked `sent` after success. A duplicate message hits the idempotency key and returns the existing meal.

### F.4 Conversation memory
Short rolling chat context only (Hermes sessions). **No long-term LLM memory for data.** Facts such as targets, saved foods and reminder times live in tables and are fetched by tools. Hermes' own memory file may hold style preferences ("keep replies short"), nothing numeric.

---

## G. Deployment plan (Hostinger KVM4)

- **Run:** `docker compose up -d` with `restart: unless-stopped`. Services: `hermes` (spawns `nutrimate-tools` over stdio) and, if D1 = Option 2, a small `scheduler`. No reverse proxy, domain or HTTPS needed, because everything is outbound.
- **Persistent data:** bind mount `./data` (SQLite file, Hermes state). Use SQLite WAL mode and a single writer process.
- **Secrets:** `.env` on the VPS (`chmod 600`, never in git), containing the Telegram bot token, Anthropic key and allowed Telegram user ID. Use a dedicated Anthropic key with a **monthly spend limit** set in the console.
- **Hardening:** SSH keys only, `ufw` allowing only SSH, `fail2ban`, unattended security updates, non-root container user. **Disable or sandbox Hermes' terminal/file/web tools** so the agent can only call the NutriMate tools and send messages. A Telegram-reachable agent with shell access on your personal VPS is the largest real risk in this design. Pin the Hermes version (never `latest`) and review upgrades before applying them.
- **Deploy from the Mac:** `make deploy` → `ssh vps 'cd nutrimate && git pull && docker compose up -d --build'`. Rollback is `git checkout <tag>` plus the same command. SQL migrations run on start.
- **Backups:** none, by your decision (single-user mini project). The database is one file in `./data` on the VPS. If you ever want a safety net, the cheapest one is a periodic `sqlite3 .backup` copy to your Mac. The CSV export command also works as a manual backup.
- **Monitoring:** Docker healthcheck, JSON logs with rotation, and a dead-man's-switch ping that alerts you if it stops arriving, which catches "VPS up, bot silently dead". Daily log line with token and cost counters.
- **Restart recovery:** reminder state is in the database. After a restart, a reconciler sends any slot that is overdue but still inside a grace window (e.g. 2 h) and marks older ones `expired`. Never silently re-ask for a meal already logged.

---

## H. Development roadmap

| Phase | Goal | Testable deliverable | Exit criteria |
|---|---|---|---|
| **0. Hermes spike** (1–2 days) | Verify the assumptions in section 0 | Local Hermes + dev bot + a "hello" MCP tool | Written findings. Confirm: custom tool works, cron persistence/timezone/duplicates, user allowlist, tool restriction, cost per turn, Anthropic provider and cheap-model routing. **Decide D1.** |
| **1. Domain core** (no LLM) | Schema, food import, unit table, calculator, search | `pytest` suite and a CLI | 30 hand-computed meals match within ±2%. Sanity check catches bad data. Import is repeatable. |
| **2. Conversational logging** | Tools on MCP, Hermes on your Mac, dev Telegram bot | Scripted conversation tests | ~50-phrase eval set (English, Hinglish, Indian meals). Correct item/ID selection ≥ 90%. Edit/delete/duplicate flows work. |
| **3. Reminders + summaries** | Slots, follow-ups, "already logged" skip, daily and weekly report | Clock-injected tests | Kill the process mid-day and restart: no duplicates, no lost reminders. Report totals equal `SUM()`. |
| **4. Deploy** | Compose on VPS, hardening, heartbeat | Live bot on the VPS | VPS reboot test passes. 7-day dogfooding with notes. |
| **5. History + saved items** | Range queries, "usual shake", "same as yesterday", recipes | Query evals | Answers match direct SQL for every pitch example question. |
| **6. Enhancements** | Voice (local Whisper), nicer insights | Voice-note test set | Only after 2+ stable weeks of MVP use. |

---

## I. Cost estimate (monthly)

**Fixed:** VPS already owned (your existing Hostinger cost, not counted). Domain: ₹0 (none needed). Heartbeat monitor: ₹0 (free tier). **Total new fixed cost: about ₹0.**

**Usage-based assumptions:** about 15 messages/day from you, each causing about 3 model calls (parse, tool, reply), plus 5 reminders/summaries ≈ **50 calls/day ≈ 1,500/month**. Hermes' system prompt and tool definitions make each call large, so I assumed **~10k input + ~300 output tokens per call**: **15M input and 0.45M output tokens per month**. Exchange rate ₹88/$.

| Scenario | Rates (per 1M tokens, in/out) | Monthly | ≈ ₹ |
|---|---|---|---|
| Haiku 5.5 at the **reported** price (unverified) | $0.10 / $0.50 | $1.7 | **₹150** |
| Same volume priced like Haiku 4.5, with 80% prompt-cache hits | $1 / $5 | $6.5 | **₹570** |
| Same, no caching | $1 / $5 | $17 | ₹1,500 (over budget) |
| Sonnet-class for everything | $3 / $15 | $52 | ₹4,600 (not viable) |

- **Nutrition APIs:** ₹0 (local datasets, USDA key used at import time only).
- **Voice:** local Whisper ₹0. A hosted API fallback would be cents per month for a few minutes of audio per day.
- **Cost controls:** Haiku by default and Sonnet only on request or on repeated parse failure · smallest possible Hermes toolset to keep the prompt small · prompt caching · templated reports (no LLM) · reminder checks that do not call the model where Hermes allows · cheap model for any Hermes auxiliary tasks (summarising, memory upkeep) · Anthropic monthly spend cap · daily token counter logged. **Watch for hidden Hermes background model calls**: measure in Phase 0.

---

## J. Risks and failure scenarios

| Risk | Mitigation |
|---|---|
| Hermes cron lacks catch-up or dedupe | Our `reminder_event` table is the source of truth. Fallback is Option 2. |
| Hermes upgrade breaks behaviour | Pin the version. Contract tests against our tools. Upgrade deliberately. |
| Agent with broad tools on a personal VPS | Allowlist your user ID. Disable terminal/file/web tools. Run as non-root in a container. |
| Wrong food chosen (e.g. raw vs cooked rice) | Always show food name, grams and source. One-sentence correction. Raw/cooked is explicit in the data. |
| False precision from estimates | Confidence tier on every item. Summary shows % of calories from estimates. |
| Hidden oil/ghee | Asked explicitly for new homemade dishes and stored in recipes. |
| Duplicate entries from retries or double sends | Idempotency key, duplicate-window warning, `UNIQUE(local_date, slot)` for reminders. |
| Anthropic/Telegram outage | No partial writes. Retry with backoff. Reminder marked sent only after success. |
| Cost overrun | Spend cap, token logging, cheap default model. |
| Data loss (accepted risk) | No backups by choice. Use the CSV export occasionally if you want a copy. |
| Dataset licence or quality issues (IFCT/INDB) | Confirm licences in Phase 1. Keep `source` and `dataset_version` on every row. |
| Over-engineering creep | Phases 6+ locked until the MVP has run reliably for 2+ weeks. |

---

## K. Decisions I need from you
1. Confirm **Hermes Agent** (Nous Research) is what you mean, and whether I may spend Phase 0 verifying its docs and behaviour before we commit.
2. Weekly report in the MVP? (I recommend yes.)
3. Your daily targets (or "set later") and your preferred day-start hour.
4. Do you write Hinglish or Hindi? Will voice notes be in Hindi?
5. OK with Haiku as default and food text going to Anthropic?

## Sources
- [Hermes Agent, official site](https://hermes-agent.nousresearch.com/) and [docs](https://hermes-agent.nousresearch.com/docs): capability summary only, via search results. Docs host was not reachable for direct reading.
- [Nous Research: Hermes Agent open-source release](https://nousresearch.com/?p=5667)
- [IFCT 2017, FAO/INFOODS entry](https://www.fao.org/food-composition/tables-and-databases/detail/%28country--date%29-title-9/en) · [`ifct2017` npm package](https://npmjs.com/package/ifct2017)
- [Development of an Indian Food Composition Database (INDB)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11277795)
- Claude Haiku 5.5 pricing, third-party reports only: [apidog](https://apidog.com/blog/claude-haiku-5-5-pricing/), [mixed-news](https://mixed-news.com/en/?p=35955). Official page: [platform.claude.com pricing](https://platform.claude.com/docs/en/about-claude/pricing). **Verify before relying on these figures.**
