#!/bin/sh
set -eu

export DATA_FOLDER="${AUTOMATON_APP_DATA_DIR:-./data}/vaultwarden"
mkdir -p "$DATA_FOLDER"

export ROCKET_ADDRESS=0.0.0.0
export ROCKET_PORT=8080
export SIGNUPS_ALLOWED="${SIGNUPS_ALLOWED:-false}"

if [ -n "${DOMAIN:-}" ]; then export DOMAIN="$DOMAIN"; fi
if [ -n "${ADMIN_TOKEN:-}" ]; then export ADMIN_TOKEN="$ADMIN_TOKEN"; fi
if [ -n "${SMTP_HOST:-}" ]; then
  export SMTP_HOST="$SMTP_HOST"
  export SMTP_PORT="${SMTP_PORT:-587}"
  if [ -n "${SMTP_FROM:-}" ]; then export SMTP_FROM="$SMTP_FROM"; fi
  if [ -n "${SMTP_USERNAME:-}" ]; then export SMTP_USERNAME="$SMTP_USERNAME"; fi
  if [ -n "${SMTP_PASSWORD:-}" ]; then export SMTP_PASSWORD="$SMTP_PASSWORD"; fi
fi

exec /vaultwarden
