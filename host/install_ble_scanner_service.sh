#!/usr/bin/env bash
set -euo pipefail

# One-command installer for the Arduino UNO Q Host BLE Scanner (hci0 -> port 7000)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${SUDO_USER:-$(whoami)}"

echo "[1/4] Enabling Bluetooth adapter (hci0)..."
sudo systemctl enable --now bluetooth
sudo bluetoothctl power on || true

echo "[2/4] Preparing Python venv + bleak in $SCRIPT_DIR/.venv..."
if [ ! -d "$SCRIPT_DIR/.venv" ]; then
  python3 -m venv "$SCRIPT_DIR/.venv"
fi
"$SCRIPT_DIR/.venv/bin/pip" install --quiet --upgrade bleak

echo "[3/4] Installing systemd service gate-ble-scanner.service..."
sudo tee /etc/systemd/system/gate-ble-scanner.service >/dev/null <<EOF
[Unit]
Description=Arduino UNO Q Gate Host BLE Scanner
After=bluetooth.target network.target

[Service]
Type=simple
User=${APP_USER}
WorkingDirectory=${SCRIPT_DIR}
ExecStart=${SCRIPT_DIR}/.venv/bin/python ${SCRIPT_DIR}/host_ble_scanner.py --all-devices
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "[4/4] Starting gate-ble-scanner.service..."
sudo systemctl daemon-reload
sudo systemctl enable --now gate-ble-scanner
sudo systemctl status gate-ble-scanner --no-pager -n 15
