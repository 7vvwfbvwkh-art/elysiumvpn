#!/usr/bin/env bash
# Автообновление Elysium VPN: если в GitHub появились изменения — скачать и перезапустить бота.
# Запускается по расписанию (cron), вручную: bash /opt/elysiumvpn/update.sh
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/elysiumvpn}"
LOG="${LOG:-/var/log/elysiumvpn-update.log}"

exec 9>/run/elysiumvpn-update.lock
flock -n 9 || exit 0          # уже идёт обновление

cd "$APP_DIR"
git fetch -q origin main
LOCAL=$(git rev-parse HEAD)
REMOTE=$(git rev-parse origin/main)
[[ "$LOCAL" == "$REMOTE" ]] && exit 0

{
  echo "=== $(date '+%F %T') обновление ${LOCAL:0:7} → ${REMOTE:0:7}"
  git log --oneline "$LOCAL..$REMOTE"
  # .env, servers.json и data/ не в git — они не затрагиваются
  git reset -q --hard origin/main
  docker compose up -d --build 2>&1 | tail -5
  echo "=== готово"
} >>"$LOG" 2>&1
