"""Main application entrypoint for Arduino UNO Q Face Access Gate."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

# Ensure local python modules resolve regardless of working directory
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arduino.app_bricks.web_ui import WebUI
from arduino.app_utils import App, Bridge, Logger

from camera_worker import CameraWorker
from config import (
    APP_DIR,
    DATA_DIR,
    DB_PATH,
    DEFAULT_BLE_SERVICE_UUID,
    DEFAULT_DENY_COUNTDOWN_MS,
    DEFAULT_PROXIMITY_WINDOW_SEC,
    DEFAULT_UNLOCK_DURATION_MS,
    DENY_CLOSE_MS,
    DENY_INTRO_MS,
    SFACE_MODEL_PATH,
    YUNET_MODEL_PATH,
)
from db import GateDB, GalleryEntry
from face_engine import DetectionMatch, FaceEngine
from proximity import ProximityManager, verify_rotating_ble_payload
from qr_util import render_qr_svg

logger = Logger("FaceAccessGate")

TOKEN_TTL_SEC = 8 * 3600
_SECRET_PATH = DATA_DIR / ".session_secret"
_BLE_BRIDGE_SECRET_PATH = DATA_DIR / ".ble_bridge_secret"


def _load_or_create_secret(path: Path, nbytes: int = 32, as_hex: bool = False) -> bytes | str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if as_hex:
            raw_txt = path.read_text(encoding="utf-8").strip()
            if len(raw_txt) >= nbytes * 2:
                return raw_txt
        else:
            raw = path.read_bytes()
            if len(raw) >= nbytes:
                return raw
    secret_bytes = secrets.token_bytes(nbytes)
    if as_hex:
        secret_val: bytes | str = secret_bytes.hex()
        path.write_text(secret_val, encoding="utf-8")
    else:
        secret_val = secret_bytes
        path.write_bytes(secret_val)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return secret_val


SESSION_SECRET: bytes = _load_or_create_secret(_SECRET_PATH, nbytes=32, as_hex=False)  # type: ignore[assignment]
BLE_BRIDGE_SECRET: str = (
    os.getenv("GATE_BLE_BRIDGE_SECRET", "").strip()
    or str(_load_or_create_secret(_BLE_BRIDGE_SECRET_PATH, nbytes=24, as_hex=True))
)


def _issue_admin_token() -> str:
    exp = int(time.time()) + TOKEN_TTL_SEC
    nonce = secrets.token_hex(8)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(SESSION_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _verify_admin_token(token: str | None) -> bool:
    if not token or token.count(".") != 2:
        return False
    exp_str, nonce, sig = token.split(".", 2)
    payload = f"{exp_str}.{nonce}"
    expected_sig = hmac.new(SESSION_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return False
    try:
        return int(exp_str) > int(time.time())
    except ValueError:
        return False


def _require_admin(request: Request) -> None:
    token = request.headers.get("X-Admin-Token")
    if not _verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Admin authentication required.")


def _require_ble_bridge(request: Request) -> None:
    provided = request.headers.get("X-BLE-Bridge-Secret", "").strip()
    if not provided or not hmac.compare_digest(provided, BLE_BRIDGE_SECRET):
        raise HTTPException(status_code=401, detail="Invalid BLE bridge secret.")


def _safe_bridge_call(method: str, *args) -> str | None:
    try:
        return Bridge.call(method, *args)
    except Exception as exc:
        logger.debug(f"Bridge.call({method}) unavailable: {exc}")
        return None


async def _read_json_dict(request: Request, allow_empty: bool = False) -> dict:
    """Parse a request body strictly as a JSON object, raising HTTP 400 on malformed input."""
    raw = await request.body()
    if not raw or not raw.strip():
        if allow_empty:
            return {}
        raise HTTPException(status_code=400, detail="Request body must be a JSON object.")
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON request body.") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="JSON body must be an object.")
    return data


class _LoginRateLimiter:
    """Simple per-client sliding-window rate limiter for admin PIN login attempts."""

    def __init__(self, max_failures: int = 5, window_sec: float = 60.0, lockout_sec: float = 60.0):
        self._max_failures = max_failures
        self._window_sec = window_sec
        self._lockout_sec = lockout_sec
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}

    def check_allowed(self, client_key: str) -> None:
        now = time.monotonic()
        with self._lock:
            until = self._locked_until.get(client_key, 0.0)
            if until > now:
                wait_sec = max(1, int(math.ceil(until - now)))
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many invalid PIN attempts. Try again in {wait_sec}s.",
                )
            if until > 0.0:
                del self._locked_until[client_key]

    def record_failure(self, client_key: str) -> None:
        now = time.monotonic()
        cutoff = now - self._window_sec
        with self._lock:
            recent = [ts for ts in self._failures.get(client_key, []) if ts >= cutoff]
            recent.append(now)
            self._failures[client_key] = recent
            if len(recent) >= self._max_failures:
                self._locked_until[client_key] = now + self._lockout_sec
                self._failures.pop(client_key, None)

    def record_success(self, client_key: str) -> None:
        with self._lock:
            self._failures.pop(client_key, None)
            self._locked_until.pop(client_key, None)


_login_limiter = _LoginRateLimiter()


def _estimate_unlock_timings(user_name: str, countdown_ms: int = DEFAULT_UNLOCK_DURATION_MS) -> tuple[int, int, int]:
    """Match sketch.ino welcome scroll + configurable closing countdown durations in milliseconds."""
    cleaned = "".join(
        c.upper()
        for c in str(user_name or "")
        if ("A" <= c <= "Z") or ("a" <= c <= "z") or ("0" <= c <= "9") or c in " -"
    ).strip()[:14]
    msg = f"OK {cleaned}" if cleaned else "OK ACCESS"
    px_width = sum(2 if c == " " else 4 for c in msg)
    scroll_ms = max(1400, (px_width + 13) * 65)
    intro_ms = 1840 + scroll_ms
    hold_ms = max(1000, min(15000, int(countdown_ms)))
    total_ms = intro_ms + hold_ms + DENY_CLOSE_MS
    return intro_ms, hold_ms, total_ms


def _estimate_deny_timings(countdown_ms: int = DEFAULT_DENY_COUNTDOWN_MS) -> tuple[int, int, int]:
    """Match sketch.ino momentary red alert + 10s denied countdown durations in milliseconds."""
    hold_ms = max(1000, min(15000, int(countdown_ms)))
    total_ms = DENY_INTRO_MS + hold_ms + DENY_CLOSE_MS
    return DENY_INTRO_MS, hold_ms, total_ms


class MpuLedController:
    """Drives the UNO Q Linux-side onboard RGB LED1 (user-red1/green1/blue1) and timed lock state."""

    _LED_PATHS = {
        "r": Path("/dev/leds/builtin/led1_r/brightness"),
        "g": Path("/dev/leds/builtin/led1_g/brightness"),
        "b": Path("/dev/leds/builtin/led1_b/brightness"),
    }
    STANDBY_BLINK_HALF_SEC = 0.5

    def __init__(self):
        self._lock = threading.Lock()
        self._state = "LOCKED"
        self._active_started_mono = 0.0
        self._active_intro_sec = 0.0
        self._active_countdown_sec = float(DEFAULT_UNLOCK_DURATION_MS) / 1000.0
        self._active_total_ms = 0
        self._active_user_name: str | None = None
        self._standby_blink_on = True
        self._last_written_rgb: tuple[int, int, int] = (0, 0, 1)
        self._revert_timer: threading.Timer | None = None
        self._stop_event = threading.Event()
        self.set_standby()
        self._blink_thread = threading.Thread(
            target=self._blink_loop,
            name="mpu-led-blink",
            daemon=True,
        )
        self._blink_thread.start()

    def _write_rgb(self, r: int, g: int, b: int) -> None:
        self._last_written_rgb = (r, g, b)
        values = {"r": r, "g": g, "b": b}
        for ch, path in self._LED_PATHS.items():
            try:
                if path.exists():
                    path.write_text(str(values[ch]), encoding="utf-8")
            except OSError:
                pass

    def _blink_loop(self) -> None:
        while not self._stop_event.wait(self.STANDBY_BLINK_HALF_SEC):
            with self._lock:
                if self._state == "LOCKED":
                    self._standby_blink_on = not self._standby_blink_on
                    self._write_rgb(0, 0, 1 if self._standby_blink_on else 0)

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            if self._revert_timer is not None:
                self._revert_timer.cancel()
                self._revert_timer = None

    def _schedule_revert(self, delay_sec: float) -> None:
        if self._revert_timer is not None:
            self._revert_timer.cancel()
        self._revert_timer = threading.Timer(delay_sec, self.set_standby)
        self._revert_timer.daemon = True
        self._revert_timer.start()

    def _activate_timed_state(
        self,
        state: str,
        rgb: tuple[int, int, int],
        duration_ms: int,
        intro_ms: int,
        countdown_ms: int,
        user_name: str | None,
    ) -> None:
        with self._lock:
            self._state = state
            self._active_started_mono = time.monotonic()
            self._active_intro_sec = max(0.0, intro_ms / 1000.0)
            self._active_countdown_sec = max(1.0, min(15.0, countdown_ms / 1000.0))
            self._active_total_ms = max(1000, int(duration_ms))
            self._active_user_name = user_name
            self._write_rgb(*rgb)
            self._schedule_revert(max(1.0, self._active_total_ms / 1000.0))

    def _build_countdown_snapshot(self, target_state: str) -> dict:
        with self._lock:
            if self._state != target_state or self._active_total_ms <= 0:
                return {
                    "active": False,
                    "phase": self._state,
                    "intro_remaining_ms": 0,
                    "countdown_remaining_sec": 0,
                    "remaining_ms": 0,
                    "total_ms": 0,
                    "name": None,
                }
            elapsed = time.monotonic() - self._active_started_mono
            total_sec = self._active_total_ms / 1000.0
            remaining_ms = max(0, int(round((total_sec - elapsed) * 1000)))
            if remaining_ms <= 0:
                return {
                    "active": False,
                    "phase": "LOCKED",
                    "intro_remaining_ms": 0,
                    "countdown_remaining_sec": 0,
                    "remaining_ms": 0,
                    "total_ms": 0,
                    "name": None,
                }
            if elapsed < self._active_intro_sec:
                return {
                    "active": True,
                    "phase": "ANIMATING",
                    "intro_remaining_ms": int(round((self._active_intro_sec - elapsed) * 1000)),
                    "countdown_remaining_sec": int(math.ceil(self._active_countdown_sec)),
                    "remaining_ms": remaining_ms,
                    "total_ms": self._active_total_ms,
                    "name": self._active_user_name,
                }
            cd_elapsed = elapsed - self._active_intro_sec
            if cd_elapsed < self._active_countdown_sec:
                rem = int(math.ceil(self._active_countdown_sec - cd_elapsed))
                max_cd = max(1, int(math.ceil(self._active_countdown_sec)))
                return {
                    "active": True,
                    "phase": "COUNTDOWN",
                    "intro_remaining_ms": 0,
                    "countdown_remaining_sec": max(1, min(max_cd, rem)),
                    "remaining_ms": remaining_ms,
                    "total_ms": self._active_total_ms,
                    "name": self._active_user_name,
                }
            return {
                "active": True,
                "phase": "CLOSING",
                "intro_remaining_ms": 0,
                "countdown_remaining_sec": 0,
                "remaining_ms": remaining_ms,
                "total_ms": self._active_total_ms,
                "name": self._active_user_name,
            }

    def set_standby(self) -> None:
        with self._lock:
            if self._revert_timer is not None:
                self._revert_timer.cancel()
                self._revert_timer = None
            self._state = "LOCKED"
            self._active_started_mono = 0.0
            self._active_intro_sec = 0.0
            self._active_total_ms = 0
            self._active_user_name = None
            self._standby_blink_on = True
            self._write_rgb(0, 0, 1)  # Blinking Blue standby

    def trigger_unlock(
        self,
        duration_ms: int,
        intro_ms: int = 0,
        countdown_ms: int = DEFAULT_UNLOCK_DURATION_MS,
        user_name: str | None = None,
    ) -> None:
        self._activate_timed_state(
            state="UNLOCKED",
            rgb=(0, 1, 0),  # Green granted
            duration_ms=duration_ms,
            intro_ms=intro_ms,
            countdown_ms=countdown_ms,
            user_name=user_name,
        )

    def get_countdown_info(self) -> dict:
        return self._build_countdown_snapshot("UNLOCKED")

    def get_deny_countdown_info(self) -> dict:
        return self._build_countdown_snapshot("DENIED")

    def trigger_wait(self, duration_sec: float = DEFAULT_PROXIMITY_WINDOW_SEC) -> None:
        with self._lock:
            if self._state not in ("UNLOCKED", "DENIED"):
                self._state = "WAIT_PROXIMITY"
                self._write_rgb(1, 1, 0)  # Amber waiting for 30s phone/proximity verification
                self._schedule_revert(max(2.5, float(duration_sec) + 2.0))

    def trigger_deny(
        self,
        duration_ms: int | None = None,
        intro_ms: int = DENY_INTRO_MS,
        countdown_ms: int = DEFAULT_DENY_COUNTDOWN_MS,
        user_name: str | None = None,
    ) -> None:
        with self._lock:
            if self._state == "UNLOCKED":
                return
        hold_ms = max(1000, min(15000, int(countdown_ms)))
        total_ms = int(duration_ms) if duration_ms is not None else (int(intro_ms) + hold_ms + DENY_CLOSE_MS)
        self._activate_timed_state(
            state="DENIED",
            rgb=(1, 0, 0),  # Solid Red held through momentary intro + 10s countdown
            duration_ms=total_ms,
            intro_ms=intro_ms,
            countdown_ms=hold_ms,
            user_name=user_name,
        )

    def get_state(self) -> str:
        with self._lock:
            return self._state


db = GateDB(DB_PATH)
engine = FaceEngine(YUNET_MODEL_PATH, SFACE_MODEL_PATH)
ui = WebUI(port=7000)
mpu_leds = MpuLedController()


def _on_ble_calibrated(user_id: int, median_rssi: float) -> None:
    db.update_user_ble(user_id, tx_power_1m=median_rssi)
    proximity.refresh_credentials(db.load_ble_credentials())


proximity = ProximityManager(
    credentials=db.load_ble_credentials(),
    service_uuid=DEFAULT_BLE_SERVICE_UUID,
    on_calibrated_fn=_on_ble_calibrated,
)


def _utc_iso_at(ts_epoch: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts_epoch if ts_epoch is not None else time.time(), tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class PendingVerificationManager:
    """Tracks an active 30s Step-1-Face -> Step-2-Phone+BLE-RSSI verification window."""

    def __init__(self, on_timeout_fn):
        self._lock = threading.RLock()
        self._on_timeout = on_timeout_fn
        self._session_seq = 0
        self._session: dict | None = None
        self._timer: threading.Timer | None = None

    def _snapshot_locked(self, now: float) -> dict:
        s = self._session
        if s is None or now >= s["expires_mono"]:
            return {
                "active": False,
                "phase": "IDLE",
                "session_id": 0,
                "user_id": None,
                "name": None,
                "role": None,
                "confidence": 0.0,
                "face_distance_m": None,
                "source": None,
                "remaining_sec": 0.0,
                "remaining_ceil_sec": 0,
                "total_sec": 0.0,
                "started_mono": None,
                "started_at_utc": None,
                "expires_at_utc": None,
                "ble_reason": "",
                "ble_distance_m": None,
                "ble_rssi": None,
                "ble_auth_method": None,
                "phone_tap_received": False,
                "detail": "",
            }
        remaining = max(0.0, s["expires_mono"] - now)
        return {
            "active": True,
            "phase": "WAITING_PROXIMITY",
            "session_id": s["session_id"],
            "user_id": s["user_id"],
            "name": s["name"],
            "role": s["role"],
            "confidence": round(float(s["confidence"]), 4),
            "face_distance_m": s["face_distance_m"],
            "source": s["source"],
            "remaining_sec": round(remaining, 1),
            "remaining_ceil_sec": int(math.ceil(remaining)) if remaining > 0 else 0,
            "total_sec": round(float(s["window_sec"]), 1),
            "started_mono": s["started_mono"],
            "started_at_utc": s["started_at_utc"],
            "expires_at_utc": s["expires_at_utc"],
            "ble_reason": s["last_ble_reason"],
            "ble_distance_m": s["last_ble_distance_m"],
            "ble_rssi": s["last_ble_rssi"],
            "ble_auth_method": s["last_ble_auth_method"],
            "phone_tap_received": bool(s["phone_tap_received"]),
            "detail": s["last_detail"],
        }

    def start_or_refresh(
        self,
        match: DetectionMatch,
        source: str,
        window_sec: float,
        detail: str = "",
    ) -> tuple[dict, bool]:
        if match.user_id is None:
            raise ValueError("Cannot start pending session without user_id.")
        uid = int(match.user_id)
        win = max(5.0, min(120.0, float(window_sec)))
        with self._lock:
            now = time.monotonic()
            if (
                self._session is not None
                and self._session["user_id"] == uid
                and now < self._session["expires_mono"]
            ):
                self._session["confidence"] = max(float(self._session["confidence"]), float(match.confidence))
                if match.estimated_distance_m is not None:
                    self._session["face_distance_m"] = match.estimated_distance_m
                if detail:
                    self._session["last_detail"] = detail
                return self._snapshot_locked(now), False

            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

            self._session_seq += 1
            sid = self._session_seq
            epoch_now = time.time()
            self._session = {
                "session_id": sid,
                "user_id": uid,
                "name": str(match.name),
                "role": str(match.role),
                "confidence": float(match.confidence),
                "face_distance_m": match.estimated_distance_m,
                "source": source,
                "started_mono": now,
                "expires_mono": now + win,
                "window_sec": win,
                "started_at_utc": _utc_iso_at(epoch_now),
                "expires_at_utc": _utc_iso_at(epoch_now + win),
                "last_ble_reason": "WAITING_NEW_SIGNAL",
                "last_ble_distance_m": None,
                "last_ble_rssi": None,
                "last_ble_auth_method": None,
                "phone_tap_received": False,
                "last_detail": detail or f"Open your mobile app and verify proximity within {int(round(win))}s.",
            }
            timer = threading.Timer(win, self._timer_fired, args=(sid,))
            timer.daemon = True
            self._timer = timer
            timer.start()
            return self._snapshot_locked(now), True

    def _timer_fired(self, session_id: int) -> None:
        expired = self.consume(session_id=session_id)
        if expired is not None:
            self._on_timeout(expired)

    def get_snapshot(self) -> dict:
        with self._lock:
            now = time.monotonic()
            return self._snapshot_locked(now)

    def get_active_for_user(self, user_id: int | None) -> tuple[float, int] | None:
        if user_id is None:
            return None
        uid = int(user_id)
        with self._lock:
            now = time.monotonic()
            if (
                self._session is not None
                and self._session["user_id"] == uid
                and now < self._session["expires_mono"]
            ):
                return float(self._session["started_mono"]), int(self._session["session_id"])
            return None

    def get_min_seen_mono(self, user_id: int | None) -> float | None:
        active = self.get_active_for_user(user_id)
        return active[0] if active is not None else None

    def update_ble_feedback(
        self,
        user_id: int,
        reason: str,
        distance_m: float | None,
        rssi: float | None,
        auth_method: str | None,
        detail: str,
    ) -> dict | None:
        uid = int(user_id)
        with self._lock:
            now = time.monotonic()
            if (
                self._session is None
                or self._session["user_id"] != uid
                or now >= self._session["expires_mono"]
            ):
                return None
            self._session["last_ble_reason"] = reason
            if distance_m is not None:
                self._session["last_ble_distance_m"] = distance_m
            if rssi is not None:
                self._session["last_ble_rssi"] = rssi
            if auth_method is not None:
                self._session["last_ble_auth_method"] = auth_method
            if detail:
                self._session["last_detail"] = detail
            return self._snapshot_locked(now)

    def mark_phone_tap(self, user_id: int) -> bool:
        uid = int(user_id)
        with self._lock:
            now = time.monotonic()
            if (
                self._session is None
                or self._session["user_id"] != uid
                or now >= self._session["expires_mono"]
            ):
                return False
            self._session["phone_tap_received"] = True
            return True

    def consume(self, session_id: int | None = None) -> dict | None:
        with self._lock:
            if self._session is None:
                return None
            if session_id is not None and self._session["session_id"] != session_id:
                return None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            expired = self._session
            self._session = None
            return expired

    def clear(self) -> dict | None:
        return self.consume()

    def stop(self) -> None:
        self.clear()

_gallery_lock = threading.RLock()
_gallery_cache: list[GalleryEntry] = db.load_active_gallery()


def get_gallery() -> list[GalleryEntry]:
    with _gallery_lock:
        return list(_gallery_cache)


def refresh_gallery() -> list[GalleryEntry]:
    global _gallery_cache
    loaded = db.load_active_gallery()
    creds = db.load_ble_credentials()
    with _gallery_lock:
        _gallery_cache = loaded
        proximity.refresh_credentials(creds)
        return list(_gallery_cache)


def evaluate_gate_access(match: DetectionMatch, settings: dict) -> dict:
    """Evaluate face identity plus optional camera closeness and fresh-in-window BLE proximity."""
    face_dist = match.estimated_distance_m
    if not match.granted or match.user_id is None:
        detail = f"Face {face_dist:.2f}m" if face_dist is not None else ""
        return {
            "decision": "DENIED",
            "reason": "UNRECOGNIZED_FACE",
            "detail": detail,
            "ble_distance_m": None,
            "ble_rssi": None,
            "ble_auth_method": None,
            "face_distance_m": face_dist,
        }

    if settings.get("face_distance_required"):
        max_face_m = float(settings.get("max_face_distance_m", 1.5))
        if face_dist is None or face_dist > max_face_m:
            msg = (
                f"Face at {face_dist:.2f}m (step within {max_face_m:.2f}m)"
                if face_dist is not None
                else f"Face distance unclear (step within {max_face_m:.2f}m)"
            )
            return {
                "decision": "WAIT_DISTANCE",
                "reason": "STEP_CLOSER",
                "detail": msg,
                "ble_distance_m": None,
                "ble_rssi": None,
                "ble_auth_method": None,
                "face_distance_m": face_dist,
            }

    ble_dist = None
    ble_rssi = None
    ble_method = None
    pending_session_id = None
    if settings.get("ble_required"):
        max_prox_m = float(settings.get("max_proximity_m", 1.5))
        ttl_sec = float(settings.get("proximity_ttl_sec", 6.0))
        window_sec = int(round(float(settings.get("proximity_window_sec", DEFAULT_PROXIMITY_WINDOW_SEC))))
        active_pending = pending_mgr.get_active_for_user(match.user_id)
        if active_pending is None:
            # Step 1 verified face -> start the 30s phone + BLE RSSI proximity timer; never accept pre-timer BLE cache
            return {
                "decision": "WAIT_PROXIMITY",
                "reason": "START_PROXIMITY_WINDOW",
                "detail": (
                    f"Face verified for {match.name}. Open your mobile app and click verify within {window_sec}s "
                    f"(BLE RSSI max {max_prox_m:.2f}m)."
                ),
                "ble_distance_m": None,
                "ble_rssi": None,
                "ble_auth_method": None,
                "face_distance_m": face_dist,
            }

        min_seen, pending_session_id = active_pending
        verdict = proximity.check_user(
            match.user_id,
            max_distance_m=max_prox_m,
            ttl_sec=ttl_sec,
            min_seen_mono=min_seen,
        )
        ble_dist = verdict.distance_m
        ble_rssi = verdict.smooth_rssi
        ble_method = verdict.auth_method
        if not verdict.in_range:
            if verdict.reason == "OUT_OF_RANGE" and ble_dist is not None:
                msg = f"Phone BLE at {ble_dist:.2f}m ({ble_rssi:.0f} dBm) — move within {max_prox_m:.2f}m"
            elif verdict.reason == "SIGNAL_EXPIRED":
                msg = "Phone BLE signal expired — tap app button again within timer"
            else:
                msg = (
                    f"Face verified ({match.name}) — tap app button to broadcast BLE & verify "
                    f"within {max_prox_m:.2f}m"
                )
            return {
                "decision": "WAIT_PROXIMITY",
                "reason": verdict.reason,
                "detail": msg,
                "ble_distance_m": ble_dist,
                "ble_rssi": ble_rssi,
                "ble_auth_method": ble_method,
                "face_distance_m": face_dist,
            }

    parts = []
    if ble_dist is not None:
        rssi_part = f", {ble_rssi:.0f} dBm" if ble_rssi is not None else ""
        parts.append(f"BLE {ble_dist:.2f}m{rssi_part} ({ble_method})")
    if face_dist is not None:
        parts.append(f"Face {face_dist:.2f}m")
    return {
        "decision": "GRANTED",
        "reason": "OK",
        "detail": " | ".join(parts),
        "ble_distance_m": ble_dist,
        "ble_rssi": ble_rssi,
        "ble_auth_method": ble_method,
        "face_distance_m": face_dist,
        "pending_session_id": pending_session_id,
    }


def _on_pending_proximity_timeout(expired_session: dict) -> None:
    """Deny access cleanly when the 30s mobile proximity window expires without valid BLE RSSI verification."""
    if not db.get_settings().get("ble_required"):
        return
    if mpu_leds.get_state() in ("UNLOCKED", "DENIED"):
        return
    win = int(round(float(expired_session.get("window_sec", DEFAULT_PROXIMITY_WINDOW_SEC))))
    name = str(expired_session.get("name") or "Unknown")
    role = str(expired_session.get("role") or "Resident")
    conf = float(expired_session.get("confidence") or 0.0)
    uid = expired_session.get("user_id")
    face_dist = expired_session.get("face_distance_m")
    ble_dist = expired_session.get("last_ble_distance_m")
    ble_reason = str(expired_session.get("last_ble_reason") or "WAITING_NEW_SIGNAL")
    source = str(expired_session.get("source") or "usb_camera")

    if ble_reason == "OUT_OF_RANGE" and ble_dist is not None:
        detail = f"Proximity timed out after {win}s (phone stayed out of range at {ble_dist:.2f}m)"
    elif expired_session.get("phone_tap_received"):
        detail = f"Proximity timed out after {win}s (phone tap received but no in-range BLE RSSI measured)"
    else:
        detail = f"Proximity verification timed out after {win}s without valid phone token & BLE RSSI"

    synth_match = _session_to_detection_match(expired_session, granted=False)
    eval_payload = {
        "decision": "DENIED",
        "reason": "PROXIMITY_TIMEOUT",
        "detail": detail,
        "ble_distance_m": ble_dist,
        "ble_rssi": expired_session.get("last_ble_rssi"),
        "ble_auth_method": expired_session.get("last_ble_auth_method"),
        "face_distance_m": face_dist,
    }
    getattr(logger, "warning", logger.info)(f"30s proximity verification timed out for {name}: {detail}")
    handle_access_decision(synth_match, source=source, evaluation=eval_payload)


def _session_to_detection_match(session: dict, granted: bool) -> DetectionMatch:
    uid = session.get("user_id")
    return DetectionMatch(
        name=str(session.get("name") or "Unknown"),
        user_id=int(uid) if uid is not None else None,
        role=str(session.get("role") or "Resident"),
        ble_mac=None,
        confidence=float(session.get("confidence") or 0.0),
        det_score=0.0,
        box=(0, 0, 0, 0),
        granted=granted,
        estimated_distance_m=session.get("face_distance_m"),
    )


pending_mgr = PendingVerificationManager(on_timeout_fn=_on_pending_proximity_timeout)


def _complete_verified_access(session: dict, verdict, source: str) -> tuple[dict, dict]:
    """Unlock door and emit logs/events once both Step 1 Face and Step 2 BLE RSSI proximity succeed."""
    face_dist = session.get("face_distance_m")
    parts = [f"BLE {verdict.distance_m:.2f}m"]
    if verdict.smooth_rssi is not None:
        parts[0] += f" ({verdict.smooth_rssi:.0f} dBm)"
    if verdict.auth_method:
        parts.append(verdict.auth_method)
    if face_dist is not None:
        parts.append(f"Face {face_dist:.2f}m")
    eval_payload = {
        "decision": "GRANTED",
        "reason": "OK",
        "detail": " | ".join(parts),
        "ble_distance_m": verdict.distance_m,
        "ble_rssi": verdict.smooth_rssi,
        "ble_auth_method": verdict.auth_method,
        "face_distance_m": face_dist,
        "_session_consumed": True,
    }
    synth_match = _session_to_detection_match(session, granted=True)
    log_entry = handle_access_decision(synth_match, source=source, evaluation=eval_payload)
    return log_entry, mpu_leds.get_countdown_info()


def _try_complete_pending_on_ble(res: dict) -> dict | None:
    """When a fresh authorized BLE sighting arrives, immediately evaluate/unlock any matching 30s session."""
    if not res.get("authorized") or res.get("user_id") is None:
        return None
    uid = int(res["user_id"])
    snap = pending_mgr.get_snapshot()
    if not snap.get("active") or int(snap.get("user_id") or -1) != uid:
        return None
    if mpu_leds.get_state() in ("UNLOCKED", "DENIED"):
        return None

    settings = db.get_settings()
    verdict = proximity.check_user(
        uid,
        max_distance_m=settings["max_proximity_m"],
        ttl_sec=settings["proximity_ttl_sec"],
        min_seen_mono=snap.get("started_mono"),
    )
    if verdict.in_range:
        session = pending_mgr.consume(session_id=snap["session_id"])
        if session is None:
            return None
        log_entry, cd_info = _complete_verified_access(session, verdict, source="face+ble")
        return {"unlocked": True, "log": log_entry, "countdown": cd_info}

    msg = (
        f"Phone BLE detected at {verdict.distance_m:.2f}m ({verdict.smooth_rssi:.0f} dBm) — "
        f"step within {settings['max_proximity_m']:.2f}m"
        if verdict.distance_m is not None and verdict.smooth_rssi is not None
        else snap.get("detail", "")
    )
    updated_snap = pending_mgr.update_ble_feedback(
        user_id=uid,
        reason=verdict.reason,
        distance_m=verdict.distance_m,
        rssi=verdict.smooth_rssi,
        auth_method=verdict.auth_method,
        detail=msg,
    )
    if updated_snap is not None:
        ui.send_message(
            "gate_event",
            {
                "decision": "WAIT_PROXIMITY",
                "name": updated_snap["name"],
                "role": updated_snap["role"],
                "confidence": updated_snap["confidence"],
                "reason": verdict.reason,
                "detail": msg,
                "ble_distance_m": verdict.distance_m,
                "ble_rssi": verdict.smooth_rssi,
                "ble_auth_method": verdict.auth_method,
                "face_distance_m": updated_snap.get("face_distance_m"),
                "pending_verification": updated_snap,
                "source": "ble_scanner",
            },
        )
    return {"unlocked": False, "reason": verdict.reason}


def handle_access_wait(
    match: DetectionMatch,
    evaluation: dict,
    source: str = "usb_camera",
) -> dict | None:
    settings = db.get_settings()
    pending_snap = None
    if evaluation.get("decision") == "WAIT_PROXIMITY" and match.user_id is not None:
        window_sec = float(settings.get("proximity_window_sec", DEFAULT_PROXIMITY_WINDOW_SEC))
        pending_snap, is_new = pending_mgr.start_or_refresh(
            match=match,
            source=source,
            window_sec=window_sec,
            detail=evaluation.get("detail", ""),
        )
        if is_new:
            proximity.reset_user_tracking(int(match.user_id))
        if is_new or mpu_leds.get_state() != "WAIT_PROXIMITY":
            rem_sec = float(pending_snap.get("remaining_sec") or window_sec)
            mpu_leds.trigger_wait(duration_sec=rem_sec)
            wait_ms = int(round((rem_sec + 2.0) * 1000))
            if _safe_bridge_call("proximity_wait_ms", wait_ms) is None:
                _safe_bridge_call("proximity_wait")
    else:
        mpu_leds.trigger_wait(duration_sec=3.0)
        _safe_bridge_call("proximity_wait")

    ui.send_message(
        "gate_event",
        {
            "decision": evaluation["decision"],
            "name": match.name,
            "role": match.role,
            "confidence": round(match.confidence, 3),
            "reason": evaluation.get("reason", ""),
            "detail": evaluation.get("detail", ""),
            "ble_distance_m": evaluation.get("ble_distance_m"),
            "ble_rssi": evaluation.get("ble_rssi"),
            "ble_auth_method": evaluation.get("ble_auth_method"),
            "face_distance_m": evaluation.get("face_distance_m"),
            "pending_verification": pending_snap or pending_mgr.get_snapshot(),
            "source": source,
        },
    )
    return pending_snap


def _trigger_mcu_unlock(
    user_name: str,
    confidence: float,
    unlock_duration_ms: int | None = None,
) -> tuple[str | None, dict]:
    """Start welcome animation + configured closing countdown synchronously on MCU and MPU LEDs."""
    if unlock_duration_ms is None:
        unlock_duration_ms = int(db.get_settings().get("unlock_duration_ms", DEFAULT_UNLOCK_DURATION_MS))
    intro_ms, hold_ms, total_ms = _estimate_unlock_timings(user_name, countdown_ms=unlock_duration_ms)
    mpu_leds.trigger_unlock(total_ms, intro_ms=intro_ms, countdown_ms=hold_ms, user_name=user_name)
    score_pct = int(round(max(0.0, min(1.0, float(confidence))) * 100))
    _safe_bridge_call("set_match_score", score_pct)
    res = _safe_bridge_call("unlock_door", user_name, total_ms)
    return res, mpu_leds.get_countdown_info()


def _trigger_mcu_deny(user_name: str | None = None) -> tuple[str | None, dict]:
    """Hold solid Red LEDs through momentary alert intro + 10s denied countdown on MCU and MPU."""
    intro_ms, hold_ms, total_ms = _estimate_deny_timings(DEFAULT_DENY_COUNTDOWN_MS)
    mpu_leds.trigger_deny(
        duration_ms=total_ms,
        intro_ms=intro_ms,
        countdown_ms=hold_ms,
        user_name=user_name,
    )
    res = _safe_bridge_call("deny_access")
    return res, mpu_leds.get_deny_countdown_info()


def handle_access_decision(
    match: DetectionMatch,
    source: str,
    evaluation: dict | None = None,
) -> dict:
    settings = db.get_settings()
    granted = (
        evaluation["decision"] == "GRANTED"
        if evaluation is not None
        else match.granted
    )
    if granted and evaluation is not None and not evaluation.get("_session_consumed"):
        sid = evaluation.get("pending_session_id")
        if sid is not None:
            consumed = pending_mgr.consume(session_id=int(sid))
            if consumed is None and mpu_leds.get_state() == "UNLOCKED":
                latest_logs = db.list_logs(limit=1)
                if latest_logs:
                    return latest_logs[0]

    pending_mgr.clear()
    camera_worker.reset_cycle()
    detail = evaluation.get("detail", "") if evaluation is not None else ""
    reason = evaluation.get("reason", "") if evaluation is not None else ""

    if granted:
        _, cd_info = _trigger_mcu_unlock(
            match.name,
            match.confidence,
            unlock_duration_ms=int(settings.get("unlock_duration_ms", DEFAULT_UNLOCK_DURATION_MS)),
        )
        decision = "GRANTED"
    else:
        _, cd_info = _trigger_mcu_deny(match.name)
        decision = "DENIED"

    camera_worker.record_detection(
        name=match.name,
        confidence=match.confidence,
        decision=decision,
        reason=reason,
        detail=detail,
        face_distance_m=evaluation.get("face_distance_m") if evaluation else match.estimated_distance_m,
        ble_distance_m=evaluation.get("ble_distance_m") if evaluation else None,
    )

    log_entry = db.log_access(
        user_id=match.user_id,
        detected_name=match.name,
        confidence=match.confidence,
        source=source,
        decision=decision,
        detail=detail,
    )
    ui.send_message(
        "gate_event",
        {
            "decision": decision,
            "name": match.name,
            "role": match.role,
            "confidence": round(match.confidence, 3),
            "reason": reason,
            "detail": detail,
            "countdown": cd_info,
            "ble_distance_m": evaluation.get("ble_distance_m") if evaluation else None,
            "ble_rssi": evaluation.get("ble_rssi") if evaluation else None,
            "ble_auth_method": evaluation.get("ble_auth_method") if evaluation else None,
            "face_distance_m": evaluation.get("face_distance_m") if evaluation else match.estimated_distance_m,
            "pending_verification": pending_mgr.get_snapshot(),
            "source": source,
            "timestamp": log_entry["created_at"],
        },
    )
    return log_entry


camera_worker = CameraWorker(
    engine=engine,
    get_gallery_fn=get_gallery,
    get_settings_fn=db.get_settings,
    on_access_decision_fn=handle_access_decision,
    evaluate_access_fn=evaluate_gate_access,
    on_access_wait_fn=handle_access_wait,
    get_gate_state_fn=mpu_leds.get_state,
)


# --- API Endpoints ---

async def api_health():
    settings = db.get_settings()
    cam_status = camera_worker.get_status()
    gallery = get_gallery()
    users = db.list_users()
    mcu_status = _safe_bridge_call("get_lock_status")
    mcu_phase = _safe_bridge_call("get_gate_phase")
    return {
        "status": "ok",
        "models_loaded": True,
        "enrolled_users": len(users),
        "active_embeddings": len(gallery),
        "mcu_bridge_connected": mcu_status is not None,
        "mcu_lock_status": mcu_status or mpu_leds.get_state(),
        "mcu_gate_phase": mcu_phase or mpu_leds.get_state(),
        "door_countdown": mpu_leds.get_countdown_info(),
        "deny_countdown": mpu_leds.get_deny_countdown_info(),
        "pending_verification": pending_mgr.get_snapshot(),
        "camera": cam_status,
        "settings": settings,
        "ble_proximity": proximity.get_status(
            ble_required=settings["ble_required"],
            max_distance_m=settings["max_proximity_m"],
            ttl_sec=settings["proximity_ttl_sec"],
        ),
    }


async def api_auth_login(request: Request):
    client_key = request.client.host if request.client and request.client.host else "unknown"
    _login_limiter.check_allowed(client_key)
    body = await _read_json_dict(request)
    pin = str(body.get("pin", "")).strip()
    if not db.verify_admin_pin(pin):
        _login_limiter.record_failure(client_key)
        raise HTTPException(status_code=401, detail="Invalid Admin PIN.")
    _login_limiter.record_success(client_key)
    return {"token": _issue_admin_token(), "expires_in_sec": TOKEN_TTL_SEC}


async def api_auth_change_pin(request: Request):
    _require_admin(request)
    body = await _read_json_dict(request)
    new_pin = str(body.get("new_pin", "")).strip()
    if len(new_pin) < 4:
        raise HTTPException(status_code=400, detail="PIN must be at least 4 characters.")
    db.update_admin_pin(new_pin)
    return {"ok": True}


async def api_list_users(request: Request):
    _require_admin(request)
    return {"users": db.list_users()}


def _enroll_frame(
    frame,
    name: str,
    role: str,
    ble_mac: str | None,
    sample_label: str,
) -> dict:
    """Validate single face in frame, store SFace embedding + portrait photo, and refresh gallery."""
    try:
        embedding, meta, thumb_jpeg = engine.extract_single_face_with_thumbnail(frame)
        user = db.enroll_user_sample(
            name=name,
            embedding=embedding,
            role=role,
            ble_mac=ble_mac,
            sample_label=sample_label,
            photo_jpeg=thumb_jpeg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    refresh_gallery()
    return {"user": user, "detection": meta}


async def api_enroll_user(request: Request):
    _require_admin(request)
    body = await _read_json_dict(request)
    name = str(body.get("name", "")).strip()
    role = str(body.get("role", "Resident")).strip() or "Resident"
    ble_mac = body.get("ble_mac")
    image_b64 = str(body.get("image_base64", "")).strip()
    sample_label = str(body.get("sample_label", "enroll")).strip() or "enroll"

    if not name:
        raise HTTPException(status_code=400, detail="User name is required.")
    if not image_b64:
        raise HTTPException(status_code=400, detail="image_base64 is required.")

    try:
        frame = engine.decode_base64_image(image_b64)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _enroll_frame(frame, name=name, role=role, ble_mac=ble_mac, sample_label=sample_label)


async def api_enroll_usb_camera(request: Request):
    """Capture a clean frame directly from the UNO Q USB webcam and enroll the user."""
    _require_admin(request)
    body = await _read_json_dict(request)
    name = str(body.get("name", "")).strip()
    role = str(body.get("role", "Resident")).strip() or "Resident"
    ble_mac = body.get("ble_mac")

    if not name:
        raise HTTPException(status_code=400, detail="User name is required.")

    frame = camera_worker.get_latest_raw_frame()
    if frame is None:
        raise HTTPException(
            status_code=400,
            detail="UNO Q USB webcam is not active. Connect and start the USB webcam first.",
        )

    _safe_bridge_call("flash_capture")
    return _enroll_frame(frame, name=name, role=role, ble_mac=ble_mac, sample_label="usb_camera")


async def api_toggle_user(user_id: int, request: Request):
    _require_admin(request)
    body = await _read_json_dict(request)
    is_active = bool(body.get("is_active", True))
    updated = db.set_user_active(user_id, is_active)
    if updated is None:
        raise HTTPException(status_code=404, detail="User not found.")
    refresh_gallery()
    return {"user": updated}


async def api_delete_user(user_id: int, request: Request):
    _require_admin(request)
    deleted = db.delete_user(user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="User not found.")
    refresh_gallery()
    return {"deleted": True, "user_id": user_id}


async def api_user_photo(user_id: int, request: Request):
    _require_admin(request)
    photo = db.get_user_photo(user_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="No photo stored for this user.")
    return Response(
        content=photo,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


async def api_user_embeddings(user_id: int, request: Request):
    _require_admin(request)
    data = db.get_user_embeddings(user_id)
    if data is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return data


def _serve_text_asset(
    filename: str,
    missing_detail: str,
    media_type: str = "text/html; charset=utf-8",
) -> Response:
    page_path = APP_DIR / "assets" / filename
    if not page_path.exists():
        raise HTTPException(status_code=404, detail=missing_detail)
    return Response(
        content=page_path.read_text(encoding="utf-8"),
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )


async def api_squares_terminal_js():
    return _serve_text_asset(
        "squares-terminal.js",
        "Squares terminal script not found.",
        media_type="application/javascript; charset=utf-8",
    )


async def api_beui_pills_css():
    return _serve_text_asset(
        "beui-pills.css",
        "Button stylesheet not found.",
        media_type="text/css; charset=utf-8",
    )


async def api_beui_pills_js():
    return _serve_text_asset(
        "beui-pills.js",
        "Pill tabs script not found.",
        media_type="application/javascript; charset=utf-8",
    )


async def api_dotted_waves_js():
    return _serve_text_asset(
        "dotted-waves.js",
        "Dotted waves script not found.",
        media_type="application/javascript; charset=utf-8",
    )


async def api_spectral_tiles_js():
    return _serve_text_asset(
        "spectral-tiles.js",
        "Spectral tiles script not found.",
        media_type="application/javascript; charset=utf-8",
    )


async def api_stipple_gradient_js():
    return _serve_text_asset(
        "stipple-gradient.js",
        "Stipple gradient script not found.",
        media_type="application/javascript; charset=utf-8",
    )


async def api_personnel_page():
    return _serve_text_asset("personnel.html", "Personnel page not found.")


async def api_logs_page():
    return _serve_text_asset("logs.html", "Logs page not found.")


async def api_admin_page():
    return _serve_text_asset("admin.html", "Admin page not found.")


async def api_verify_image(request: Request):
    """Run live YuNet+SFace face verification (+ Phase 2 proximity/distance checks) on a frame."""
    body = await _read_json_dict(request)
    image_b64 = str(body.get("image_base64", "")).strip()
    if not image_b64:
        raise HTTPException(status_code=400, detail="image_base64 is required.")

    try:
        frame = engine.decode_base64_image(image_b64)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = db.get_settings()
    gallery = get_gallery()
    matches, _ = engine.recognize_frame(
        frame,
        gallery=gallery,
        similarity_threshold=settings["similarity_threshold"],
        annotate=False,
        focal_px=settings.get("camera_focal_px", 0.0),
    )
    if not matches:
        return {
            "faces_detected": 0,
            "decision": "NO_FACE",
            "name": None,
            "confidence": 0.0,
            "matches": [],
        }

    granted_faces = [m for m in matches if m.granted]
    best = (
        max(granted_faces, key=lambda m: m.confidence)
        if granted_faces
        else max(matches, key=lambda m: m.confidence)
    )
    evaluation = evaluate_gate_access(best, settings)
    if evaluation["decision"] == "WAIT_PROXIMITY":
        pending_snap = handle_access_wait(best, evaluation, source="web_camera")
        return {
            "faces_detected": len(matches),
            "decision": "WAIT_PROXIMITY",
            "reason": evaluation.get("reason", ""),
            "detail": evaluation.get("detail", ""),
            "name": best.name,
            "role": best.role,
            "confidence": round(best.confidence, 4),
            "threshold": settings["similarity_threshold"],
            "ble_distance_m": evaluation.get("ble_distance_m"),
            "ble_rssi": evaluation.get("ble_rssi"),
            "face_distance_m": evaluation.get("face_distance_m"),
            "pending_verification": pending_snap,
            "countdown": mpu_leds.get_countdown_info(),
            "matches": [
                {
                    "name": m.name,
                    "confidence": round(m.confidence, 4),
                    "granted": m.granted,
                    "estimated_distance_m": m.estimated_distance_m,
                    "box": list(m.box),
                }
                for m in matches
            ],
        }

    # Single-frame still check resolves camera distance prompt to DENIED
    if evaluation["decision"] == "WAIT_DISTANCE":
        evaluation = dict(evaluation, decision="DENIED")
    log_entry = handle_access_decision(best, source="web_camera", evaluation=evaluation)
    return {
        "faces_detected": len(matches),
        "decision": log_entry["decision"],
        "reason": evaluation.get("reason", ""),
        "detail": evaluation.get("detail", ""),
        "name": best.name,
        "role": best.role,
        "confidence": round(best.confidence, 4),
        "threshold": settings["similarity_threshold"],
        "ble_distance_m": evaluation.get("ble_distance_m"),
        "face_distance_m": evaluation.get("face_distance_m"),
        "countdown": (
            mpu_leds.get_countdown_info()
            if log_entry["decision"] == "GRANTED"
            else mpu_leds.get_deny_countdown_info()
        ),
        "matches": [
            {
                "name": m.name,
                "confidence": round(m.confidence, 4),
                "granted": m.granted,
                "estimated_distance_m": m.estimated_distance_m,
                "box": list(m.box),
            }
            for m in matches
        ],
    }


async def api_logs(
    limit: int = 30,
    decision: str | None = None,
    source: str | None = None,
    q: str | None = None,
):
    return {
        "logs": db.list_logs(limit=limit, decision=decision, source=source, search=q),
    }


async def api_update_settings(request: Request):
    _require_admin(request)
    body = await _read_json_dict(request)
    try:
        updated = db.update_settings(
            similarity_threshold=body.get("similarity_threshold"),
            unlock_duration_ms=body.get("unlock_duration_ms"),
            ble_required=body.get("ble_required"),
            ble_strict_dynamic=body.get("ble_strict_dynamic"),
            max_proximity_m=body.get("max_proximity_m"),
            proximity_ttl_sec=body.get("proximity_ttl_sec"),
            proximity_window_sec=body.get("proximity_window_sec"),
            path_loss_n=body.get("path_loss_n"),
            face_distance_required=body.get("face_distance_required"),
            max_face_distance_m=body.get("max_face_distance_m"),
            camera_focal_px=body.get("camera_focal_px"),
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.get("ble_required") is False and not updated.get("ble_required"):
        pending_mgr.clear()
        if mpu_leds.get_state() == "WAIT_PROXIMITY":
            mpu_leds.set_standby()
            _safe_bridge_call("lock_now")
    return {"settings": updated}


def _handle_ble_sighting(body: dict) -> dict:
    settings = db.get_settings()
    res = proximity.process_sighting(
        rssi=body.get("rssi"),
        address=body.get("address"),
        service_uuids=body.get("service_uuids"),
        service_data_hex=body.get("service_data_hex"),
        manufacturer_data_hex=body.get("manufacturer_data_hex"),
        local_name=body.get("local_name"),
        token_hint=body.get("token_hint"),
        path_loss_n=settings["path_loss_n"],
        ttl_sec=settings["proximity_ttl_sec"],
        adapter=str(body.get("adapter") or "hci0"),
        strict_dynamic=settings["ble_strict_dynamic"],
    )
    if res.get("authorized"):
        ui.send_message("proximity_event", res)
        pending_res = _try_complete_pending_on_ble(res)
        if pending_res is not None:
            res = dict(res, pending_outcome=pending_res)
    return res


async def api_ble_sighting(request: Request):
    _require_ble_bridge(request)
    body = await _read_json_dict(request)
    return _handle_ble_sighting(body)


async def api_ble_heartbeat(request: Request):
    _require_ble_bridge(request)
    body = await _read_json_dict(request, allow_empty=True)
    adapter = str(body.get("adapter") or "hci0")
    host_lan_ip = body.get("host_lan_ip")
    proximity.record_scanner_heartbeat(adapter=adapter, host_lan_ip=host_lan_ip)
    return {"ok": True, "adapter": adapter}


async def api_ble_test_sighting(request: Request):
    _require_admin(request)
    body = await _read_json_dict(request)
    return _handle_ble_sighting(body)


async def api_phone_challenge(request: Request):
    """Issue a short-lived one-time BLE advertising nonce for an enrolled user's phone app."""
    body = await _read_json_dict(request)
    try:
        user_id = int(body.get("user_id"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Valid user_id is required.") from exc

    user = db.get_user(user_id)
    if user is None or not user["is_active"]:
        raise HTTPException(status_code=404, detail="Active user not found.")

    # Allow either Admin session OR valid HMAC signature using the phone's enrolled ble_secret
    admin_ok = _verify_admin_token(request.headers.get("X-Admin-Token"))
    if not admin_ok:
        try:
            ts = int(body.get("timestamp"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=401, detail="Timestamp and signature required.") from exc
        if abs(time.time() - ts) > 120:
            raise HTTPException(status_code=401, detail="Challenge timestamp expired.")
        sig = str(body.get("signature", "")).strip().lower()
        secret = str(user.get("ble_secret") or "")
        if not secret:
            raise HTTPException(status_code=403, detail="User BLE secret not provisioned.")
        try:
            secret_bytes = bytes.fromhex(secret)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="User BLE secret is invalid.") from exc
        expected = hmac.new(
            secret_bytes,
            f"challenge:{user_id}:{ts}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if not sig or not hmac.compare_digest(sig, expected):
            raise HTTPException(status_code=401, detail="Invalid phone signature.")

    try:
        challenge = proximity.issue_challenge(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return challenge


def _verify_phone_request(request: Request) -> dict:
    """Authenticate companion mobile app requests via per-user HMAC-SHA256 headers."""
    try:
        user_id = int(request.headers.get("X-Phone-User-Id", ""))
        ts = int(request.headers.get("X-Phone-Timestamp", ""))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=401,
            detail="X-Phone-User-Id and X-Phone-Timestamp headers are required.",
        ) from exc

    if abs(time.time() - ts) > 120:
        raise HTTPException(status_code=401, detail="Phone request timestamp expired.")

    sig = str(request.headers.get("X-Phone-Signature", "")).strip().lower()
    if not sig:
        raise HTTPException(status_code=401, detail="X-Phone-Signature header is required.")

    user = db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="User account is deactivated.")

    secret = str(user.get("ble_secret") or "")
    if not secret:
        raise HTTPException(status_code=403, detail="User BLE secret not provisioned.")

    msg = f"{request.method.upper()}:{request.url.path}:{ts}".encode("utf-8")
    try:
        secret_bytes = bytes.fromhex(secret)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="User BLE secret is invalid.") from exc
    expected = hmac.new(secret_bytes, msg, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=401, detail="Invalid phone request signature.")
    return user


async def api_phone_profile(request: Request):
    user = _verify_phone_request(request)
    settings = db.get_settings()
    return {
        "user": {
            "id": int(user["id"]),
            "name": user["name"],
            "role": user["role"],
            "is_active": bool(user["is_active"]),
            "tx_power_1m": user["tx_power_1m"],
            "ble_mac": user["ble_mac"],
            "ble_token": user["ble_token"],
            "has_photo": bool(user["has_photo"]),
            "sample_count": int(user["sample_count"]),
            "created_at": user["created_at"],
            "photo_url": "/api/phone/photo" if user["has_photo"] else None,
        },
        "service_uuid": DEFAULT_BLE_SERVICE_UUID,
        "gate_settings": {
            "ble_required": settings["ble_required"],
            "ble_strict_dynamic": settings["ble_strict_dynamic"],
            "max_proximity_m": settings["max_proximity_m"],
            "proximity_ttl_sec": settings["proximity_ttl_sec"],
            "unlock_duration_ms": settings["unlock_duration_ms"],
        },
    }


async def api_phone_photo(request: Request):
    user = _verify_phone_request(request)
    photo = db.get_user_photo(int(user["id"]))
    if photo is None:
        raise HTTPException(status_code=404, detail="No photo stored for this user.")
    return Response(
        content=photo,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


async def api_phone_logs(request: Request):
    user = _verify_phone_request(request)
    try:
        limit = int(request.query_params.get("limit", "40"))
    except ValueError:
        limit = 40
    data = db.list_user_logs(int(user["id"]), limit=limit)
    return {
        "user_id": int(user["id"]),
        "name": user["name"],
        **data,
    }


async def api_phone_status(request: Request):
    user = _verify_phone_request(request)
    settings = db.get_settings()
    prox = proximity.get_user_live_status(
        user_id=int(user["id"]),
        max_distance_m=settings["max_proximity_m"],
        ttl_sec=settings["proximity_ttl_sec"],
    )
    return {
        "user_id": int(user["id"]),
        "name": user["name"],
        "ble_required": settings["ble_required"],
        "ble_strict_dynamic": settings["ble_strict_dynamic"],
        "unlock_duration_ms": settings["unlock_duration_ms"],
        "proximity_window_sec": settings["proximity_window_sec"],
        "proximity": prox,
        "pending_verification": pending_mgr.get_snapshot(),
        "door_countdown": mpu_leds.get_countdown_info(),
        "server_time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def _authenticate_phone_tap_user(request: Request, body: dict) -> dict:
    """Authenticate phone proximity-tap using HMAC headers or enrolled user_id + BLE token."""
    has_hmac_headers = all(
        request.headers.get(h) for h in ("X-Phone-User-Id", "X-Phone-Timestamp", "X-Phone-Signature")
    )
    if has_hmac_headers:
        return _verify_phone_request(request)

    try:
        user_id = int(body.get("user_id"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Phone HMAC headers or valid user_id + token required.") from exc

    raw_token = str(body.get("token") or request.headers.get("X-Phone-Token") or "").strip()
    if raw_token.upper().startswith("AG:"):
        raw_token = raw_token[3:].strip()
    if not raw_token:
        raise HTTPException(status_code=401, detail="Phone token is required.")

    user = db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="User account is deactivated.")

    settings = db.get_settings()
    token_ok = False
    try:
        payload_bytes = bytes.fromhex(raw_token)
        creds = {c.user_id: c for c in db.load_ble_credentials()}
        matched_uid = verify_rotating_ble_payload(payload_bytes, creds)
        if matched_uid is not None and int(matched_uid) == int(user["id"]):
            token_ok = True
    except ValueError:
        pass

    if not token_ok and not settings.get("ble_strict_dynamic"):
        stored_tok = str(user.get("ble_token") or "").strip().lower()
        if stored_tok and hmac.compare_digest(raw_token.lower(), stored_tok):
            token_ok = True

    if not token_ok:
        raise HTTPException(status_code=401, detail="Invalid or expired phone token.")
    return user


async def api_phone_proximity_tap(request: Request):
    """Receive Step-2 mobile button tap within 30s and unlock ONLY if fresh BLE RSSI is in range."""
    body = await _read_json_dict(request, allow_empty=True)
    user = _authenticate_phone_tap_user(request, body)
    uid = int(user["id"])

    snap = pending_mgr.get_snapshot()
    if not snap.get("active"):
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "unlocked": False,
                "reason": "NO_PENDING_VERIFICATION",
                "detail": "No active 30-second face verification session. Verify your face at the camera first.",
            },
        )
    if int(snap.get("user_id") or -1) != uid:
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "unlocked": False,
                "reason": "USER_MISMATCH",
                "detail": f"Phone credentials belong to {user['name']}, not face-verified user {snap['name']}.",
            },
        )

    pending_mgr.mark_phone_tap(uid)
    settings = db.get_settings()
    verdict = proximity.check_user(
        user_id=uid,
        max_distance_m=settings["max_proximity_m"],
        ttl_sec=settings["proximity_ttl_sec"],
        min_seen_mono=snap.get("started_mono"),
    )

    if not verdict.in_range:
        if verdict.reason == "OUT_OF_RANGE" and verdict.distance_m is not None:
            detail = (
                f"Phone token verified, but BLE RSSI is out of range ({verdict.distance_m:.2f}m, "
                f"{verdict.smooth_rssi:.0f} dBm; max {settings['max_proximity_m']:.2f}m)."
            )
        else:
            detail = (
                f"Phone token verified; awaiting fresh BLE RSSI measurement on hci0 within "
                f"{settings['max_proximity_m']:.2f}m ({verdict.reason})."
            )
        updated_snap = pending_mgr.update_ble_feedback(
            user_id=uid,
            reason=verdict.reason,
            distance_m=verdict.distance_m,
            rssi=verdict.smooth_rssi,
            auth_method="phone_tap",
            detail=detail,
        )
        ui.send_message(
            "gate_event",
            {
                "decision": "WAIT_PROXIMITY",
                "name": snap["name"],
                "role": snap["role"],
                "confidence": snap["confidence"],
                "reason": verdict.reason,
                "detail": detail,
                "ble_distance_m": verdict.distance_m,
                "ble_rssi": verdict.smooth_rssi,
                "ble_auth_method": verdict.auth_method,
                "face_distance_m": snap.get("face_distance_m"),
                "pending_verification": updated_snap or snap,
                "source": "phone_tap",
            },
        )
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "unlocked": False,
                "reason": verdict.reason,
                "detail": detail,
                "ble_distance_m": verdict.distance_m,
                "smooth_rssi": verdict.smooth_rssi,
                "pending_verification": updated_snap or snap,
            },
        )

    session = pending_mgr.consume(session_id=snap["session_id"])
    if session is None:
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "unlocked": False,
                "reason": "SESSION_CONSUMED",
                "detail": "Verification session already completed or expired.",
            },
        )

    log_entry, cd_info = _complete_verified_access(session, verdict, source="phone_tap+ble")
    return {
        "ok": True,
        "unlocked": True,
        "decision": "GRANTED",
        "user_id": uid,
        "name": user["name"],
        "ble_distance_m": verdict.distance_m,
        "smooth_rssi": verdict.smooth_rssi,
        "auth_method": f"tap+{verdict.auth_method}",
        "countdown": cd_info,
        "log": log_entry,
    }


