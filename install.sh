#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 ]]; then echo 'Run: sudo bash install.sh'; exit 1; fi
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=/opt/smart-zhkh
DATA=/var/lib/smart-zhkh
ENV=/etc/smart-zhkh.env
PORT="${PORT:-8080}"
if [[ ! "$PORT" =~ ^[0-9]+$ ]] || (( PORT < 1 || PORT > 65535 )); then echo 'Invalid PORT'; exit 1; fi
if ! command -v gunicorn >/dev/null || ! command -v python3 >/dev/null; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 gunicorn tzdata
fi
if ! id smart-zhkh >/dev/null 2>&1; then useradd --system --no-create-home --shell /usr/sbin/nologin smart-zhkh; fi
install -d -m 755 "$APP" "$APP/static"
install -d -m 700 -o smart-zhkh -g smart-zhkh "$DATA"
if [[ "$SRC" != "$APP" ]]; then
  install -m 644 "$SRC"/{app.py,db.py,mail_worker.py,mail_delivery.py,reset_db.py,seed.json} "$APP/"
  install -m 644 "$SRC/static/index.html" "$APP/static/index.html"
fi
if [[ ! -f "$ENV" ]]; then
  umask 077
  PASS="$(python3 -c 'import secrets; print(secrets.token_urlsafe(15))')"
  printf 'ZHKH_DB=%s/database.db\nZHKH_USER=zhkh\nZHKH_PASSWORD=%s\n' "$DATA" "$PASS" > "$ENV"
fi
chmod 600 "$ENV"
GUNICORN="$(command -v gunicorn)"
# On reruns the existing SQLite database and password are retained.
cat > /etc/systemd/system/smart-zhkh.service <<EOF
[Unit]
Description=Smart ZHKH web application
After=network.target

[Service]
Type=simple
User=smart-zhkh
Group=smart-zhkh
WorkingDirectory=$APP
EnvironmentFile=$ENV
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=$GUNICORN --bind 0.0.0.0:$PORT --workers 1 --threads 2 --timeout 90 --access-logfile - app:application
Restart=on-failure
RestartSec=2
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DATA
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/smart-zhkh-pop.service <<EOF
[Unit]
Description=Smart ZHKH incoming mail
After=network-online.target

[Service]
Type=oneshot
User=smart-zhkh
Group=smart-zhkh
WorkingDirectory=$APP
EnvironmentFile=$ENV
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 $APP/mail_worker.py
TimeoutStartSec=90
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DATA
UMask=0077
EOF
cat > /etc/systemd/system/smart-zhkh-pop.timer <<'EOF'
[Unit]
Description=Check the Smart ZHKH POP3 mailbox

[Timer]
OnBootSec=1min
OnUnitInactiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
cat > /usr/local/bin/zhkh-reset <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 ]]; then echo 'Run: sudo zhkh-reset'; exit 1; fi
# Stop writes while making a backup and restoring the initial dataset.
pop_active=false
if systemctl is-active --quiet smart-zhkh-pop.timer; then pop_active=true; fi
systemctl stop smart-zhkh smart-zhkh-pop.timer smart-zhkh-pop.service
trap 'systemctl start smart-zhkh; if $pop_active; then systemctl start smart-zhkh-pop.timer; fi' EXIT
runuser -u smart-zhkh -- env ZHKH_DB=/var/lib/smart-zhkh/database.db python3 /opt/smart-zhkh/reset_db.py --yes
EOF
chmod 755 /usr/local/bin/zhkh-reset
systemctl daemon-reload
systemctl enable smart-zhkh
systemctl restart smart-zhkh
systemctl enable --now smart-zhkh-pop.timer
# Wait for the worker to initialize the SQLite tables.
python3 - "$PORT" <<'PY'
import sys,time,urllib.request
for _ in range(30):
    try:
        with urllib.request.urlopen('http://127.0.0.1:'+sys.argv[1]+'/api/health',timeout=2) as r:
            if r.status==200:break
    except OSError:time.sleep(1)
else:sys.exit('Startup failed. Run: sudo journalctl -u smart-zhkh -n 50 --no-pager')
PY
printf '\nInstallation complete.\nOpen: http://YOUR_SERVER_IP:%s/\nLogin details:\n' "$PORT"
grep -E '^ZHKH_(USER|PASSWORD)=' "$ENV"
printf '\nIf UFW is active: sudo ufw allow %s/tcp\nIf your hosting panel has a firewall, open TCP %s there too.\nReset: sudo zhkh-reset\nService: sudo systemctl status smart-zhkh\n' "$PORT" "$PORT"
