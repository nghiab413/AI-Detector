#!/usr/bin/env bash
set -euo pipefail

SECRET_DIR="secrets"
mkdir -p "$SECRET_DIR"

gen_secret() {
  local name="$1"
  local value="$2"
  local target="$SECRET_DIR/$name"
  if [[ ! -f "$target" ]]; then
    printf "%s" "$value" > "$target"
    chmod 600 "$target"
    echo "[secrets] Created $target"
  else
    echo "[secrets] Exists $target (skipping)"
  fi
}

gen_hex() {
  openssl rand -hex 32
}

gen_secret "db_password" "$(gen_hex)"
gen_secret "redis_password" "$(gen_hex)"
gen_secret "jwt_secret" "$(gen_hex)"
gen_secret "rustfs_root_user" "rustfsrootdev"
gen_secret "rustfs_root_password" "$(gen_hex)"
gen_secret "rustfs_app_access_key" "aidetectorappdev"
gen_secret "rustfs_app_secret_key" "$(gen_hex)"
gen_secret "deepseek_api_key" "replace-with-deepseek-api-key"
gen_secret "oauth_google_client_secret" "dev-oauth-google-unconfigured"
gen_secret "oauth_facebook_app_secret" "dev-oauth-facebook-unconfigured"

echo "[secrets] Local dev secrets ready in $SECRET_DIR/ (gitignored)"