def _detect_lan_ipv4() -> str | None:
    """Return the host's primary non-loopback LAN IPv4 address (including offline hotspots)."""
    reported = proximity.get_host_lan_ip()
    if reported:
        return reported
    for probe_ip in ("8.8.8.8", "192.168.137.1", "10.0.0.1", "192.168.1.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(0.3)
                sock.connect((probe_ip, 80))
                ip = sock.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    return None


async def api_user_pairing_qr(user_id: int, request: Request):
    """Generate a one-time onboarding pairing JSON + crisp ISO-18004 QR SVG for mobile app setup."""
    from urllib.parse import urlsplit

    _require_admin(request)
    user = db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    override_url = str(request.query_params.get("base_url", "")).strip().rstrip("/")
    if override_url:
        parsed = urlsplit(override_url if "://" in override_url else f"https://{override_url}")
        scheme = parsed.scheme or "https"
        host_only = (parsed.hostname or "").lower()
        port_part = f":{parsed.port}" if parsed.port else ""
        if host_only in ("127.0.0.1", "localhost", "::1", ""):
            lan_ip = _detect_lan_ipv4()
            base_url = f"{scheme}://{lan_ip}{port_part}" if lan_ip else override_url
        else:
            base_url = override_url
    else:
        scheme = (request.headers.get("X-Forwarded-Proto") or request.url.scheme or "https").split(",")[0].strip()
        host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or request.url.netloc or "").split(",")[0].strip()
        host_name = host.split(":")[0].lower()
        if not host or host_name in ("127.0.0.1", "localhost"):
            lan_ip = _detect_lan_ipv4()
            if lan_ip:
                port_part = f":{host.split(':', 1)[1]}" if ":" in host else ":7000"
                host = f"{lan_ip}{port_part}"
        base_url = f"{scheme}://{host}".rstrip("/") if host else ""

    payload = {
        "v": 1,
        "user_id": int(user["id"]),
        "name": str(user["name"]),
        "role": str(user["role"]),
        "uuid": DEFAULT_BLE_SERVICE_UUID,
        "token": str(user.get("ble_token") or ""),
        "secret": str(user.get("ble_secret") or ""),
        "tx_power_1m": float(user.get("tx_power_1m") or -59.0),
        "base_url": base_url,
    }
    payload_text = json.dumps(payload, separators=(",", ":"))
    try:
        svg = render_qr_svg(payload_text, border=4, box_size=6)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "user_id": int(user["id"]),
        "name": str(user["name"]),
        "payload": payload,
        "payload_json": payload_text,
        "svg": svg,
    }


