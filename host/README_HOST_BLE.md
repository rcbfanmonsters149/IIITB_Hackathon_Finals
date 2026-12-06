# Arduino UNO Q — Host BLE Scanner Setup (Phase 2)

Because Arduino App Lab runs `python/main.py` inside an isolated Docker container without access to `/var/run/dbus/system_bus_socket` or `hci0`, `host_ble_scanner.py` runs natively on the UNO Q **Debian Linux host** and forwards authorized BLE sightings to `http://127.0.0.1:7000/api/ble/sighting`.

## 1. Enable Bluetooth on the UNO Q Debian Host
SSH into the UNO Q and verify `hci0` is up:
```bash
sudo systemctl enable --now bluetooth
sudo bluetoothctl show
```
If powered off:
```bash
bluetoothctl power on
```

## 2. Install `bleak` on the UNO Q Host
```bash
cd ~/ArduinoApps/<your-app-folder>/host
python3 -m venv .venv
source .venv/bin/activate
pip install bleak
```

## 3. Start the Gate App Once, Then Run the Scanner
When the App Lab app starts once, it creates `data/.ble_bridge_secret`. Then run:
```bash
python3 host_ble_scanner.py
```
If you are also testing static-MAC BLE tags that don't advertise the custom Service UUID, add `--all-devices`:
```bash
python3 host_ble_scanner.py --all-devices
```

## 4. Optional: Auto-Start on Boot (`systemd`)
Create `/etc/systemd/system/gate-ble-scanner.service`:
```ini
[Unit]
Description=Arduino UNO Q Gate Host BLE Scanner
After=bluetooth.target network.target

[Service]
Type=simple
User=arduino
WorkingDirectory=/home/arduino/ArduinoApps/IIIB_Finals/host
ExecStart=/home/arduino/ArduinoApps/IIIB_Finals/host/.venv/bin/python /home/arduino/ArduinoApps/IIIB_Finals/host/host_ble_scanner.py --all-devices
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```
Enable and start:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gate-ble-scanner
sudo journalctl -u gate-ble-scanner -f
```

## 5. Quick Test Using *nRF Connect* on Your Phone
1. Open the Gate WebUI → **Authorized Personnel** → copy the user's **BLE Token** (e.g. `A1B2C3D4E5F6`) and **Service UUID** (`6e400001-b5a3-f393-e0a9-e50e24dcca9e`).
2. In **nRF Connect** on Android/iOS → **Advertiser** tab → add an advertisement record:
   - Service UUID: `6e400001-b5a3-f393-e0a9-e50e24dcca9e`
   - Service Data (or Manufacturer Data / Local Name): `AG:<BLE_TOKEN>` or the raw hex bytes of `<BLE_TOKEN>`.
3. Enable the toggle in nRF Connect to transmit — the scanner logs `[BLE OK]` and the WebUI updates live distance in meters!
