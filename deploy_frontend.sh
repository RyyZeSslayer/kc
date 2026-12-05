#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run: sudo bash deploy_frontend.sh'; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=/opt/smart-zhkh
DATA=/var/lib/smart-zhkh
[[ -f "$APP/cases.py" && -f "$APP/static/index.html" && -f "$DATA/database.db" ]] || { echo 'Existing v3.0 installation required.'; exit 1; }
for f in cases.py static/index.html; do [[ -s "$SRC/$f" ]] || { echo "Missing $f"; exit 1; }; done
# Refuse to overwrite unknown server-side changes by teammates.
BASE=fb873b5542ed29b4b45adfa4220c2e133e26f972c175f4014856affc5fd7045b
CURRENT=$(sha256sum "$APP/cases.py" | awk '{print $1}')
NEW=$(sha256sum "$SRC/cases.py" | awk '{print $1}')
if [[ "$CURRENT" != "$BASE" && "$CURRENT" != "$NEW" ]]; then
  echo 'cases.py differs from the original v3.0. Stop: merge server-side changes before deployment.' >&2
  exit 1
fi
python3 - "$SRC/cases.py" <<'PY'
import ast,sys,pathlib
ast.parse(pathlib.Path(sys.argv[1]).read_text())
PY
BACKUP="$DATA/frontend-merge-backup-$(date +%Y%m%d-%H%M%S)-$$"
install -d -m 700 "$BACKUP" "$BACKUP/static"
cp -a "$APP/cases.py" "$BACKUP/cases.py"
cp -a "$APP/static/index.html" "$BACKUP/static/index.html"
PORT=$(systemctl show smart-zhkh -p ExecStart --value | sed -n 's/.*--bind 0\.0\.0\.0:\([0-9][0-9]*\).*/\1/p' | head -1)
PORT=${PORT:-8080}
python3 - "$DATA/database.db" "$BACKUP/database.db" <<'PY'
import sqlite3,sys,os
with sqlite3.connect(sys.argv[1],timeout=15) as a, sqlite3.connect(sys.argv[2]) as b:a.backup(b)
os.chmod(sys.argv[2],0o600)
PY
restore(){
  trap - ERR
  echo 'Update failed. Restoring previous code; working database unchanged.' >&2
  install -m 644 "$BACKUP/cases.py" "$APP/cases.py"
  install -m 644 "$BACKUP/static/index.html" "$APP/static/index.html"
  systemctl restart smart-zhkh || true
}
trap 'restore' ERR
# Only these two files change. Keep the existing AI worker and SQLite running.
install -m 644 "$SRC/cases.py" "$APP/cases.py.new"
install -m 644 "$SRC/static/index.html" "$APP/static/index.html.new"
mv -f "$APP/cases.py.new" "$APP/cases.py"
mv -f "$APP/static/index.html.new" "$APP/static/index.html"
systemctl restart smart-zhkh
python3 - "$PORT" <<'PY'
import sys,time,urllib.request,json
for _ in range(12):
    try:
        with urllib.request.urlopen('http://127.0.0.1:'+sys.argv[1]+'/api/health',timeout=2) as r:
            if json.load(r).get('status')=='ok':break
    except (OSError,ValueError):time.sleep(1)
else:sys.exit('Health check failed')
PY
systemctl is-active --quiet smart-zhkh
ln -sfn "$BACKUP" "$DATA/frontend-merge-last-backup"
trap - ERR
printf '\nUpdated. SQLite, GigaChat and settings preserved.\nBackup: %s\nRefresh the site (Ctrl+F5).\n' "$BACKUP"
systemctl is-active smart-zhkh smart-zhkh-ai || true
