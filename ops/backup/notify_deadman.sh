#!/usr/bin/env bash
set -euo pipefail

# Call after verified daily backup completes.
# Expects HEALTHCHECKS_PING_URL (optional) and/or TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID.

STATUS="${1:-ok}"
DETAIL="${2:-daily backup verified}"

if [[ "$STATUS" == "ok" ]]; then
  if [[ -n "${HEALTHCHECKS_PING_URL:-}" ]]; then
    curl -fsS --max-time 10 --retry 2 "$HEALTHCHECKS_PING_URL" >/dev/null
  fi
else
  if [[ -n "${HEALTHCHECKS_PING_URL:-}" ]]; then
    curl -fsS --max-time 10 "${HEALTHCHECKS_PING_URL%/}/fail" >/dev/null || true
  fi
  if [[ -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_CHAT_ID:-}" ]]; then
    curl -fsS --max-time 10 -X POST \
      "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      -H "Content-Type: application/json" \
      -d "{\"chat_id\":\"${TELEGRAM_CHAT_ID}\",\"text\":\"【衡见备份失败】${DETAIL}\"}" >/dev/null || true
  fi
fi
