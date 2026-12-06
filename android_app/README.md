# Access Gate Key — Companion Mobile App (v1)

Native Android (Kotlin + Jetpack Compose) companion app for the Arduino UNO Q Biometric + BLE Access Gate.

## Features Implemented
- **One-Time QR Onboarding (`OnboardingScreen`, `QrScannerView`, `CredentialStore`)**
  - Scans the ISO-18004 QR shown in UNO Q WebUI (`Personnel -> BLE -> Show Pairing QR`) or accepts pasted JSON.
  - Persists user ID, BLE Service UUID, calibrated 1m RSSI, Gate Base URL, and `ble_secret` inside Android Keystore AES-256-GCM `EncryptedSharedPreferences`.
- **Biometric-Gated 15-Second BLE Countdown (`BiometricGateAuthenticator`, `GateKeyScreen`, `BleAdvertiserManager`)**
  - Requires `BiometricPrompt` (fingerprint/face/device PIN) before transmitting.
  - Starts a **15.0s countdown** and immediately advertises the offline 14-byte rotating HMAC-SHA256 payload (`ManufacturerData 0xFFFF`) compatible with `Strict Dynamic HMAC Mode`.
  - When Gate Wi-Fi LAN is reachable, requests a one-time challenge nonce via `POST /api/phone/challenge` and polls `GET /api/phone/status` for live distance (`m`), RSSI (`dBm`), and relay unlock confirmation.
- **User Profile (`ProfileScreen`)**
  - Fetches portrait (`/api/phone/photo`) and gate configuration (`/api/phone/profile`) with signed HMAC headers and scoped TOFU HTTPS certificate pinning for local UNO Q self-signed TLS.
- **Personal Access Logs (`LogsScreen`)**
  - Shows user-scoped Granted/Denied counts, last entry timestamp, and filterable entry history (`/api/phone/logs`).

## Build Options

### 1. Android Studio (Local)
1. Open `c:\hackathons_sol\IIIB_Finals\android_app` in **Android Studio (Ladybug or newer)** with JDK 17.
2. Let Gradle sync, connect your Android phone via USB debugging, and click **Run** (or `Build -> Build APK(s)`).

### 2. GitHub Actions Cloud APK Build
- Workflow: `.github/workflows/android-apk.yml`
- Push changes to GitHub (`main` / `master`) or trigger **Run workflow** in the **Actions** tab, then download `AccessGateCompanion-debug-apk` (`app-debug.apk`).
- Install via ADB once built:
  ```powershell
  adb install -r app-debug.apk
  ```
