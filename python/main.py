"""Main application entrypoint for Arduino UNO Q Face Access Gate."""

from __future__ import annotations

import hashlib
import hmac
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
from config import APP_DIR, DATA_DIR, DB_PATH, SFACE_MODEL_PATH, YUNET_MODEL_PATH
from db import GateDB, GalleryEntry
from face_engine import DetectionMatch, FaceEngine

logger = Logger("FaceAccessGate")

TOKEN_TTL_SEC = 8 * 3600
_SECRET_PATH = DATA_DIR / ".session_secret"


def _load_or_create_secret() -> bytes:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if _SECRET_PATH.exists():
        raw = _SECRET_PATH.read_bytes()
        if len(raw) >= 32:
            return raw
    secret = secrets.token_bytes(32)
    _SECRET_PATH.write_bytes(secret)
    try:
        os.chmod(_SECRET_PATH, 0o600)
    except OSError:
        pass
    return secret


SESSION_SECRET = _load_or_create_secret()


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


def _safe_bridge_call(method: str, *args) -> str | None:
    try:
        return Bridge.call(method, *args)
    except Exception as exc:
        logger.debug(f"Bridge.call({method}) unavailable: {exc}")
        return None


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
            self._write_rgb(0, 0, 1)  # Blue standby

    def trigger_unlock(self, duration_ms: int) -> None:
        with self._lock:
            self._state = "UNLOCKED"
            self._write_rgb(0, 1, 0)  # Green granted
            self._schedule_revert(max(1.0, duration_ms / 1000.0))

    def trigger_deny(self) -> None:
        with self._lock:
            if self._state != "UNLOCKED":
                self._state = "DENIED"
                self._write_rgb(1, 0, 0)  # Red denied
                self._schedule_revert(2.0)

    def get_state(self) -> str:
        with self._lock:
            return self._state


db = GateDB(DB_PATH)
engine = FaceEngine(YUNET_MODEL_PATH, SFACE_MODEL_PATH)
ui = WebUI(port=7000)
mpu_leds = MpuLedController()

_gallery_lock = threading.RLock()
_gallery_cache: list[GalleryEntry] = db.load_active_gallery()


def get_gallery() -> list[GalleryEntry]:
    with _gallery_lock:
        return list(_gallery_cache)


def refresh_gallery() -> list[GalleryEntry]:
    global _gallery_cache
    loaded = db.load_active_gallery()
    with _gallery_lock:
        _gallery_cache = loaded
        return list(_gallery_cache)


def handle_access_decision(match: DetectionMatch, source: str) -> dict:
    settings = db.get_settings()
    if match.granted:
        mpu_leds.trigger_unlock(settings["unlock_duration_ms"])
        _safe_bridge_call("unlock_door", match.name, settings["unlock_duration_ms"])
        decision = "GRANTED"
    else:
        mpu_leds.trigger_deny()
        _safe_bridge_call("deny_access")
        decision = "DENIED"

    log_entry = db.log_access(
        user_id=match.user_id,
        detected_name=match.name,
        confidence=match.confidence,
        source=source,
        decision=decision,
    )
    ui.send_message(
        "gate_event",
        {
            "decision": decision,
            "name": match.name,
            "role": match.role,
            "confidence": round(match.confidence, 3),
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
)


# --- API Endpoints ---

async def api_health():
    settings = db.get_settings()
    cam_status = camera_worker.get_status()
    gallery = get_gallery()
    users = db.list_users()
    mcu_status = _safe_bridge_call("get_lock_status")
    return {
        "status": "ok",
        "models_loaded": True,
        "enrolled_users": len(users),
        "active_embeddings": len(gallery),
        "mcu_bridge_connected": mcu_status is not None,
        "mcu_lock_status": mcu_status or mpu_leds.get_state(),
        "camera": cam_status,
        "settings": settings,
        "ble_proximity": {"phase": 1, "enabled": False, "note": "BLE proximity planned for Phase 2"},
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
    """Run live YuNet+SFace face verification on an uploaded/webcam frame."""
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
    log_entry = handle_access_decision(best, source="web_camera")
    return {
        "faces_detected": len(matches),
        "decision": log_entry["decision"],
        "name": best.name,
        "role": best.role,
        "confidence": round(best.confidence, 4),
        "threshold": settings["similarity_threshold"],
        "matches": [
            {
                "name": m.name,
                "confidence": round(m.confidence, 4),
                "granted": m.granted,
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
    )
    return {"settings": updated}


async def api_door_unlock(request: Request):
    _require_admin(request)
    settings = db.get_settings()
    mpu_leds.trigger_unlock(settings["unlock_duration_ms"])
    res = _safe_bridge_call("unlock_door", "Admin", settings["unlock_duration_ms"])
    db.log_access(None, "Admin Manual Unlock", 1.0, "admin_override", "GRANTED")
    ui.send_message(
        "gate_event",
        {
            "decision": "GRANTED",
            "name": "Admin Manual Unlock",
            "role": "Admin",
            "confidence": 1.0,
            "source": "admin_override",
        },
    )
    return {"ok": True, "mcu_response": res, "gate_status": mpu_leds.get_state()}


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
    logger.info("USB camera capture started from dashboard.")
    return {"ok": True, "camera": status}


async def api_camera_stop(request: Request):
    _require_admin(request)
    status = camera_worker.set_enabled(False)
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
ui.expose_api("DELETE", "/api/users/{user_id}", api_delete_user)
ui.expose_api("POST", "/api/verify-image", api_verify_image)
ui.expose_api("GET", "/api/logs", api_logs)
ui.expose_api("POST", "/api/settings", api_update_settings)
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
