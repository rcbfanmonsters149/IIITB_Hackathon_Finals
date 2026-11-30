# Arduino UNO Q — Face Access Gate (Phase 1)

Edge AI building access gate running on the **Arduino UNO Q** (Qualcomm QRB2210 Debian Linux MPU + STM32U585 Zephyr MCU).

## Architecture
- **Linux MPU (`python/`):**
  - OpenCV **YuNet** (`face_detection_yunet_2023mar.onnx`) detects faces and facial landmarks.
  - OpenCV **SFace** (`face_recognition_sface_2021dec.onnx`) extracts 128-D embeddings and matches live faces via cosine similarity.
  - **SQLite** (`data/access_gate.db`) stores authorized users, multiple face embeddings per user, optional Phase 2 `ble_mac`, settings, and access audit logs.
  - **WebUI (`assets/index.html` on port `7000`):** PIN-protected Admin Enrollment & User Management + Live Gate Monitor.
- **STM32 MCU (`sketch/sketch.ino`):**
  - Receives `unlock_door`, `deny_access`, `lock_now`, and `get_lock_status` RPC calls over `Arduino_RouterBridge`.
  - Drives **D8** (3.3V logic relay/lock control), **D9** (optional buzzer), onboard **LED3 RGB**, and onboard **8x13 LED Matrix** icons.

## Hardware Wiring (When Ready)
- **Relay / Solenoid Lock:** Connect relay `IN` to `D8` (power relay coil & 12V solenoid from an external supply with shared `GND`).
- **USB Webcam:** Connect via a USB-C PD hub (`5V / 3A+` power adapter) to the UNO Q USB-C port. The camera worker automatically detects `/dev/v4l/by-id/` USB cameras.
- **Default Admin PIN:** `1234` (change via UI or `GATE_ADMIN_PIN` environment variable).
