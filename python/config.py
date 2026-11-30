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

CONSECUTIVE_MATCH_FRAMES = 3
UNLOCK_COOLDOWN_SEC = 6.0
DENY_LOG_COOLDOWN_SEC = 4.0
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_FPS = 15
RECOGNIZE_EVERY_N_FRAMES = 3
LIVE_DETECT_MAX_EDGE = 480
STREAM_JPEG_QUALITY = 60
STREAM_FRAME_INTERVAL_SEC = 0.08
MAX_UPLOAD_EDGE_PX = 1024
