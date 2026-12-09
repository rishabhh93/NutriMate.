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
