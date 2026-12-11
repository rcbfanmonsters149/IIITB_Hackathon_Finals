#!/usr/bin/env bash
set -euo pipefail

# One-command installer for the Arduino UNO Q Host BLE Scanner (hci0 -> port 7000)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${SUDO_USER:-$(whoami)}"

echo "[1/4] Enabling Bluetooth adapter (hci0)..."
sudo systemctl enable --now bluetooth
sudo bluetoothctl power on || true

echo "[2/4] Preparing Python + bleak in $SCRIPT_DIR..."
PYTHON_BIN=""
if python3 -c "import bleak" >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  if [ ! -d "$SCRIPT_DIR/.venv" ]; then
    if ! python3 -m venv "$SCRIPT_DIR/.venv" 2>/dev/null; then
      sudo apt-get update -qq && sudo apt-get install -y -qq python3-venv python3-bleak || true
      python3 -m venv "$SCRIPT_DIR/.venv" 2>/dev/null || true
    fi
  fi
  if [ -x "$SCRIPT_DIR/.venv/bin/python" ]; then
    "$SCRIPT_DIR/.venv/bin/pip" install --quiet --upgrade bleak || true
    if "$SCRIPT_DIR/.venv/bin/python" -c "import bleak" >/dev/null 2>&1; then
      PYTHON_BIN="$SCRIPT_DIR/.venv/bin/python"
    fi
  fi
  if [ -z "$PYTHON_BIN" ]; then
    mkdir -p "$SCRIPT_DIR/.site"
    python3 -m pip install --quiet --target "$SCRIPT_DIR/.site" bleak \
      || python3 -m pip install --break-system-packages --quiet --target "$SCRIPT_DIR/.site" bleak
    PYTHON_BIN="$(command -v python3)"
  fi
fi

echo "[3/4] Installing systemd service gate-ble-scanner.service ($PYTHON_BIN)..."
sudo tee /etc/systemd/system/gate-ble-scanner.service >/dev/null <<EOF
[Unit]
Description=Arduino UNO Q Gate Host BLE Scanner
After=bluetooth.target network.target

[Service]
Type=simple
User=${APP_USER}
WorkingDirectory=${SCRIPT_DIR}
ExecStart=${PYTHON_BIN} ${SCRIPT_DIR}/host_ble_scanner.py --all-devices
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "[4/4] Starting gate-ble-scanner.service..."
sudo systemctl daemon-reload
sudo systemctl enable --now gate-ble-scanner
sudo systemctl status gate-ble-scanner --no-pager -n 15
