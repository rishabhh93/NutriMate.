FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

# Versions are pinned on purpose: hermes-agent 0.19.0 needs mcp 1.26.0 (mcp 2.x breaks FastMCP).
# python-telegram-bot is what the Telegram adapter imports (hermes-agent has no "telegram" extra).
RUN pip install "hermes-agent==0.19.0" "mcp==1.26.0" "python-telegram-bot[webhooks]==22.6"

RUN useradd -m -u 1000 nutri && mkdir -p /data && chown nutri:nutri /data
WORKDIR /app
COPY nutrimate ./nutrimate
COPY deploy ./deploy
RUN chmod +x /app/deploy/entrypoint.sh

ENV PYTHONPATH=/app HERMES_HOME=/data/hermes NUTRIMATE_DB=/data/nutrimate.db
USER nutri

# Healthy = the gateway process is alive.
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s --retries=3 \
  CMD python -c "import glob,sys; sys.exit(0 if any(b'gateway' in open(p,'rb').read() for p in glob.glob('/proc/[0-9]*/cmdline') if b'hermes' in open(p,'rb').read()) else 1)"

ENTRYPOINT ["/app/deploy/entrypoint.sh"]
