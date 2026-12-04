#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu 22.04/24.04 VPS. Run as root:
#   bash setup.sh
set -euo pipefail

APP=/opt/bms-pcx-watcher
mkdir -p "$APP"
cp watcher.py requirements.txt "$APP"/
cd "$APP"

apt-get update -y
apt-get install -y python3 python3-venv python3-pip

python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/playwright install --with-deps chromium

# Alert channel (ntfy topic)
if [ ! -f "$APP/.env" ]; then
  read -rp "ntfy topic (e.g. YOUR-PRIVATE-TOPIC): " TOPIC
  printf 'NTFY_TOPIC=%s\n' "$TOPIC" > "$APP/.env"
  chmod 600 "$APP/.env"
fi

cat > /etc/systemd/system/bms-pcx-watcher.service <<EOF
[Unit]
Description=BookMyShow PCX seat watcher
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$APP
EnvironmentFile=$APP/.env
ExecStart=$APP/venv/bin/python $APP/watcher.py
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF

echo "== Test run (one check) =="
set -a; . "$APP/.env"; set +a
./venv/bin/python watcher.py --once || true

systemctl daemon-reload
systemctl enable --now bms-pcx-watcher
echo "== Running. Logs: journalctl -u bms-pcx-watcher -f =="
