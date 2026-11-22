#!/usr/bin/env bash
set -euo pipefail

echo "[1/4] Validating Nginx configuration syntax (nginx -t)..."
docker compose exec -T nginx nginx -t

echo "[2/4] Checking HTTP -> HTTPS redirect on port 80..."
HTTP_HEADERS=$(curl -sS -I http://localhost/api/v1/health)
echo "$HTTP_HEADERS" | grep -E "^HTTP/1\.[01] 301"
echo "$HTTP_HEADERS" | grep -i "^Location: https://"

echo "[3/4] Checking HTTPS health endpoint & security headers on port 443..."
HTTPS_HEADERS=$(curl -skS -D - -o /tmp/health_body.json https://localhost/api/v1/health)
echo "$HTTPS_HEADERS" | grep -E "^HTTP/(1\.[01]|2) 200"
echo "$HTTPS_HEADERS" | grep -i "^Strict-Transport-Security:"
echo "$HTTPS_HEADERS" | grep -i "^Content-Security-Policy:"
echo "$HTTPS_HEADERS" | grep -i "^X-Content-Type-Options: nosniff"
echo "$HTTPS_HEADERS" | grep -i "^X-Frame-Options: DENY"
echo "$HTTPS_HEADERS" | grep -i "^Referrer-Policy:"
if echo "$HTTPS_HEADERS" | grep -iE "^Server:.*nginx/[0-9]"; then
  echo "ERROR: Nginx version leaked in Server header!" >&2
  exit 1
fi
cat /tmp/health_body.json && echo ""

echo "[4/4] Checking unknown path returns 404..."
STATUS_404=$(curl -skS -o /dev/null -w "%{http_code}" https://localhost/internal-forbidden-path)
if [[ "$STATUS_404" != "404" ]]; then
  echo "ERROR: Expected 404 for unknown path, got $STATUS_404" >&2
  exit 1
fi

echo "[OK] All Nginx config & security header checks passed."
