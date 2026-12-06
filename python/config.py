"""Configuration constants for the Face Access Gate application."""

from pathlib import Path
import os

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
DB_PATH = DATA_DIR / "access_gate.db"
MODELS_DIR = APP_DIR / "models"

YUNET_MODEL_PATH = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_MODEL_PATH = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

DEFAULT_ADMIN_PIN = os.getenv("GATE_ADMIN_PIN", "1234")
DEFAULT_SIMILARITY_THRESHOLD = float(os.getenv("GATE_SIMILARITY_THRESHOLD", "0.38"))
DEFAULT_UNLOCK_DURATION_MS = int(os.getenv("GATE_UNLOCK_DURATION_MS", "5000"))

# Phase 2: BLE phone proximity & camera distance defaults
DEFAULT_BLE_REQUIRED = os.getenv("GATE_BLE_REQUIRED", "false").lower() == "true"
DEFAULT_BLE_STRICT_DYNAMIC = os.getenv("GATE_BLE_STRICT_DYNAMIC", "false").lower() == "true"
DEFAULT_MAX_PROXIMITY_M = float(os.getenv("GATE_MAX_PROXIMITY_M", "1.5"))
DEFAULT_PROXIMITY_TTL_SEC = float(os.getenv("GATE_PROXIMITY_TTL_SEC", "6.0"))
DEFAULT_PATH_LOSS_N = float(os.getenv("GATE_PATH_LOSS_N", "2.5"))
DEFAULT_TX_POWER_1M = float(os.getenv("GATE_TX_POWER_1M", "-59.0"))
DEFAULT_BLE_SERVICE_UUID = os.getenv(
    "GATE_BLE_SERVICE_UUID",
    "6e400001-b5a3-f393-e0a9-e50e24dcca9e",
).lower()
DEFAULT_FACE_DISTANCE_REQUIRED = os.getenv("GATE_FACE_DISTANCE_REQUIRED", "false").lower() == "true"
DEFAULT_MAX_FACE_DISTANCE_M = float(os.getenv("GATE_MAX_FACE_DISTANCE_M", "1.5"))
DEFAULT_CAMERA_FOCAL_PX = float(os.getenv("GATE_CAMERA_FOCAL_PX", "0.0"))

CONSECUTIVE_MATCH_FRAMES = 3
UNLOCK_COOLDOWN_SEC = 12.0
DENY_LOG_COOLDOWN_SEC = 4.0
PROXIMITY_WAIT_UI_COOLDOWN_SEC = 1.5
PROXIMITY_DENY_LOG_COOLDOWN_SEC = 6.0
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_FPS = 15
RECOGNIZE_EVERY_N_FRAMES = 3
LIVE_DETECT_MAX_EDGE = 480
STREAM_JPEG_QUALITY = 60
STREAM_FRAME_INTERVAL_SEC = 0.08
MAX_UPLOAD_EDGE_PX = 1024
