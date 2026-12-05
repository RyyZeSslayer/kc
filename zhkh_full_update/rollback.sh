#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run: sudo bash rollback.sh'; exit 1; }
APP=/opt/smart-zhkh; DATA=/var/lib/smart-zhkh
B=$(readlink -f "$DATA/cases-update-last-backup")
[[ -f "$B/database.db" && -f "$B/app.py" ]] || { echo 'Backup not found'; exit 1; }
# Keep a copy of the newer DB before rollback; rollback restores pre-update DB.
read -r -p 'Rollback restores pre-update DB (new changes saved separately). Continue? [y/N] ' ans
[[ $ans == y || $ans == Y ]] || exit 1
systemctl stop smart-zhkh-ai smart-zhkh
python3 - "$DATA/database.db" "$DATA/before-rollback-$(date +%Y%m%d-%H%M%S).db" <<'PY'
import sys,sqlite3,os
with sqlite3.connect(sys.argv[1]) as s,sqlite3.connect(sys.argv[2]) as d:s.backup(d)
os.chmod(sys.argv[2],0o600)
PY
for f in app.py db.py cases.py giga.py automation.py events.py reset_db.py prepare_scenario.py static/index.html; do if [[ -f "$B/$f" ]]; then install -m 644 "$B/$f" "$APP/$f"; else rm -f "$APP/$f"; fi; done
rm -f "$DATA/database.db-wal" "$DATA/database.db-shm"
install -m 600 -o smart-zhkh -g smart-zhkh "$B/database.db" "$DATA/database.db"
install -m 755 "$B/zhkh-reset" /usr/local/bin/zhkh-reset
systemctl start smart-zhkh
if [[ $(cat "$B/ai-active") == 1 ]]; then systemctl start smart-zhkh-ai; fi
echo 'Previous version restored.'
