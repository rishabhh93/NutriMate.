# Phase 0: Hermes Agent spike findings (part 1: source review)

Method: downloaded `hermes-agent==0.19.0` from PyPI, read its source, installed it in an isolated venv and confirmed `hermes --version` runs. **Nothing below has been exercised end to end yet** (no gateway run, no cron run, no tool call). Items marked VERIFY need a live test.

## Confirmed from the package
- **Identity:** PyPI `hermes-agent`, author Nous Research, MIT licence, "the self-improving AI agent". Requires Python 3.11 to 3.13. Large dependency set (FastAPI, Pillow, cryptography and others).
- **Provider:** a Gemini provider for Google AI Studio keys exists (`plugins/model-providers/gemini`), alongside Anthropic, OpenAI-compatible, OpenRouter, xAI and others. Provider is a config choice, which supports the "decide the LLM at the end" requirement.
- **Telegram access control:** `TELEGRAM_ALLOWED_USERS` environment variable restricts the gateway to listed user IDs (`gateway/pairing.py`). VERIFY it rejects other users.
- **Custom tools via MCP:** `mcp_servers` in `~/.hermes/config.yaml`, stdio (`command` + `args`) or HTTP. The `mcp` Python SDK is **not installed by default** and must be added.
- **Restricting tools:** toolsets (`terminal`, `file`, `web` and others) can be disabled (`disabled_toolsets`, `platform_toolsets`; CLI flag `-t`). VERIFY that a Telegram session really has no shell or file access.
- **Cron:**
  - Jobs are stored in a jobs file; the gateway ticks the scheduler every 60 s; a file lock prevents duplicate execution across overlapping processes.
  - **Catch-up after downtime:** a missed run still fires if it is late by less than half its period, clamped between 2 minutes and 2 hours. Daily jobs therefore catch up for up to 2 hours; frequent jobs fast-forward instead.
  - **`no_agent=True` jobs** run a script on schedule and deliver its stdout verbatim, with no LLM call. This fits our reminders: the script asks our database "what is due?" and prints the message.
  - Timezone is anchored to the configured Hermes timezone, not the server's.
- **Other useful commands:** `hermes send` (send a message to a configured platform from scripts), `-z PROMPT` (one-shot prompt), `--safe-mode`, `hermes doctor`, `hermes backup`, `hermes gateway install` (systemd service).

## Decision D1 (provisional)
Use **Hermes cron with `no_agent` script jobs** for reminders: zero LLM cost per reminder, restart catch-up up to 2 hours, no custom scheduler. Our `reminder_event` table (`UNIQUE(local_date, slot)`) remains the exactly-once guard in case Hermes fires twice. Fallback remains our own small scheduler if the live test fails.

One consequence to design for: a `no_agent` reminder is not part of the agent conversation, so when you reply "3 eggs and bread" the agent needs a tool (`pending_prompt`) to learn which slot was asked. Hermes may also mirror delivery into the session transcript (the source mentions mirroring); VERIFY.

## Risks found
- "Self-improving" behaviour (skills and memory written by the agent) must be switched off or kept away from nutrition facts; numbers live only in our database.
- Hermes is large. Pin the version and review changelogs before upgrading.

## Still to verify (part 2: live test)
1. Install the `mcp` SDK, register an NutriMate MCP server, and have a Gemini Flash model call `search_foods` and `log_meal` from a one-shot prompt.
2. Tokens per turn and any hidden background model calls.
3. A `no_agent` cron job delivering to Telegram, then a gateway restart, then no duplicate.
4. Telegram session has no terminal/file/web tools and rejects other users.
5. Whether memory and skill-writing can be disabled.

---

# Phase 0, part 2: live results (Hermes 0.19.0, Gemini 2.5 Flash via Google's OpenAI-compatible endpoint)

## What worked end to end
- **Our tools through MCP:** `hermes mcp test nutrimate` connected over stdio and discovered all 6 tools (`search_foods`, `log_meal`, `edit_meal_item`, `delete_meal_item`, `delete_meal`, `get_day_summary`). Needs `mcp==1.26.0` (mcp 2.x renamed `FastMCP` and breaks `nutrimate/mcp_server.py`).
- **Real conversation:** `hermes -t nutrimate -z "For breakfast I had 3 eggs, 2 slices of brown bread and one cup of coffee. Log it as breakfast..."` called our tools and saved the meal. Stored rows matched hand arithmetic from the test food list exactly (3 eggs = 150 g = 214.5 kcal; 2 slices = 56 g = 138.32 kcal; coffee 200 g = 60 kcal; total 412.82 kcal). The model passed only food IDs, quantities and units, never calories.
- **No-agent cron:** a `--no-agent --script` job ran once, wrote its output file, was removed after its single run, and a second `hermes cron tick` did not fire it again. Delivery to Telegram was requested with `--deliver telegram:<id>`; **delivery receipt still to be confirmed by the user** (the run log records the script output, not the Telegram result).
- **`hermes send`** is documented (its `--help`) to deliver to Telegram with only a bot token, no gateway and no LLM. Not yet tested by us.
- **"Empty stdout = silent"** for no-agent jobs: a reminder script can print nothing when the meal is already logged. This implements "don't ask about meals already logged" with no AI call.

