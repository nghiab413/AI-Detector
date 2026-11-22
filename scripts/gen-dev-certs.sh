#!/usr/bin/env bash
set -euo pipefail

CERT_DIR="nginx/certs"
mkdir -p "$CERT_DIR"

if [[ -f "$CERT_DIR/localhost.crt" && -f "$CERT_DIR/localhost.key" ]]; then
  echo "[certs] Self-signed dev certificates already exist in $CERT_DIR"
  exit 0
fi

openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout "$CERT_DIR/localhost.key" \
  -out "$CERT_DIR/localhost.crt" \
  -subj "/CN=localhost/O=AIDetector Dev" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

chmod 600 "$CERT_DIR/localhost.key"
chmod 644 "$CERT_DIR/localhost.crt"
echo "[certs] Generated self-signed TLS certificate in $CERT_DIR"
