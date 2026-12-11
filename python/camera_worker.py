"""Background USB camera monitor for live UNO Q face recognition and door actuation."""

from __future__ import annotations

import os
import threading
import time
from typing import Callable

import cv2
import numpy as np

from config import (
    CAMERA_FPS,
    CAMERA_HEIGHT,
    CAMERA_WIDTH,
    CONSECUTIVE_MATCH_FRAMES,
    DENY_LOG_COOLDOWN_SEC,
    LIVE_DETECT_MAX_EDGE,
    PROXIMITY_DENY_LOG_COOLDOWN_SEC,
    PROXIMITY_WAIT_UI_COOLDOWN_SEC,
    RECOGNIZE_EVERY_N_FRAMES,
    STREAM_FRAME_INTERVAL_SEC,
    STREAM_JPEG_QUALITY,
    UNLOCK_COOLDOWN_SEC,
)
from db import GalleryEntry
from face_engine import DetectionMatch, FaceEngine


def discover_usb_camera_device() -> tuple[str, str] | None:
    """Return (resolved_dev_path, human_name) for the first attached USB V4L camera."""
    by_id_dir = "/dev/v4l/by-id"
    if not os.path.isdir(by_id_dir):
        return None

    try:
        entries = sorted(os.listdir(by_id_dir))
    except OSError:
        return None

    for entry in entries:
        link_path = os.path.join(by_id_dir, entry)
        if not os.path.islink(link_path):
            continue
        real_path = os.path.realpath(link_path)
        video_name = os.path.basename(real_path)
        if not video_name.startswith("video"):
            continue
        sysfs_name_path = f"/sys/class/video4linux/{video_name}/name"
        human_name = entry
        if os.path.exists(sysfs_name_path):
            try:
                with open(sysfs_name_path, "r", encoding="utf-8", errors="ignore") as f:
                    read_name = f.read().strip()
                    if read_name:
                        human_name = read_name
            except OSError:
                pass
        # Skip metadata-only V4L nodes (some UVC cameras expose two /dev/video* nodes)
        cap = cv2.VideoCapture(real_path, cv2.CAP_V4L2)
        opened = cap.isOpened()
        if opened:
            ret, _ = cap.read()
            cap.release()
            if ret:
                return real_path, human_name
        else:
            cap.release()
    return None


def _build_standby_frame(status_text: str) -> bytes:
    canvas = np.zeros((360, 640, 3), dtype=np.uint8)
    canvas[:, :] = (20, 24, 33)
    cv2.putText(
        canvas,
        "Arduino UNO Q - Face Access Gate",
        (65, 145),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.85,
        (230, 237, 243),
        2,
    )
    cv2.putText(
        canvas,
        status_text,
        (75, 195),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (139, 148, 158),
        1,
    )
    cv2.putText(
        canvas,
        "Plug a USB webcam into the UNO Q hub or use Browser Camera below",
        (45, 235),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        (95, 165, 250),
        1,
    )
    return FaceEngine.encode_jpeg(canvas, quality=75)


