#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo'; exit 1; }
case "${1:-}" in on) VALUE=1;; off) VALUE=0;; *) echo 'Usage: sudo bash demo_access.sh on|off'; exit 1;; esac
DIR=/etc/systemd/system/smart-zhkh.service.d
install -d -m 755 "$DIR"
printf '[Service]\nEnvironment=ZHKH_DEMO_OPEN=%s\n' "$VALUE" > "$DIR/90-zhkh-demo-open.conf"
systemctl daemon-reload
systemctl restart smart-zhkh
systemctl is-active --quiet smart-zhkh
echo "Anonymous synthetic access: $1. Existing passwords and AI settings unchanged."
