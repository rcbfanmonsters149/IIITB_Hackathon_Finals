"""Main application entrypoint for Arduino UNO Q Face Access Gate."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import sys
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse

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
    SFACE_MODEL_PATH,
    YUNET_MODEL_PATH,
)
from db import GateDB, GalleryEntry
from face_engine import DetectionMatch, FaceEngine
from proximity import ProximityManager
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


def _estimate_unlock_timings(user_name: str) -> tuple[int, int]:
    """Match sketch.ino welcome scroll + 5s closing countdown durations in milliseconds."""
    cleaned = "".join(c.upper() for c in str(user_name or "") if c.isalnum() or c in " -").strip()[:14]
    msg = f"OK {cleaned}" if cleaned else "OK ACCESS"
    px_width = sum(2 if c == " " else 4 for c in msg)
    scroll_ms = max(1400, (px_width + 13) * 65)
    intro_ms = 1840 + scroll_ms
    total_ms = intro_ms + 5000 + 400
    return intro_ms, total_ms


class MpuLedController:
    """Drives the UNO Q Linux-side onboard RGB LED1 (user-red1/green1/blue1) and timed lock state."""

    _LED_PATHS = {
        "r": Path("/dev/leds/builtin/led1_r/brightness"),
        "g": Path("/dev/leds/builtin/led1_g/brightness"),
        "b": Path("/dev/leds/builtin/led1_b/brightness"),
    }

    def __init__(self):
        self._lock = threading.Lock()
        self._state = "LOCKED"
        self._unlock_started_mono = 0.0
        self._unlock_intro_sec = 0.0
        self._countdown_sec = 5.0
        self._revert_timer: threading.Timer | None = None
        self.set_standby()

    def _write_rgb(self, r: int, g: int, b: int) -> None:
        values = {"r": r, "g": g, "b": b}
        for ch, path in self._LED_PATHS.items():
            try:
                if path.exists():
                    path.write_text(str(values[ch]), encoding="utf-8")
            except OSError:
                pass

    def _schedule_revert(self, delay_sec: float) -> None:
        if self._revert_timer is not None:
            self._revert_timer.cancel()
        self._revert_timer = threading.Timer(delay_sec, self.set_standby)
        self._revert_timer.daemon = True
        self._revert_timer.start()

    def set_standby(self) -> None:
        with self._lock:
            self._state = "LOCKED"
            self._unlock_started_mono = 0.0
            self._unlock_intro_sec = 0.0
            self._write_rgb(0, 0, 1)  # Blue standby

    def trigger_unlock(self, duration_ms: int, intro_ms: int = 0) -> None:
        with self._lock:
            self._state = "UNLOCKED"
            self._unlock_started_mono = time.monotonic()
            self._unlock_intro_sec = max(0.0, intro_ms / 1000.0)
            self._write_rgb(0, 1, 0)  # Green granted
            self._schedule_revert(max(1.0, duration_ms / 1000.0))

    def get_countdown_info(self) -> dict:
        with self._lock:
            if self._state != "UNLOCKED":
                return {"phase": self._state, "intro_remaining_ms": 0, "countdown_remaining_sec": 0}
            elapsed = time.monotonic() - self._unlock_started_mono
            if elapsed < self._unlock_intro_sec:
                return {
                    "phase": "ANIMATING",
                    "intro_remaining_ms": int(round((self._unlock_intro_sec - elapsed) * 1000)),
                    "countdown_remaining_sec": int(self._countdown_sec),
                }
            cd_elapsed = elapsed - self._unlock_intro_sec
            if cd_elapsed < self._countdown_sec:
                rem = int(math.ceil(self._countdown_sec - cd_elapsed))
                return {
                    "phase": "COUNTDOWN",
                    "intro_remaining_ms": 0,
                    "countdown_remaining_sec": max(1, min(5, rem)),
                }
            return {"phase": "CLOSING", "intro_remaining_ms": 0, "countdown_remaining_sec": 0}

    def trigger_wait(self) -> None:
        with self._lock:
            if self._state != "UNLOCKED":
                self._state = "WAIT_PROXIMITY"
                self._write_rgb(1, 1, 0)  # Amber waiting for proximity/phone
                self._schedule_revert(2.5)

    def trigger_deny(self) -> None:
        with self._lock:
            if self._state != "UNLOCKED":
                self._state = "DENIED"
                self._unlock_started_mono = 0.0
                self._write_rgb(1, 0, 0)  # Red denied
                self._schedule_revert(2.8)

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
    """Evaluate face identity plus optional camera closeness and authorized phone BLE proximity."""
    face_dist = match.estimated_distance_m
    if not match.granted or match.user_id is None:
        detail = f"Face {face_dist:.2f}m" if face_dist is not None else ""
        return {
            "decision": "DENIED",
            "reason": "UNRECOGNIZED_FACE",
            "detail": detail,
            "ble_distance_m": None,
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
                "face_distance_m": face_dist,
            }

    ble_dist = None
    ble_method = None
    if settings.get("ble_required"):
        max_prox_m = float(settings.get("max_proximity_m", 1.5))
        ttl_sec = float(settings.get("proximity_ttl_sec", 6.0))
        verdict = proximity.check_user(
            match.user_id,
            max_distance_m=max_prox_m,
            ttl_sec=ttl_sec,
        )
        ble_dist = verdict.distance_m
        ble_method = verdict.auth_method
        if not verdict.in_range:
            if verdict.reason == "OUT_OF_RANGE" and ble_dist is not None:
                msg = f"Phone at {ble_dist:.2f}m (max {max_prox_m:.2f}m)"
            elif verdict.reason == "SIGNAL_EXPIRED":
                msg = "Phone BLE signal expired — tap broadcast again"
            else:
                msg = f"Waiting for {match.name}'s authorized phone within {max_prox_m:.2f}m"
            return {
                "decision": "WAIT_PROXIMITY",
                "reason": verdict.reason,
                "detail": msg,
                "ble_distance_m": ble_dist,
                "face_distance_m": face_dist,
            }

    parts = []
    if ble_dist is not None:
        parts.append(f"BLE {ble_dist:.2f}m ({ble_method})")
    if face_dist is not None:
        parts.append(f"Face {face_dist:.2f}m")
    return {
        "decision": "GRANTED",
        "reason": "OK",
        "detail": " | ".join(parts),
        "ble_distance_m": ble_dist,
        "face_distance_m": face_dist,
    }


def handle_access_wait(match: DetectionMatch, evaluation: dict) -> None:
    mpu_leds.trigger_wait()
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
            "face_distance_m": evaluation.get("face_distance_m"),
            "source": "usb_camera",
        },
    )


def _trigger_mcu_unlock(user_name: str, confidence: float) -> tuple[str | None, dict]:
    """Start welcome animation + 5s closing countdown synchronously on MCU and MPU LEDs."""
    intro_ms, total_ms = _estimate_unlock_timings(user_name)
    mpu_leds.trigger_unlock(total_ms, intro_ms=intro_ms)
    score_pct = int(round(max(0.0, min(1.0, float(confidence))) * 100))
    _safe_bridge_call("set_match_score", score_pct)
    res = _safe_bridge_call("unlock_door", user_name, total_ms)
    return res, mpu_leds.get_countdown_info()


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
    detail = evaluation.get("detail", "") if evaluation is not None else ""
    reason = evaluation.get("reason", "") if evaluation is not None else ""

    if granted:
        _, cd_info = _trigger_mcu_unlock(match.name, match.confidence)
        decision = "GRANTED"
    else:
        mpu_leds.trigger_deny()
        _safe_bridge_call("deny_access")
        cd_info = None
        decision = "DENIED"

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
            "face_distance_m": evaluation.get("face_distance_m") if evaluation else match.estimated_distance_m,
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
        "camera": cam_status,
        "settings": settings,
        "ble_proximity": proximity.get_status(
            ble_required=settings["ble_required"],
            max_distance_m=settings["max_proximity_m"],
            ttl_sec=settings["proximity_ttl_sec"],
        ),
    }


async def api_auth_login(request: Request):
    body = await request.json()
    pin = str(body.get("pin", "")).strip()
    if not db.verify_admin_pin(pin):
        raise HTTPException(status_code=401, detail="Invalid Admin PIN.")
    return {"token": _issue_admin_token(), "expires_in_sec": TOKEN_TTL_SEC}


async def api_auth_change_pin(request: Request):
    _require_admin(request)
    body = await request.json()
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
    body = await request.json()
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
    body = await request.json()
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
    body = await request.json()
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


async def api_personnel_page():
    page_path = APP_DIR / "assets" / "personnel.html"
    if not page_path.exists():
        raise HTTPException(status_code=404, detail="Personnel page not found.")
    return Response(
        content=page_path.read_text(encoding="utf-8"),
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def api_verify_image(request: Request):
    """Run live YuNet+SFace face verification (+ Phase 2 proximity/distance checks) on a frame."""
    body = await request.json()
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
    # Single-frame HTTP check resolves waiting states to DENIED with explicit reason
    if evaluation["decision"] in ("WAIT_PROXIMITY", "WAIT_DISTANCE"):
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
        "countdown": mpu_leds.get_countdown_info() if log_entry["decision"] == "GRANTED" else None,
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


async def api_logs(limit: int = 25):
    return {"logs": db.list_logs(limit=limit)}


async def api_update_settings(request: Request):
    _require_admin(request)
    body = await request.json()
    updated = db.update_settings(
        similarity_threshold=body.get("similarity_threshold"),
        unlock_duration_ms=body.get("unlock_duration_ms"),
        ble_required=body.get("ble_required"),
        ble_strict_dynamic=body.get("ble_strict_dynamic"),
        max_proximity_m=body.get("max_proximity_m"),
        proximity_ttl_sec=body.get("proximity_ttl_sec"),
        path_loss_n=body.get("path_loss_n"),
        face_distance_required=body.get("face_distance_required"),
        max_face_distance_m=body.get("max_face_distance_m"),
        camera_focal_px=body.get("camera_focal_px"),
    )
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
    return res


async def api_ble_sighting(request: Request):
    _require_ble_bridge(request)
    body = await request.json()
    return _handle_ble_sighting(body)


async def api_ble_heartbeat(request: Request):
    _require_ble_bridge(request)
    body = await request.json()
    adapter = str(body.get("adapter") or "hci0")
    proximity.record_scanner_heartbeat(adapter=adapter)
    return {"ok": True, "adapter": adapter}


async def api_ble_test_sighting(request: Request):
    _require_admin(request)
    body = await request.json()
    return _handle_ble_sighting(body)


async def api_phone_challenge(request: Request):
    """Issue a short-lived one-time BLE advertising nonce for an enrolled user's phone app."""
    body = await request.json()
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
        expected = hmac.new(
            bytes.fromhex(secret),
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
    expected = hmac.new(bytes.fromhex(secret), msg, hashlib.sha256).hexdigest()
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
        "proximity": prox,
        "door_countdown": mpu_leds.get_countdown_info(),
        "server_time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


async def api_user_pairing_qr(user_id: int, request: Request):
    """Generate a one-time onboarding pairing JSON + crisp ISO-18004 QR SVG for mobile app setup."""
    _require_admin(request)
    user = db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    override_url = str(request.query_params.get("base_url", "")).strip().rstrip("/")
    if override_url:
        base_url = override_url
    else:
        scheme = (request.headers.get("X-Forwarded-Proto") or request.url.scheme or "https").split(",")[0].strip()
        host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or request.url.netloc or "").split(",")[0].strip()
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
    body = await request.json()
    updated = db.update_user_ble(
        user_id=user_id,
        ble_mac=body.get("ble_mac"),
        clear_mac=bool(body.get("clear_mac", False)),
        tx_power_1m=body.get("tx_power_1m"),
        rotate_credentials=bool(body.get("rotate_credentials", False)),
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="User not found.")
    refresh_gallery()
    return {"user": updated}


async def api_start_ble_calibration(user_id: int, request: Request):
    _require_admin(request)
    body = await request.json() if await request.body() else {}
    duration_sec = float(body.get("duration_sec", 6.0))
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
        camera_worker.stop()


if __name__ == "__main__":
    main()