class CameraWorker:
    """Polls USB cameras, runs face recognition, and triggers access callbacks."""

    def __init__(
        self,
        engine: FaceEngine,
        get_gallery_fn: Callable[[], list[GalleryEntry]],
        get_settings_fn: Callable[[], dict],
        on_access_decision_fn: Callable[[DetectionMatch, str, dict | None], None],
        evaluate_access_fn: Callable[[DetectionMatch, dict], dict] | None = None,
        on_access_wait_fn: Callable[[DetectionMatch, dict], None] | None = None,
        get_gate_state_fn: Callable[[], str] | None = None,
    ):
        self._engine = engine
        self._get_gallery = get_gallery_fn
        self._get_settings = get_settings_fn
        self._on_decision = on_access_decision_fn
        self._evaluate_access = evaluate_access_fn
        self._on_wait = on_access_wait_fn
        self._get_gate_state = get_gate_state_fn

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._state_cond = threading.Condition()
        self._enabled = True
        self._thread: threading.Thread | None = None
        self._frame_lock = threading.Lock()
        self._frame_cond = threading.Condition(self._frame_lock)
        self._frame_seq = 0
        self._latest_jpeg: bytes = _build_standby_frame("Waiting for USB Webcam...")
        self._raw_frame_lock = threading.Lock()
        self._latest_raw_frame: np.ndarray | None = None
        self._latest_raw_ts = 0.0

        self._camera_connected = False
        self._camera_name = "None"
        self._camera_path = ""
        self._last_detection: dict | None = None

        self._streak_user_id: int | None = None
        self._streak_count = 0
        self._wait_user_id: int | None = None
        self._wait_started_ts = 0.0
        self._last_wait_ui_ts = 0.0
        self._last_unlock_ts = 0.0
        self._last_deny_ts = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="usb-cam-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._frame_cond:
            self._frame_cond.notify_all()
        if self._thread:
            self._thread.join(timeout=3.0)

    def _wait_or_wake(self, timeout: float) -> bool:
        self._wake_event.wait(timeout=timeout)
        self._wake_event.clear()
        return self._stop_event.is_set()

    def _is_enabled(self) -> bool:
        with self._state_cond:
            return self._enabled

    def _clear_raw_frame(self) -> None:
        with self._raw_frame_lock:
            self._latest_raw_frame = None
            self._latest_raw_ts = 0.0

    def _apply_disconnected_locked(self, name: str) -> None:
        self._clear_raw_frame()
        self._camera_connected = False
        self._camera_name = name if self._enabled else "Paused"
        self._camera_path = ""
        self._streak_user_id = None
        self._streak_count = 0

    def set_enabled(self, enabled: bool) -> dict:
        """Enable or pause USB camera capture from the dashboard."""
        want = bool(enabled)
        with self._state_cond:
            self._enabled = want
            self._wake_event.set()
            if not want:
                self._apply_disconnected_locked("Paused")
                self._set_latest_jpeg(
                    _build_standby_frame("USB Camera Paused (Stopped from Dashboard)")
                )
            else:
                if not self._camera_connected:
                    self._camera_name = "Starting..."
                    self._set_latest_jpeg(_build_standby_frame("Starting USB Webcam..."))
            self._state_cond.notify_all()
        return self.get_status()

    def get_latest_raw_frame(self, max_age_sec: float = 3.0) -> np.ndarray | None:
        """Return a copy of the latest un-annotated BGR frame if USB camera is active."""
        with self._state_cond:
            if not self._enabled or not self._camera_connected:
                return None
            with self._raw_frame_lock:
                if self._latest_raw_frame is None:
                    return None
                if (time.monotonic() - self._latest_raw_ts) > max_age_sec:
                    return None
                return self._latest_raw_frame.copy()

    def get_latest_jpeg(self) -> bytes:
        with self._frame_lock:
            return self._latest_jpeg

    def get_latest_frame(self, last_seq: int = -1, timeout: float = 1.0) -> tuple[bytes, int]:
        """Wait for a new JPEG frame when last_seq is provided, or return immediately on timeout."""
        with self._frame_cond:
            if last_seq >= 0 and self._frame_seq == last_seq and not self._stop_event.is_set():
                self._frame_cond.wait(timeout=timeout)
            return self._latest_jpeg, self._frame_seq

    def get_status(self) -> dict:
        with self._state_cond:
            return {
                "camera_enabled": self._enabled,
                "camera_connected": self._camera_connected,
                "camera_name": self._camera_name,
                "camera_path": self._camera_path,
                "last_detection": dict(self._last_detection) if self._last_detection is not None else None,
            }

    def _set_latest_jpeg(self, jpeg_bytes: bytes) -> None:
        with self._frame_cond:
            self._latest_jpeg = jpeg_bytes
            self._frame_seq += 1
            self._frame_cond.notify_all()

    @staticmethod
    def _open_camera(dev_path: str) -> cv2.VideoCapture | None:
        cap = cv2.VideoCapture(dev_path, cv2.CAP_V4L2)
        if not cap.isOpened():
            cap.release()
            return None
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, CAMERA_FPS)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run_loop(self) -> None:
        cap: cv2.VideoCapture | None = None
        frame_idx = 0
        cached_matches: list[DetectionMatch] = []
        last_infer_ts = 0.0
        paused_frame_sent = False
        try:
            while not self._stop_event.is_set():
                if not self._is_enabled():
                    if cap is not None:
                        cap.release()
                        cap = None
                    with self._state_cond:
                        self._apply_disconnected_locked("Paused")
                        if not self._enabled and not paused_frame_sent:
                            self._set_latest_jpeg(
                                _build_standby_frame("USB Camera Paused (Stopped from Dashboard)")
                            )
                            paused_frame_sent = True
                    cached_matches = []
                    self._wait_or_wake(1.0)
                    continue

                paused_frame_sent = False
                if cap is None or not cap.isOpened():
                    found = discover_usb_camera_device()
                    if found is None:
                        with self._state_cond:
                            self._apply_disconnected_locked("None")
                            if self._enabled:
                                self._set_latest_jpeg(_build_standby_frame("No USB Webcam detected on UNO Q"))
                        cached_matches = []
                        self._wait_or_wake(2.5)
                        continue

                    dev_path, dev_name = found
                    cap = self._open_camera(dev_path)
                    if cap is None:
                        self._wait_or_wake(2.0)
                        continue
                    with self._state_cond:
                        if not self._enabled:
                            cap.release()
                            cap = None
                            self._apply_disconnected_locked("Paused")
                            continue
                        self._camera_connected = True
                        self._camera_name = dev_name
                        self._camera_path = dev_path
                    frame_idx = 0
                    cached_matches = []

                ok, frame = cap.read()
                if not ok or frame is None:
                    cap.release()
                    cap = None
                    with self._state_cond:
                        self._apply_disconnected_locked("None")
                    cached_matches = []
                    self._wait_or_wake(1.0)
                    continue

                if not self._is_enabled():
                    continue

                now = time.monotonic()
                with self._raw_frame_lock:
                    self._latest_raw_frame = frame.copy()
                    self._latest_raw_ts = now

                if frame_idx % RECOGNIZE_EVERY_N_FRAMES == 0:
                    settings = self._get_settings()
                    gallery = self._get_gallery()
                    matches, annotated = self._engine.recognize_frame(
                        frame,
                        gallery=gallery,
                        similarity_threshold=settings["similarity_threshold"],
                        annotate=True,
                        max_edge=LIVE_DETECT_MAX_EDGE,
                        focal_px=settings.get("camera_focal_px", 0.0),
                    )
                    cached_matches = matches
                    last_infer_ts = now
                    if not self._is_enabled():
                        continue
                    self._process_matches(matches, settings=settings)
                else:
                    if now - last_infer_ts > 0.8:
                        cached_matches = []
                    annotated = (
                        self._engine.draw_matches(frame, cached_matches)
                        if cached_matches
                        else frame
                    )

                frame_idx += 1
                if self._is_enabled():
                    self._set_latest_jpeg(
                        self._engine.encode_jpeg(annotated, quality=STREAM_JPEG_QUALITY)
                    )
                self._wait_or_wake(STREAM_FRAME_INTERVAL_SEC)
        finally:
            if cap is not None:
                cap.release()

    def reset_cycle(self) -> None:
        """Reset face-match streak and wait timers after unlock/deny/lock transitions."""
        self._reset_streak_and_wait()

    def record_detection(
        self,
        *,
        name: str,
        confidence: float,
        decision: str,
        reason: str = "",
        detail: str = "",
        face_distance_m: float | None = None,
        ble_distance_m: float | None = None,
    ) -> None:
        """Sync last_detection snapshot after external BLE/tap or timeout state transitions."""
        with self._state_cond:
            self._last_detection = {
                "name": name,
                "confidence": round(float(confidence), 3),
                "granted": decision == "GRANTED",
                "decision": decision,
                "reason": reason,
                "detail": detail,
                "face_distance_m": face_distance_m,
                "ble_distance_m": ble_distance_m,
                "timestamp": time.time(),
            }

    def _reset_streak_and_wait(self) -> None:
        self._streak_user_id = None
        self._streak_count = 0
        self._wait_user_id = None
        self._wait_started_ts = 0.0
        self._last_wait_ui_ts = 0.0

    def _evaluate_match(self, top_match: DetectionMatch, settings: dict) -> dict:
        if self._evaluate_access is not None:
            return self._evaluate_access(top_match, settings)
        granted = bool(top_match.granted and top_match.user_id is not None)
        return {
            "decision": "GRANTED" if granted else "DENIED",
            "reason": "OK" if granted else "UNRECOGNIZED_FACE",
            "detail": "",
            "ble_distance_m": None,
            "face_distance_m": top_match.estimated_distance_m,
        }

    def _process_matches(self, matches: list[DetectionMatch], settings: dict | None = None) -> None:
        now = time.monotonic()
        gate_state = self._get_gate_state() if self._get_gate_state is not None else "LOCKED"
        if gate_state in ("UNLOCKED", "DENIED"):
            self._reset_streak_and_wait()
            return

        if not matches:
            if gate_state != "WAIT_PROXIMITY":
                self._reset_streak_and_wait()
            return

        active_settings = settings if settings is not None else self._get_settings()

        # Prioritize highest-confidence granted face, otherwise highest-confidence face
        granted_faces = [m for m in matches if m.granted]
        top_match = (
            max(granted_faces, key=lambda m: m.confidence)
            if granted_faces
            else max(matches, key=lambda m: m.confidence)
        )
        evaluation = self._evaluate_match(top_match, active_settings)
        decision = evaluation["decision"]

        with self._state_cond:
            self._last_detection = {
                "name": top_match.name,
                "confidence": round(top_match.confidence, 3),
                "granted": decision == "GRANTED",
                "decision": decision,
                "reason": evaluation.get("reason", ""),
                "detail": evaluation.get("detail", ""),
                "face_distance_m": top_match.estimated_distance_m,
                "ble_distance_m": evaluation.get("ble_distance_m"),
                "timestamp": time.time(),
            }

        if top_match.granted and top_match.user_id is not None:
            if self._streak_user_id == top_match.user_id:
                self._streak_count += 1
            else:
                self._streak_user_id = top_match.user_id
                self._streak_count = 1

            if decision == "GRANTED":
                self._wait_user_id = None
                self._wait_started_ts = 0.0
                self._last_wait_ui_ts = 0.0
                if (
                    self._streak_count >= CONSECUTIVE_MATCH_FRAMES
                    and (now - self._last_unlock_ts) >= UNLOCK_COOLDOWN_SEC
                ):
                    self._last_unlock_ts = now
                    self._streak_count = 0
                    self._on_decision(top_match, "usb_camera", evaluation)
                return

            # Face matched an active user; wait for 30s phone + BLE RSSI verification (or camera closeness)
            if self._wait_user_id != top_match.user_id:
                self._wait_user_id = top_match.user_id
                self._wait_started_ts = now
                self._last_wait_ui_ts = 0.0

            if self._streak_count >= CONSECUTIVE_MATCH_FRAMES:
                if self._on_wait is not None and (now - self._last_wait_ui_ts) >= PROXIMITY_WAIT_UI_COOLDOWN_SEC:
                    self._last_wait_ui_ts = now
                    self._on_wait(top_match, evaluation)
            return

        if gate_state == "WAIT_PROXIMITY":
            # Hold active 30s proximity verification window even if user looks down at phone
            return

        self._reset_streak_and_wait()
        if (now - self._last_deny_ts) >= DENY_LOG_COOLDOWN_SEC:
            self._last_deny_ts = now
            self._on_decision(top_match, "usb_camera", evaluation)
