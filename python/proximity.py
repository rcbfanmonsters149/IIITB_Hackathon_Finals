"""Phase 2 authorized BLE phone proximity verification and RSSI distance engine."""

from __future__ import annotations

import hashlib
import hmac
import math
import statistics
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from config import DEFAULT_BLE_SERVICE_UUID, DEFAULT_PATH_LOSS_N, DEFAULT_TX_POWER_1M
from db import BleCredential


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    cleaned = mac.strip().upper()
    return cleaned or None


def normalize_uuid(uuid_str: str | None) -> str:
    return (uuid_str or "").strip().lower()


def calculate_ble_distance_m(
    rssi: float,
    tx_power_1m: float = DEFAULT_TX_POWER_1M,
    path_loss_n: float = DEFAULT_PATH_LOSS_N,
) -> float:
    """Estimate distance in meters via the log-distance path loss model."""
    rssi_f = float(rssi)
    tx_f = float(tx_power_1m)
    n_f = float(path_loss_n)
    if not (math.isfinite(rssi_f) and math.isfinite(tx_f) and math.isfinite(n_f)):
        raise ValueError("RSSI, tx_power_1m, and path_loss_n must be finite numbers.")
    n = max(1.2, min(5.0, n_f))
    exponent = (tx_f - rssi_f) / (10.0 * n)
    # Clamp exponent before pow() to avoid overflow on corrupt input
    exponent = max(-2.0, min(3.0, exponent))
    dist = math.pow(10.0, exponent)
    return round(max(0.1, min(30.0, dist)), 2)


def compute_rotating_ble_token(
    user_id: int,
    ble_secret_hex: str,
    step_index: int,
) -> bytes:
    """Build 14-byte signed BLE payload: [user_id:2B][step:4B][hmac_sha256:8B]."""
    secret = bytes.fromhex(ble_secret_hex)
    msg = f"{user_id}:{step_index}".encode("utf-8")
    digest = hmac.new(secret, msg, hashlib.sha256).digest()[:8]
    return int(user_id).to_bytes(2, "big") + int(step_index).to_bytes(4, "big") + digest


