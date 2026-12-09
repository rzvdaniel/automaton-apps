#!/bin/sh
set -eu

export DATA_FOLDER="${AUTOMATON_APP_DATA_DIR:-./data}/vaultwarden"
mkdir -p "$DATA_FOLDER"

export ROCKET_ADDRESS=0.0.0.0
export ROCKET_PORT="${AUTOMATON_PORT:-8080}"
export WEB_VAULT_FOLDER=/web-vault
export SIGNUPS_ALLOWED="${SIGNUPS_ALLOWED:-false}"

case "${DOMAIN:-}" in
  ""|*"{{"*) unset DOMAIN ;;
  http://*|https://*) export DOMAIN ;;
  *) export DOMAIN="https://$DOMAIN" ;;
esac
if [ -n "${ADMIN_TOKEN:-}" ]; then export ADMIN_TOKEN="$ADMIN_TOKEN"; fi

exec /vaultwarden
