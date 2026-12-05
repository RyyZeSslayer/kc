#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run: sudo bash rollback_frontend.sh'; exit 1; }
APP=/opt/smart-zhkh
BACKUP=/var/lib/smart-zhkh/frontend-merge-last-backup
[[ -s "$BACKUP/cases.py" && -s "$BACKUP/static/index.html" ]] || { echo 'Backup not found'; exit 1; }
install -m 644 "$BACKUP/cases.py" "$APP/cases.py"
install -m 644 "$BACKUP/static/index.html" "$APP/static/index.html"
systemctl restart smart-zhkh
systemctl is-active smart-zhkh
printf 'Code restored. Current SQLite and AI worker preserved.\n'