async def api_update_user_ble(user_id: int, request: Request):
    _require_admin(request)
    body = await _read_json_dict(request)
    try:
        updated = db.update_user_ble(
            user_id=user_id,
            ble_mac=body.get("ble_mac"),
            clear_mac=bool(body.get("clear_mac", False)),
            tx_power_1m=body.get("tx_power_1m"),
            rotate_credentials=bool(body.get("rotate_credentials", False)),
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="User not found.")
    refresh_gallery()
    return {"user": updated}


async def api_start_ble_calibration(user_id: int, request: Request):
    _require_admin(request)
    body = await _read_json_dict(request, allow_empty=True)
    raw_dur = body.get("duration_sec", 6.0)
    if isinstance(raw_dur, bool):
        raise HTTPException(status_code=400, detail="duration_sec must be a finite number.")
    try:
        duration_sec = float(raw_dur)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="duration_sec must be a finite number.") from exc
    if not math.isfinite(duration_sec):
        raise HTTPException(status_code=400, detail="duration_sec must be a finite number.")
    try:
        return proximity.start_calibration(user_id, duration_sec=duration_sec)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def api_get_ble_calibration(user_id: int, request: Request):
    _require_admin(request)
    if db.get_user(user_id) is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return proximity.get_calibration_status(user_id)