def verify_rotating_ble_payload(
    payload: bytes,
    creds_by_id: dict[int, BleCredential],
    now_wall_ts: float | None = None,
    step_sec: int = 30,
    skew_steps: int = 1,
) -> int | None:
    """Verify 14-byte rotating HMAC BLE payload and return authorized user_id if valid."""
    if len(payload) < 14:
        return None
    uid = int.from_bytes(payload[:2], "big")
    step = int.from_bytes(payload[2:6], "big")
    tag = payload[6:14]
    cred = creds_by_id.get(uid)
    if cred is None or not cred.ble_secret:
        return None
    now_step = int((now_wall_ts if now_wall_ts is not None else time.time()) // step_sec)
    if abs(step - now_step) > skew_steps:
        return None
    try:
        expected = compute_rotating_ble_token(uid, cred.ble_secret, step)[6:14]
    except ValueError:
        return None
    if hmac.compare_digest(tag, expected):
        return uid
    return None


@dataclass(frozen=True)
class ProximityVerdict:
    authorized: bool
    in_range: bool
    user_id: int | None
    distance_m: float | None
    smooth_rssi: float | None
    age_sec: float | None
    auth_method: str | None
    reason: str


@dataclass
class _TrackedDevice:
    user_id: int
    name: str
    raw_rssi: float
    smooth_rssi: float
    distance_m: float
    auth_method: str
    address: str | None
    sample_count: int
    last_seen_mono: float
    last_seen_utc: str
    was_in_range: bool = False


@dataclass
class _ChallengeEntry:
    user_id: int
    nonce_bytes: bytes
    expires_mono: float


@dataclass
class _CalibrationSession:
    user_id: int
    started_mono: float
    duration_sec: float
    samples: list[float]


class ProximityManager:
    """Authorizes BLE phone advertisements before computing EMA-smoothed RSSI distance."""

    EMA_ALPHA = 0.28

    def __init__(
        self,
        credentials: list[BleCredential] | None = None,
        service_uuid: str = DEFAULT_BLE_SERVICE_UUID,
        on_calibrated_fn=None,
    ):
        self._lock = threading.RLock()
        self._service_uuid = normalize_uuid(service_uuid)
        self._on_calibrated = on_calibrated_fn

        self._creds_by_id: dict[int, BleCredential] = {}
        self._creds_by_mac: dict[str, BleCredential] = {}
        self._creds_by_token: dict[str, BleCredential] = {}
        self._tracked: dict[int, _TrackedDevice] = {}
        self._challenges: dict[bytes, _ChallengeEntry] = {}
        self._calibrations: dict[int, _CalibrationSession] = {}
        self._scanner_last_heartbeat: float = 0.0
        self._scanner_adapter: str = "hci0"
        self._host_lan_ip: str | None = None
        self._rejected_count: int = 0

        if credentials is not None:
            self.refresh_credentials(credentials)

    def refresh_credentials(self, credentials: list[BleCredential]) -> None:
        with self._lock:
            old_creds = self._creds_by_id
            self._creds_by_id = {c.user_id: c for c in credentials}
            self._creds_by_mac = {
                c.ble_mac.upper(): c for c in credentials if c.ble_mac
            }
            self._creds_by_token = {
                c.ble_token.upper(): c for c in credentials if c.ble_token
            }
            # Drop cached sightings/calibrations/challenges for disabled or deleted users
            # and clear stale distances if calibrated 1m TxPower changed.
            active_ids = set(self._creds_by_id.keys())
            for uid in list(self._tracked.keys()):
                if uid not in active_ids:
                    del self._tracked[uid]
                else:
                    old_cred = old_creds.get(uid)
                    if old_cred is not None and old_cred.tx_power_1m != self._creds_by_id[uid].tx_power_1m:
                        del self._tracked[uid]
            for uid in list(self._calibrations.keys()):
                if uid not in active_ids:
                    del self._calibrations[uid]
            for nonce_key in [k for k, v in self._challenges.items() if v.user_id not in active_ids]:
                del self._challenges[nonce_key]

    def record_scanner_heartbeat(self, adapter: str = "hci0", host_lan_ip: str | None = None) -> None:
        with self._lock:
            self._scanner_last_heartbeat = time.monotonic()
            self._scanner_adapter = adapter or "hci0"
            if host_lan_ip:
                cleaned = str(host_lan_ip).strip()
                if cleaned and not cleaned.startswith("127."):
                    self._host_lan_ip = cleaned

    def get_host_lan_ip(self) -> str | None:
        with self._lock:
            return self._host_lan_ip

    def issue_challenge(self, user_id: int, ttl_sec: float = 25.0) -> dict:
        """Issue a short-lived one-time BLE challenge nonce for an active authorized phone."""
        import secrets

        ttl_val = float(ttl_sec)
        if not math.isfinite(ttl_val):
            raise ValueError("ttl_sec must be a finite number.")
        with self._lock:
            cred = self._creds_by_id.get(user_id)
            if cred is None:
                raise ValueError("User is not active or not found.")
            self._prune_challenges()
            nonce_bytes = secrets.token_bytes(6)
            expires_mono = time.monotonic() + max(5.0, min(60.0, ttl_val))
            self._challenges[nonce_bytes] = _ChallengeEntry(
                user_id=user_id,
                nonce_bytes=nonce_bytes,
                expires_mono=expires_mono,
            )
            return {
                "user_id": user_id,
                "nonce_hex": nonce_bytes.hex().upper(),
                "ascii_payload": f"AG:{nonce_bytes.hex().upper()}",
                "service_uuid": self._service_uuid,
                "expires_in_sec": round(expires_mono - time.monotonic(), 1),
            }

    def start_calibration(self, user_id: int, duration_sec: float = 6.0) -> dict:
        dur_val = float(duration_sec)
        if not math.isfinite(dur_val):
            raise ValueError("duration_sec must be a finite number.")
        with self._lock:
            if user_id not in self._creds_by_id:
                raise ValueError("User is not active or not found.")
            dur = max(2.0, min(20.0, dur_val))
            self._calibrations[user_id] = _CalibrationSession(
                user_id=user_id,
                started_mono=time.monotonic(),
                duration_sec=dur,
                samples=[],
            )
            return {"user_id": user_id, "status": "calibrating", "duration_sec": dur}

    def get_calibration_status(self, user_id: int) -> dict:
        with self._lock:
            session = self._calibrations.get(user_id)
            cred = self._creds_by_id.get(user_id)
            current_tx = cred.tx_power_1m if cred else DEFAULT_TX_POWER_1M
            if session is None:
                return {
                    "user_id": user_id,
                    "status": "idle",
                    "sample_count": 0,
                    "tx_power_1m": current_tx,
                }
            elapsed = time.monotonic() - session.started_mono
            if elapsed >= session.duration_sec:
                return self._finalize_calibration_locked(user_id)
            return {
                "user_id": user_id,
                "status": "calibrating",
                "sample_count": len(session.samples),
                "remaining_sec": round(max(0.0, session.duration_sec - elapsed), 1),
                "tx_power_1m": current_tx,
            }

    def _finalize_calibration_locked(self, user_id: int) -> dict:
        session = self._calibrations.pop(user_id, None)
        cred = self._creds_by_id.get(user_id)
        current_tx = cred.tx_power_1m if cred else DEFAULT_TX_POWER_1M
        if session is None or len(session.samples) < 3:
            return {
                "user_id": user_id,
                "status": "insufficient_samples",
                "sample_count": len(session.samples) if session else 0,
                "tx_power_1m": current_tx,
            }
        median_rssi = round(float(statistics.median(session.samples)), 1)
        self._tracked.pop(user_id, None)
        if self._on_calibrated is not None:
            self._on_calibrated(user_id, median_rssi)
        return {
            "user_id": user_id,
            "status": "completed",
            "sample_count": len(session.samples),
            "tx_power_1m": median_rssi,
        }

    def _prune_challenges(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._challenges.items() if now > v.expires_mono]
        for k in expired:
            del self._challenges[k]

    @staticmethod
    def _extract_candidate_payloads(
        service_data_hex: dict[str, str] | None,
        manufacturer_data_hex: dict[str, str] | None,
        local_name: str | None,
        token_hint: str | None,
    ) -> list[bytes]:
        candidates: list[bytes] = []
        for raw_map in (service_data_hex or {}, manufacturer_data_hex or {}):
            for hex_val in raw_map.values():
                cleaned = str(hex_val).strip().replace(" ", "").replace(":", "")
                if not cleaned:
                    continue
                try:
                    candidates.append(bytes.fromhex(cleaned))
                except ValueError:
                    pass
        for text in (token_hint, local_name):
            if not text:
                continue
            cleaned = text.strip()
            candidates.append(cleaned.encode("utf-8", errors="ignore"))
            if cleaned.upper().startswith("AG:"):
                hex_part = cleaned[3:].strip()
                try:
                    candidates.append(bytes.fromhex(hex_part))
                except ValueError:
                    pass
        return candidates

    def _authorize_sighting_locked(
        self,
        address: str | None,
        service_data_hex: dict[str, str] | None,
        manufacturer_data_hex: dict[str, str] | None,
        local_name: str | None,
        token_hint: str | None,
        strict_dynamic: bool = False,
    ) -> tuple[BleCredential, str] | tuple[None, None]:
        """Authorize phone BEFORE any distance math. Returns (BleCredential, auth_method)."""
        self._prune_challenges()
        payloads = self._extract_candidate_payloads(
            service_data_hex, manufacturer_data_hex, local_name, token_hint
        )

        # 1. Active one-time Wi-Fi challenge nonce
        for raw in payloads:
            for nonce_bytes, ch in self._challenges.items():
                if raw == nonce_bytes or nonce_bytes in raw:
                    cred = self._creds_by_id.get(ch.user_id)
                    if cred is not None:
                        return cred, "challenge"

        # 2. Offline rotating HMAC token (14-byte binary)
        for raw in payloads:
            uid = verify_rotating_ble_payload(raw, self._creds_by_id)
            if uid is not None:
                return self._creds_by_id[uid], "signed_token"

        if strict_dynamic:
            return None, None

        # 3. Provisioned static user token (raw bytes or ASCII hex/AG:<token>)
        for raw in payloads:
            raw_hex = raw.hex().upper()
            if raw_hex in self._creds_by_token:
                return self._creds_by_token[raw_hex], "static_token"
            try:
                text = raw.decode("utf-8", errors="ignore").strip().upper()
            except Exception:
                text = ""
            if text.startswith("AG:"):
                text = text[3:].strip()
            if text in self._creds_by_token:
                return self._creds_by_token[text], "static_token"

        # 4. Enrolled static/IRK-resolved Bluetooth MAC address
        norm_addr = normalize_mac(address)
        if norm_addr and norm_addr in self._creds_by_mac:
            return self._creds_by_mac[norm_addr], "ble_mac"

        return None, None

    def process_sighting(
        self,
        rssi: float,
        address: str | None = None,
        service_uuids: list[str] | None = None,
        service_data_hex: dict[str, str] | None = None,
        manufacturer_data_hex: dict[str, str] | None = None,
        local_name: str | None = None,
        token_hint: str | None = None,
        path_loss_n: float = DEFAULT_PATH_LOSS_N,
        ttl_sec: float = 6.0,
        adapter: str = "hci0",
        strict_dynamic: bool = False,
    ) -> dict:
        """Validate authorization first, then smooth RSSI and compute distance."""
        _ = service_uuids  # Accepted for scanner payloads & future UUID filtering
        if isinstance(rssi, bool):
            return {"accepted": False, "authorized": False, "reason": "INVALID_RSSI"}
        try:
            raw_rssi = float(rssi)
        except (TypeError, ValueError):
            return {"accepted": False, "authorized": False, "reason": "INVALID_RSSI"}
        if not math.isfinite(raw_rssi):
            return {"accepted": False, "authorized": False, "reason": "INVALID_RSSI"}
        if raw_rssi < -110.0 or raw_rssi > -10.0:
            return {"accepted": False, "authorized": False, "reason": "OUT_OF_RANGE_RSSI"}

        try:
            eff_n = float(path_loss_n)
        except (TypeError, ValueError):
            eff_n = DEFAULT_PATH_LOSS_N
        if not math.isfinite(eff_n):
            eff_n = DEFAULT_PATH_LOSS_N

        try:
            eff_ttl = float(ttl_sec)
        except (TypeError, ValueError):
            eff_ttl = 6.0
        if not math.isfinite(eff_ttl):
            eff_ttl = 6.0

        with self._lock:
            self.record_scanner_heartbeat(adapter=adapter)
            cred, auth_method = self._authorize_sighting_locked(
                address=address,
                service_data_hex=service_data_hex,
                manufacturer_data_hex=manufacturer_data_hex,
                local_name=local_name,
                token_hint=token_hint,
                strict_dynamic=strict_dynamic,
            )
            if cred is None or auth_method is None:
                self._rejected_count += 1
                return {
                    "accepted": False,
                    "authorized": False,
                    "reason": "UNAUTHORIZED_DEVICE",
                }

            now_mono = time.monotonic()
            prev = self._tracked.get(cred.user_id)
            stale_gap = max(10.0, eff_ttl * 2.0)
            if prev is None or (now_mono - prev.last_seen_mono) > stale_gap or not math.isfinite(prev.smooth_rssi):
                smooth = raw_rssi
                count = 1
                was_in_range = False
            else:
                smooth = (self.EMA_ALPHA * raw_rssi) + ((1.0 - self.EMA_ALPHA) * prev.smooth_rssi)
                count = prev.sample_count + 1
                was_in_range = prev.was_in_range

            dist_m = calculate_ble_distance_m(
                smooth,
                tx_power_1m=cred.tx_power_1m,
                path_loss_n=eff_n,
            )
            self._tracked[cred.user_id] = _TrackedDevice(
                user_id=cred.user_id,
                name=cred.name,
                raw_rssi=round(raw_rssi, 1),
                smooth_rssi=round(smooth, 1),
                distance_m=dist_m,
                auth_method=auth_method,
                address=normalize_mac(address),
                sample_count=count,
                last_seen_mono=now_mono,
                last_seen_utc=_utc_now_iso(),
                was_in_range=was_in_range,
            )

            # Record calibration sample if active for this authorized user
            cal = self._calibrations.get(cred.user_id)
            calibration_state = None
            if cal is not None:
                if (now_mono - cal.started_mono) <= cal.duration_sec:
                    cal.samples.append(raw_rssi)
                    calibration_state = "calibrating"
                else:
                    calibration_state = self._finalize_calibration_locked(cred.user_id)["status"]

            return {
                "accepted": True,
                "authorized": True,
                "user_id": cred.user_id,
                "name": cred.name,
                "auth_method": auth_method,
                "raw_rssi": round(raw_rssi, 1),
                "smooth_rssi": round(smooth, 1),
                "distance_m": dist_m,
                "calibration_state": calibration_state,
            }

    def reset_user_tracking(self, user_id: int) -> None:
        """Clear any stale pre-session RSSI EMA baseline when a new verification window begins."""
        with self._lock:
            self._tracked.pop(int(user_id), None)

    def check_user(
        self,
        user_id: int,
        max_distance_m: float,
        ttl_sec: float,
        hysteresis_m: float = 0.25,
        min_seen_mono: float | None = None,
    ) -> ProximityVerdict:
        """Check whether an active user's authorized phone is freshly seen within max_distance_m."""
        with self._lock:
            if user_id not in self._creds_by_id:
                return ProximityVerdict(
                    authorized=False,
                    in_range=False,
                    user_id=user_id,
                    distance_m=None,
                    smooth_rssi=None,
                    age_sec=None,
                    auth_method=None,
                    reason="USER_DISABLED_OR_MISSING",
                )
            rec = self._tracked.get(user_id)
            if rec is None:
                return ProximityVerdict(
                    authorized=False,
                    in_range=False,
                    user_id=user_id,
                    distance_m=None,
                    smooth_rssi=None,
                    age_sec=None,
                    auth_method=None,
                    reason="PHONE_NOT_DETECTED",
                )
            age = time.monotonic() - rec.last_seen_mono
            if min_seen_mono is not None and rec.last_seen_mono < float(min_seen_mono):
                rec.was_in_range = False
                return ProximityVerdict(
                    authorized=True,
                    in_range=False,
                    user_id=user_id,
                    distance_m=rec.distance_m,
                    smooth_rssi=rec.smooth_rssi,
                    age_sec=round(age, 1),
                    auth_method=rec.auth_method,
                    reason="WAITING_NEW_SIGNAL",
                )
            if age > float(ttl_sec):
                rec.was_in_range = False
                return ProximityVerdict(
                    authorized=True,
                    in_range=False,
                    user_id=user_id,
                    distance_m=rec.distance_m,
                    smooth_rssi=rec.smooth_rssi,
                    age_sec=round(age, 1),
                    auth_method=rec.auth_method,
                    reason="SIGNAL_EXPIRED",
                )

            effective_limit = float(max_distance_m) + (hysteresis_m if rec.was_in_range else 0.0)
            in_range = rec.distance_m <= effective_limit
            rec.was_in_range = in_range
            return ProximityVerdict(
                authorized=True,
                in_range=in_range,
                user_id=user_id,
                distance_m=rec.distance_m,
                smooth_rssi=rec.smooth_rssi,
                age_sec=round(age, 1),
                auth_method=rec.auth_method,
                reason="OK" if in_range else "OUT_OF_RANGE",
            )

    @staticmethod
    def _serialize_tracked(
        rec: _TrackedDevice,
        now: float,
        max_distance_m: float,
        ttl_sec: float,
    ) -> dict:
        age = now - rec.last_seen_mono
        fresh = age <= float(ttl_sec)
        return {
            "user_id": rec.user_id,
            "name": rec.name,
            "distance_m": rec.distance_m,
            "smooth_rssi": rec.smooth_rssi,
            "raw_rssi": rec.raw_rssi,
            "auth_method": rec.auth_method,
            "fresh": fresh,
            "in_range": fresh and rec.distance_m <= float(max_distance_m),
            "age_sec": round(age, 1),
            "last_seen_utc": rec.last_seen_utc,
        }

    def get_user_live_status(self, user_id: int, max_distance_m: float, ttl_sec: float) -> dict:
        """Read-only per-user proximity snapshot (does not mutate hysteresis state)."""
        uid = int(user_id)
        with self._lock:
            now = time.monotonic()
            scanner_age = (
                round(now - self._scanner_last_heartbeat, 1)
                if self._scanner_last_heartbeat > 0
                else None
            )
            scanner_online = scanner_age is not None and scanner_age <= 15.0
            registered = uid in self._creds_by_id
            rec = self._tracked.get(uid)
            if rec is None:
                return {
                    "registered": registered,
                    "detected": False,
                    "fresh": False,
                    "in_range": False,
                    "distance_m": None,
                    "smooth_rssi": None,
                    "raw_rssi": None,
                    "age_sec": None,
                    "auth_method": None,
                    "last_seen_utc": None,
                    "scanner_online": scanner_online,
                    "max_proximity_m": float(max_distance_m),
                    "proximity_ttl_sec": float(ttl_sec),
                    "reason": "PHONE_NOT_DETECTED",
                }
            data = self._serialize_tracked(rec, now, max_distance_m, ttl_sec)
            if not data["fresh"]:
                reason = "SIGNAL_EXPIRED"
            elif data["in_range"]:
                reason = "OK"
            else:
                reason = "OUT_OF_RANGE"
            return {
                "registered": registered,
                "detected": True,
                **data,
                "scanner_online": scanner_online,
                "max_proximity_m": float(max_distance_m),
                "proximity_ttl_sec": float(ttl_sec),
                "reason": reason,
            }

    def get_status(self, ble_required: bool, max_distance_m: float, ttl_sec: float) -> dict:
        with self._lock:
            now = time.monotonic()
            scanner_age = (
                round(now - self._scanner_last_heartbeat, 1)
                if self._scanner_last_heartbeat > 0
                else None
            )
            scanner_online = scanner_age is not None and scanner_age <= 15.0

            devices = [
                self._serialize_tracked(rec, now, max_distance_m, ttl_sec)
                for rec in self._tracked.values()
            ]
            devices.sort(key=lambda d: d["age_sec"])
            return {
                "phase": 2,
                "enabled": bool(ble_required),
                "service_uuid": self._service_uuid,
                "scanner_online": scanner_online,
                "scanner_adapter": self._scanner_adapter,
                "scanner_age_sec": scanner_age,
                "authorized_devices": devices,
                "rejected_unauthorized_count": self._rejected_count,
            }
