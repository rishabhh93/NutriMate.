#!/bin/sh
# Run on the VPS after every deploy:  cd ~/nutrimate && sh deploy/smoke.sh
# Checks that the bot runs the code that is on GitHub main, the database is healthy, and the
# tools work (on a copy of the database). Prints PASS/FAIL; exit code 1 if anything failed.
set -u
cd "$(dirname "$0")/.." || exit 1
C="docker compose -f deploy/docker-compose.yml"
fails=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; fails=$((fails + 1)); }

git fetch -q origin main 2>/dev/null
if [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ]; then pass "checkout is origin/main ($(git rev-parse --short HEAD))"
else fail "checkout $(git rev-parse --short HEAD) is not origin/main $(git rev-parse --short origin/main): run git pull"; fi

h() { find nutrimate deploy -type f \( -name '*.py' -o -name '*.sql' -o -name '*.md' -o -name '*.yaml' -o -name '*.sh' \) \
      -not -path '*/__pycache__/*' | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-12; }
host=$(h)
cont=$($C exec -T nutrimate sh -c "cd /app && find nutrimate deploy -type f \( -name '*.py' -o -name '*.sql' -o -name '*.md' -o -name '*.yaml' -o -name '*.sh' \) -not -path '*/__pycache__/*' | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-12" 2>/dev/null)
if [ -n "$cont" ] && [ "$host" = "$cont" ]; then pass "running container has this code ($host)"
else fail "running container code ($cont) differs from checkout ($host): run docker compose ... up -d --build"; fi

if $C exec -T nutrimate sh -c 'cmp -s /app/deploy/hermes/SOUL.md "$HERMES_HOME/SOUL.md"'; then pass "bot instructions (SOUL.md) are current"
else fail "SOUL.md in use differs from the image: restart the container"; fi

reset=$($C exec -T nutrimate python -c "from gateway.config import load_gateway_config as l; p = l().default_reset_policy; print(p.mode, p.at_hour)" 2>/dev/null | tail -1)
if [ "$reset" = "daily 4" ]; then pass "chat resets daily at 04:00 (keeps model calls small)"
else fail "chat reset policy is '${reset:-unknown}', expected 'daily 4' (deploy/hermes/config.yaml session_reset)"; fi

# Docker's first health check runs ~60 s after a (re)start (Dockerfile HEALTHCHECK), so right after
# `up -d` the status is "starting". Wait for a real answer instead of failing on it.
wait_max=${HEALTH_WAIT:-120}; waited=0
health=$(docker inspect --format '{{.State.Health.Status}}' "$($C ps -q nutrimate)" 2>/dev/null)
[ "$health" = "starting" ] && echo "....  waiting for container health (starting, up to ${wait_max}s)"
while [ "$health" = "starting" ] && [ "$waited" -lt "$wait_max" ]; do
  sleep 5; waited=$((waited + 5))
  health=$(docker inspect --format '{{.State.Health.Status}}' "$($C ps -q nutrimate)" 2>/dev/null)
done
after=""; [ "$waited" -gt 0 ] && after=" (after ${waited}s)"
if [ "$health" = "healthy" ]; then pass "container healthy$after"
else fail "container health: ${health:-unknown}$after"; fi

if $C exec -T nutrimate hermes cron list 2>/dev/null | grep -q nm_reminders; then pass "reminder job nm_reminders registered"
else fail "reminder job nm_reminders missing"; fi

$C exec -T nutrimate python -m nutrimate.smoke || fails=$((fails + 1))

errs=$($C logs --tail 300 nutrimate 2>&1 | grep -ciE 'traceback|error')
[ "$errs" -eq 0 ] && pass "no errors in the last 300 log lines" \
  || echo "WARN  $errs error lines in recent logs: $C logs --tail 300 nutrimate | grep -iE 'traceback|error'"

echo
[ "$fails" -eq 0 ] && echo "ALL GOOD" || echo "$fails check(s) FAILED"
[ "$fails" -eq 0 ]
