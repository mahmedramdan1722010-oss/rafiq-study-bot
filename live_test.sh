#!/usr/bin/env bash
# Set the bot token on Render, redeploy, verify the webhook, and run the live end-to-end test.
set -u
R="$(cat /home/sandbox/.vault/render-api-key-2f3f6a/password)"
SID="$(cat /tmp/rafiq_service_id.txt)"
SEC="$(cat /tmp/rafiq_webhook_secret.txt)"
TGSEC="$(cat /tmp/rafiq_tg_secret.txt)"
BOT="$(cat /home/sandbox/.vault/telegram-bot-token-rafiq*/password)"
BASE="https://rafiq-study-bot.onrender.com"

echo "== 1. merge env vars (keep existing, add BOT_TOKEN) =="
curl -s -H "Authorization: Bearer $R" "https://api.render.com/v1/services/$SID/env-vars?limit=50" \
  | jq --arg t "$BOT" '[.[] | {key: .envVar.key, value: .envVar.value}] + [{key:"BOT_TOKEN", value:$t}] | unique_by(.key)' > /tmp/env2.json
curl -s -X PUT -H "Authorization: Bearer $R" -H 'Content-Type: application/json' \
  "https://api.render.com/v1/services/$SID/env-vars" -d @/tmp/env2.json \
  | jq -c '[.[] | .envVar.key]'

echo "== 2. deploy =="
curl -s -X POST -H "Authorization: Bearer $R" -H 'Content-Type: application/json' \
  "https://api.render.com/v1/services/$SID/deploys" -d '{"clearCache":"clear"}' | jq -c '{id:.id,status:.status}'
for i in $(seq 1 5); do
  sleep 18
  st=$(curl -s -H "Authorization: Bearer $R" "https://api.render.com/v1/services/$SID/deploys?limit=1" | jq -r '.[0].deploy.status')
  echo "  $(date +%H:%M:%S) $st"
  case "$st" in live|build_failed|update_failed|canceled) break;; esac
done

echo "== 3. health =="
curl -s -m 90 "$BASE/health"; echo

echo "== 4. getMe =="
curl -s "https://api.telegram.org/bot$BOT/getMe" | jq -c '.result | {id, username, first_name}'

echo "== 5. webhook info =="
curl -s "https://api.telegram.org/bot$BOT/getWebhookInfo" \
  | jq -c '.result | {url, pending_update_count, last_error_message, last_error_date, allowed_updates}'
