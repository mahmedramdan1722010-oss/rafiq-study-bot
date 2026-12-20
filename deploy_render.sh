#!/usr/bin/env bash
# Deploy the Rafiq al-Dirasa bot to Render (free plan) and wire the env vars.
set -u
R="$(cat /home/sandbox/.vault/render-api-key-*/password)"
OWNER_REPO="https://github.com/mahmedramdan1722010-oss/rafiq-study-bot"
NAME="${NAME:-rafiq-study-bot}"
REGION="${REGION:-frankfurt}"
SECRET="${SECRET:-$(head -c 18 /dev/urandom | base64 | tr -dc 'a-zA-Z0-9' | head -c 24)}"
echo "$SECRET" > /tmp/rafiq_webhook_secret.txt

api() { curl -s -H "Authorization: Bearer $R" -H 'Content-Type: application/json' "$@"; }

echo "== owners =="
api https://api.render.com/v1/owners > /tmp/owners.json
OWNER=$(jq -r '.[0].owner.id // .[0].id // empty' /tmp/owners.json)
echo "ownerId=$OWNER  (raw: $(jq -c '.[0] // .' /tmp/owners.json | head -c 200))"
[ -z "$OWNER" ] && { echo "NO OWNER"; exit 1; }

echo "== create service =="
cat > /tmp/svc.json <<JSON
{
  "type": "web_service",
  "name": "$NAME",
  "ownerId": "$OWNER",
  "repo": "$OWNER_REPO",
  "branch": "main",
  "autoDeploy": "yes",
  "serviceDetails": {
    "env": "python",
    "plan": "free",
    "region": "$REGION",
    "healthCheckPath": "/health",
    "envSpecificDetails": {
      "buildCommand": "pip install -r requirements.txt",
      "startCommand": "gunicorn -w 1 --threads 8 -b 0.0.0.0:\$PORT app:app"
    }
  }
}
JSON
api -X POST https://api.render.com/v1/services -d @/tmp/svc.json > /tmp/svc_out.json
SID=$(jq -r '.service.id // empty' /tmp/svc_out.json)
echo "serviceId=$SID"
if [ -z "$SID" ]; then echo "CREATE FAILED:"; cat /tmp/svc_out.json | head -c 800; exit 1; fi
echo "$SID" > /tmp/rafiq_service_id.txt
jq -c '{id:.service.id, name:.service.name, url:.service.serviceDetails.url, dashboard:.service.dashboardUrl}' /tmp/svc_out.json
