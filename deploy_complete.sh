#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run: sudo bash deploy_complete.sh'; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=/opt/smart-zhkh
DATA=/var/lib/smart-zhkh
CONF=/etc/systemd/system/smart-zhkh.service.d/90-zhkh-demo-open.conf
FILES=(app.py db.py cases.py giga.py seed.json extend_seed.py test_demo.py test_workflow.py test_review.py test_latest.py test_complete.py static/index.html)
[[ -f "$APP/cases.py" && -f "$APP/db.py" && -f "$DATA/database.db" && -s /etc/smart-zhkh.env && -s /etc/smart-zhkh-giga.env && -x /usr/local/bin/zhkh-reset ]] || { echo 'Existing v3.0 server required.'; exit 1; }
for f in "${FILES[@]}"; do [[ -s "$SRC/$f" ]] || { echo "Missing $f"; exit 1; }; done
# Fail before making changes if a teammate has modified the known server code.
python3 - "$SRC" "$APP" <<'PY'
import sys,pathlib,ast,json,hashlib
src,app=map(pathlib.Path,sys.argv[1:]);known=json.loads((src/'compatible_hashes.json').read_text())
for f,allowed in known.items():
    p=app/f
    if not p.exists():sys.exit('Missing installed file: '+f)
    h=hashlib.sha256(p.read_bytes()).hexdigest()
    new=hashlib.sha256((src/f).read_bytes()).hexdigest()
    if h not in allowed+[new]:sys.exit('Installed '+f+' has local edits. No changes applied; merge those edits first.')
for f in src.glob('*.py'):ast.parse(f.read_text(),filename=str(f))
assert len(json.loads((src/'seed.json').read_text())['appeals'])==60
PY
BACKUP="$DATA/complete-update-backup-$(date +%Y%m%d-%H%M%S)-$$"
install -d -m 700 "$BACKUP" "$BACKUP/static"
for f in "${FILES[@]}"; do [[ ! -f "$APP/$f" ]] || cp -a "$APP/$f" "$BACKUP/$f"; done
[[ ! -f "$CONF" ]] || cp -a "$CONF" "$BACKUP/demo-open.conf"
printf '%s\n' "${FILES[@]}" > "$BACKUP/files"
AI=0
if systemctl is-active --quiet smart-zhkh-ai; then AI=1; fi
printf '%s\n' "$AI" > "$BACKUP/ai-active"
# All writes happen with both services stopped. Backups never contain the API key.
start_previous(){ systemctl start smart-zhkh || true; if [[ $AI == 1 ]]; then systemctl start smart-zhkh-ai || true; fi; }
trap 'start_previous' ERR
systemctl stop smart-zhkh-ai
systemctl stop smart-zhkh
python3 - "$DATA/database.db" "$BACKUP/database.db" <<'PY'
import sys,sqlite3,os,json
with sqlite3.connect(sys.argv[1],timeout=15) as a, sqlite3.connect(sys.argv[2]) as b:
    assert json.loads(a.execute('SELECT payload FROM state_meta WHERE id=1').fetchone()[0])['meta']['dataType']=='synthetic', 'Only synthetic data allowed'
    a.backup(b)
os.chmod(sys.argv[2],0o600)
PY
restore(){
  trap - ERR
  echo 'Update failed. Restoring files and previous database.' >&2
  systemctl stop smart-zhkh-ai smart-zhkh || true
  for f in "${FILES[@]}"; do if [[ -f "$BACKUP/$f" ]]; then install -m 644 "$BACKUP/$f" "$APP/$f"; else rm -f "$APP/$f"; fi; done
  rm -f "$DATA/database.db-wal" "$DATA/database.db-shm"
  install -m 600 -o smart-zhkh -g smart-zhkh "$BACKUP/database.db" "$DATA/database.db"
  if [[ -f "$BACKUP/demo-open.conf" ]]; then install -D -m 644 "$BACKUP/demo-open.conf" "$CONF"; else rm -f "$CONF"; fi
  systemctl daemon-reload
  start_previous
}
trap 'restore' ERR
for f in "${FILES[@]}"; do install -m 644 "$SRC/$f" "$APP/$f"; done
runuser -u smart-zhkh -- env PYTHONPATH="$APP" ZHKH_DB="$DATA/database.db" python3 "$APP/extend_seed.py"
install -d -m 755 "$(dirname "$CONF")"
printf '[Service]\nEnvironment=ZHKH_DEMO_OPEN=1\n' > "$CONF"
systemctl daemon-reload
systemctl start smart-zhkh
PORT=$(systemctl show smart-zhkh -p ExecStart --value | sed -n 's/.*--bind 0\.0\.0\.0:\([0-9][0-9]*\).*/\1/p' | head -1)
PORT=${PORT:-8080}
python3 - "$PORT" <<'PY'
import sys,time,urllib.request,json
url='http://127.0.0.1:'+sys.argv[1]
for _ in range(15):
    try:
        with urllib.request.urlopen(url+'/api/state',timeout=3) as r:
            data=json.load(r)
            if data['user']['role']=='admin' and len(data['state']['appeals'])>=60:break
    except (OSError,ValueError,KeyError):pass
    time.sleep(1)
else:sys.exit('Anonymous API check failed')
print('Anonymous API OK; appeals:',len(data['state']['appeals']))
PY
if [[ $AI == 1 ]]; then systemctl start smart-zhkh-ai; systemctl is-active --quiet smart-zhkh-ai; fi
ln -sfn "$BACKUP" "$DATA/complete-update-last-backup"
trap - ERR
printf '\nUpdated. Backup: %s\n' "$BACKUP"
echo 'Reset to 60 appeals: sudo zhkh-reset'
echo 'Full navigation, new appeals, settings and renewed prescriptions.'
echo 'After the presentation: sudo bash demo_access.sh off'