async def api_door_unlock(request: Request):
    _require_admin(request)
    pending_mgr.clear()
    res, cd_info = _trigger_mcu_unlock("Admin", 1.0)
    db.log_access(None, "Admin Manual Unlock", 1.0, "admin_override", "GRANTED")
    ui.send_message(
        "gate_event",
        {
            "decision": "GRANTED",
            "name": "Admin Manual Unlock",
            "role": "Admin",
            "confidence": 1.0,
            "countdown": cd_info,
            "source": "admin_override",
        },
    )
    return {"ok": True, "mcu_response": res, "gate_status": mpu_leds.get_state(), "countdown": cd_info}


async def api_door_lock(request: Request):
    _require_admin(request)
    pending_mgr.clear()
    camera_worker.reset_cycle()
    mpu_leds.set_standby()
    res = _safe_bridge_call("lock_now")
    ui.send_message(
        "gate_event",
        {
            "decision": "LOCKED",
            "name": "Manual Lock",
            "confidence": 0.0,
            "source": "admin_override",
        },
    )
    return {"ok": True, "mcu_response": res, "gate_status": mpu_leds.get_state()}


async def api_camera_start(request: Request):
    _require_admin(request)
    status = camera_worker.set_enabled(True)
    _safe_bridge_call("set_camera_paused", 0)
    logger.info("USB camera capture started from dashboard.")
    return {"ok": True, "camera": status}


