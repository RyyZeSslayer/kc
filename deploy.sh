#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run: sudo bash deploy.sh'; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=/opt/smart-zhkh
DATA=/var/lib/smart-zhkh
[[ -f "$APP/db.py" && -f "$DATA/database.db" && -f /etc/smart-zhkh.env && -s /etc/smart-zhkh-giga.env ]] || { echo 'Existing web and GigaChat installation required.'; exit 1; }
FILES=(app.py db.py cases.py giga.py automation.py events.py reset_db.py prepare_scenario.py static/index.html)
for f in "${FILES[@]}"; do [[ -f "$SRC/$f" ]] || { echo "Missing $f"; exit 1; }; done
# Validate before stopping the service; no dependencies, no config changes.
python3 - "$SRC" <<'PY'
import pathlib,sys,ast
for f in pathlib.Path(sys.argv[1]).glob('*.py'):ast.parse(f.read_text(),filename=str(f))
PY
BACKUP="$DATA/cases-update-backup-$(date +%Y%m%d-%H%M%S)-$$"
install -d -m 700 "$BACKUP" "$BACKUP/static"
for f in "${FILES[@]}"; do [[ ! -f "$APP/$f" ]] || cp -a "$APP/$f" "$BACKUP/$f"; done
cp -a /usr/local/bin/zhkh-reset "$BACKUP/zhkh-reset"
AI=0
if systemctl is-active --quiet smart-zhkh-ai; then AI=1; fi
printf '%s\n' "$AI" > "$BACKUP/ai-active"
# Restore files and DB automatically if deployment fails after backup.
restore(){
  echo 'Deployment failed. Restoring previous files and DB.' >&2
  systemctl stop smart-zhkh-ai smart-zhkh || true
  for f in "${FILES[@]}"; do if [[ -f "$BACKUP/$f" ]]; then install -m 644 "$BACKUP/$f" "$APP/$f"; else rm -f "$APP/$f"; fi; done
  if [[ -f "$BACKUP/database.db" ]]; then
    rm -f "$DATA/database.db-wal" "$DATA/database.db-shm"
    install -m 600 -o smart-zhkh -g smart-zhkh "$BACKUP/database.db" "$DATA/database.db"
  fi
  install -m 755 "$BACKUP/zhkh-reset" /usr/local/bin/zhkh-reset
  systemctl start smart-zhkh || true
  if [[ $AI == 1 ]]; then systemctl start smart-zhkh-ai || true; fi
}
systemctl stop smart-zhkh-ai
systemctl stop smart-zhkh
trap 'systemctl start smart-zhkh || true; if [[ $AI == 1 ]]; then systemctl start smart-zhkh-ai || true; fi' ERR
python3 - "$DATA/database.db" "$BACKUP/database.db" <<'PY'
import sys,sqlite3,os
with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as dest:source.backup(dest)
os.chmod(sys.argv[2],0o600)
PY
trap 'restore' ERR
for f in "${FILES[@]}"; do install -m 644 "$SRC/$f" "$APP/$f"; done
# Preserve current seed, credentials, CA, port and systemd service files.
runuser -u smart-zhkh -- env PYTHONPATH="$APP" ZHKH_DB="$DATA/database.db" python3 - <<'PY'
from db import initialize,read_state,write_state,connect
from cases import migrate
initialize();s=read_state()
if migrate(s['state']):write_state(s['state'],s['revision'])
with connect() as c:
    assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not c.execute('PRAGMA foreign_key_check').fetchall()
print('Migration OK: all existing records preserved.')
PY
cat > /usr/local/bin/zhkh-reset <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run: sudo zhkh-reset'; exit 1; }
AI=0
if systemctl is-active --quiet smart-zhkh-ai; then AI=1; fi
systemctl stop smart-zhkh-ai
systemctl stop smart-zhkh
trap 'systemctl start smart-zhkh; if [[ $AI == 1 ]]; then systemctl start smart-zhkh-ai; fi' EXIT
runuser -u smart-zhkh -- env PYTHONPATH=/opt/smart-zhkh ZHKH_DB=/var/lib/smart-zhkh/database.db python3 /opt/smart-zhkh/reset_db.py --yes
EOF
chmod 755 /usr/local/bin/zhkh-reset
systemctl start smart-zhkh
# If the existing service was on port 80, 8080, or custom, read bind port from ExecStart.
PORT=$(systemctl show smart-zhkh -p ExecStart --value | sed -n 's/.*--bind 0\.0\.0\.0:\([0-9][0-9]*\).*/\1/p' | head -1)
PORT=${PORT:-8080}
python3 - "$PORT" <<'PY'
import sys,time,urllib.request,json
for _ in range(15):
    try:
        with urllib.request.urlopen('http://127.0.0.1:'+sys.argv[1]+'/api/health',timeout=2) as r:
            if json.load(r).get('status')=='ok':break
    except (OSError,ValueError):time.sleep(1)
else:sys.exit('Health check failed')
PY
systemctl start smart-zhkh-ai
systemctl is-active --quiet smart-zhkh-ai
ln -sfn "$BACKUP" "$DATA/cases-update-last-backup"
trap - ERR
printf '\nUpdated. SQLite and credentials preserved. Backup: %s\n' "$BACKUP"
echo 'Refresh the site. AI log: sudo journalctl -u smart-zhkh-ai -f'
