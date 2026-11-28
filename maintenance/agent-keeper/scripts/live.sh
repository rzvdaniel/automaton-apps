set -eu

# Read the live metadata and last 200 log lines of an active agent run.
# AK_USER and AK_RUN_ID are provided by keeper.py (validated and shell-quoted).
HOME_DIR="$(getent passwd "$AK_USER" 2>/dev/null | cut -d: -f6 || true)"
if [ -z "$HOME_DIR" ]; then
  HOME_DIR="/home/$AK_USER"
fi

RUN_DIR="$HOME_DIR/agent-runs"
META_FILE="$RUN_DIR/$AK_RUN_ID.json"
LOG_FILE="$RUN_DIR/$AK_RUN_ID.log"

printf '%s\n' '---META---'
if [ -r "$META_FILE" ]; then
  head -c 65536 "$META_FILE"
  printf '\n'
fi
printf '%s\n' '---LOG---'
if [ -r "$LOG_FILE" ]; then
  tail -n 200 "$LOG_FILE"
fi
