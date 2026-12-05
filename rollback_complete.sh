#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo'; exit 1; }
DATA=/var/lib/smart-zhkh
APP=/opt/smart-zhkh
CONF=/etc/systemd/system/smart-zhkh.service.d/90-zhkh-demo-open.conf
BACKUP=$(readlink -f "$DATA/complete-update-last-backup")
[[ -f "$BACKUP/database.db" && -f "$BACKUP/files" ]] || { echo 'No latest update backup'; exit 1; }
systemctl stop smart-zhkh-ai smart-zhkh
trap 'systemctl start smart-zhkh; if [[ $(cat "$BACKUP/ai-active") == 1 ]]; then systemctl start smart-zhkh-ai; fi' EXIT
SAVE="$DATA/pre-latest-rollback-$(date +%Y%m%d-%H%M%S)-$$.db"
python3 - "$DATA/database.db" "$SAVE" <<'PY'
import sqlite3,sys,os
with sqlite3.connect(sys.argv[1]) as a, sqlite3.connect(sys.argv[2]) as b:a.backup(b)
os.chmod(sys.argv[2],0o600)
PY
while IFS= read -r f; do
  if [[ -f "$BACKUP/$f" ]]; then install -m 644 "$BACKUP/$f" "$APP/$f"; else rm -f "$APP/$f"; fi
done < "$BACKUP/files"
rm -f "$DATA/database.db-wal" "$DATA/database.db-shm"
install -m 600 -o smart-zhkh -g smart-zhkh "$BACKUP/database.db" "$DATA/database.db"
if [[ -f "$BACKUP/demo-open.conf" ]]; then install -D -m 644 "$BACKUP/demo-open.conf" "$CONF"; else rm -f "$CONF"; fi
systemctl daemon-reload
echo "Previous code, database and access restored. Current database saved to $SAVE"