## Measurements
- One logging turn (3 model calls, nutrimate toolset only): about **10,000 input and 300 output tokens**. That is the figure to use in the cost model. Nearly all of it is Hermes' system prompt and tool definitions, so the smaller the toolset, the cheaper each turn.

## Problems found
1. **Silent assumptions.** For "chicken curry with rice" (no rice quantity given), the model assumed 1 katori each and did not ask. The pitch wants a question when the information matters. Needs an explicit instruction (system prompt / SOUL.md): ask when a portion is missing for staple items or state each assumption in the reply.
2. **Default toolsets include a terminal.** Always pass `-t nutrimate` (or set `disabled_toolsets`) and verify in the gateway that a Telegram session has no shell, file or web tools.
3. **`mcp` is not installed by default** and must be pinned to the version Hermes expects.

## Still to verify
Gateway run with `TELEGRAM_ALLOWED_USERS` (rejects other users, answers the owner), restart behaviour of a recurring daily job with downtime, whether memory and skill-writing can be turned off, and a Docker image build for the VPS.

---

# Prototype rehearsal (sandbox, same config and instructions as the VPS image; Docker itself not available here)

- `deploy/hermes/config.yaml` restricts Telegram and CLI to our MCP tools. Checked with Hermes' own resolver: the default Telegram toolset includes terminal, file, web, code_execution, browser, cronjob and delegation; with `platform_toolsets: {telegram: [], cli: []}` it resolves to `nutrimate` plus `kanban` only. (`kanban` is a Hermes task-board toolset; no shell access. Left on, noted.)
- 8 MCP tools discovered. The reminder cron job registers with `*/5 * * * *` and reports its next run in +05:30 (timezone config honoured).
- With `SOUL.md`: missing rice quantity now produces a question ("How many katoris of dal and rice?") instead of a silent guess; a complete breakfast logs correctly with its assumptions listed (412.82 kcal on the test foods, same as hand arithmetic); a plain reply ("1 katori dal and 2 roti") after an open dinner check-in was saved as dinner via `pending_prompt`; "skip snack" writes a skipped meal.
- One logging turn: about 11,100 input and 280 output tokens over 3 model calls.
- One transient empty model reply on the free Gemini tier ("skip snacks today"); retries worked. Watch for rate-limit or empty-response errors in the logs.
- Not yet exercised: the container build, the live gateway with `TELEGRAM_ALLOWED_USERS`, delivery of a scheduled reminder through the gateway, restart behaviour.

---

# Saved foods and meals (rehearsal results)

- New tools: `save_food` (basis `estimate` | `label` | `recipe`), `save_meal`, `list_saved_meals`, `log_saved_meal`. 12 tools total.
- An AI estimate is stored once as a food with source `user_estimate`, labelled `llm_estimate` in every meal and report, so the same dish gets the same numbers every time. Label and recipe foods are labelled `label` and `recipe`. Impossible values (negative, over 900 kcal per 100 g) are rejected; macro/calorie mismatches are saved with a warning.
- Live rehearsal (Gemini 2.5 Flash): "palak paneer (150 g) and 2 roti" was logged and the model stated its approximation ("counted as 150 g paneer; spinach, cream and oil not included") after the SOUL.md rule against silently treating one dish as another. "Save this dinner as 'usual dinner'" stored it, and in a fresh session "I had my usual dinner today" logged it with identical numbers.
- Found and fixed: a saved meal logged without a slot became an unslotted meal. The code now infers the slot from local time (04-11 breakfast, 11-15 lunch, 15-19 snack, otherwise dinner) when none is given.
- Known limitation: one-shot `hermes -z` calls have no memory between them; the Telegram gateway keeps conversation history, so "save that" after a log will work there. Verify on the VPS.

## First VPS run (findings)
- `hermes-agent` has no `telegram` extra (pip only warns); the image installs `python-telegram-bot[webhooks]==22.6` directly.
- With `provider: gemini` (Hermes' native Gemini client) a message needing several food lookups produced one merged, unparseable tool call (`{"query":"egg"}{"query":"brown bread"}{"query":"coffee"}`) and the reply was "Response truncated due to output length limit". Using Google's OpenAI-compatible endpoint (`provider: custom`, `api_key: ${GEMINI_API_KEY}`) fixes it: the same message logs correctly.