async def api_camera_stop(request: Request):
    _require_admin(request)
    pending_mgr.clear()
    if mpu_leds.get_state() == "WAIT_PROXIMITY":
        mpu_leds.set_standby()
    status = camera_worker.set_enabled(False)
    _safe_bridge_call("set_camera_paused", 1)
    logger.info("USB camera capture stopped from dashboard.")
    return {"ok": True, "camera": status}


def api_frame():
    jpg = camera_worker.get_latest_jpeg()
    return Response(
        content=jpg,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


def api_stream():
    def generate():
        last_seq = -1
        while True:
            jpg, seq = camera_worker.get_latest_frame(last_seq=last_seq, timeout=1.0)
            last_seq = seq
            header = (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
            )
            yield header + jpg + b"\r\n"

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


ui.expose_api("GET", "/assets/squares-terminal.js", api_squares_terminal_js)
ui.expose_api("GET", "/assets/beui-pills.css", api_beui_pills_css)
ui.expose_api("GET", "/assets/beui-pills.js", api_beui_pills_js)
ui.expose_api("GET", "/assets/dotted-waves.js", api_dotted_waves_js)
ui.expose_api("GET", "/assets/spectral-tiles.js", api_spectral_tiles_js)
ui.expose_api("GET", "/assets/stipple-gradient.js", api_stipple_gradient_js)
ui.expose_api("GET", "/logs", api_logs_page)
ui.expose_api("GET", "/admin", api_admin_page)
ui.expose_api("GET", "/personnel", api_personnel_page)
ui.expose_api("GET", "/api/health", api_health)
ui.expose_api("POST", "/api/auth/login", api_auth_login)
ui.expose_api("POST", "/api/auth/change-pin", api_auth_change_pin)
ui.expose_api("GET", "/api/users", api_list_users)
ui.expose_api("GET", "/api/users/{user_id}/photo", api_user_photo)
ui.expose_api("GET", "/api/users/{user_id}/embeddings", api_user_embeddings)
ui.expose_api("POST", "/api/enroll", api_enroll_user)
ui.expose_api("POST", "/api/enroll/usb-camera", api_enroll_usb_camera)
ui.expose_api("POST", "/api/camera/start", api_camera_start)
ui.expose_api("POST", "/api/camera/stop", api_camera_stop)
ui.expose_api("POST", "/api/users/{user_id}/toggle", api_toggle_user)
ui.expose_api("POST", "/api/users/{user_id}/ble", api_update_user_ble)
ui.expose_api("POST", "/api/users/{user_id}/ble/calibrate", api_start_ble_calibration)
ui.expose_api("GET", "/api/users/{user_id}/ble/calibrate", api_get_ble_calibration)
ui.expose_api("GET", "/api/users/{user_id}/pairing-qr", api_user_pairing_qr)
ui.expose_api("DELETE", "/api/users/{user_id}", api_delete_user)
ui.expose_api("POST", "/api/verify-image", api_verify_image)
ui.expose_api("GET", "/api/logs", api_logs)
ui.expose_api("POST", "/api/settings", api_update_settings)
ui.expose_api("POST", "/api/ble/sighting", api_ble_sighting)
ui.expose_api("POST", "/api/ble/heartbeat", api_ble_heartbeat)
ui.expose_api("POST", "/api/ble/test-sighting", api_ble_test_sighting)
ui.expose_api("POST", "/api/phone/challenge", api_phone_challenge)
ui.expose_api("GET", "/api/phone/profile", api_phone_profile)
ui.expose_api("GET", "/api/phone/photo", api_phone_photo)
ui.expose_api("GET", "/api/phone/logs", api_phone_logs)
ui.expose_api("GET", "/api/phone/status", api_phone_status)
ui.expose_api("POST", "/api/phone/proximity-tap", api_phone_proximity_tap)
ui.expose_api("POST", "/api/door/unlock", api_door_unlock)
ui.expose_api("POST", "/api/door/lock", api_door_lock)
ui.expose_api("GET", "/api/frame.jpg", api_frame)
ui.expose_api("GET", "/api/stream", api_stream)


def main():
    logger.info(f"Starting Face Access Gate. Active gallery samples: {len(get_gallery())}")
    camera_worker.start()
    try:
        App.run()
    finally:
        pending_mgr.stop()
        camera_worker.stop()
        mpu_leds.stop()


if __name__ == "__main__":
    main()
