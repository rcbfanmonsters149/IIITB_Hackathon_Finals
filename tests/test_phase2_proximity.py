"""Unit and integration tests for Phase 2 proximity detection and access fusion."""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import math
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest
from starlette.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
PYTHON_DIR = REPO_ROOT / "python"
HOST_DIR = REPO_ROOT / "host"

for p in (str(PYTHON_DIR), str(HOST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from db import GateDB
from face_engine import DetectionMatch, FaceEngine
from camera_worker import CameraWorker
from proximity import (
    ProximityManager,
    calculate_ble_distance_m,
    compute_rotating_ble_token,
)
from qr_util import encode_qr_matrix, render_qr_svg
import host_ble_scanner


def _dummy_embedding(seed: float = 0.25) -> np.ndarray:
    vec = np.full((1, 128), seed, dtype=np.float32)
    vec /= np.linalg.norm(vec)
    return vec


def test_db_migration_and_phase2_settings(tmp_path: Path):
    db_file = tmp_path / "gate.db"
    # Simulate an older Phase 1 database without ble_token, ble_secret, tx_power_1m, or log detail
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            role TEXT NOT NULL DEFAULT 'Resident',
            ble_mac TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE TABLE face_embeddings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            embedding BLOB NOT NULL,
            sample_label TEXT NOT NULL DEFAULT 'default',
            created_at TEXT NOT NULL
        );
        CREATE TABLE access_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            detected_name TEXT NOT NULL,
            confidence REAL NOT NULL,
            source TEXT NOT NULL,
            decision TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO users (name, role, ble_mac, is_active, created_at)
        VALUES ('Legacy User', 'Resident', 'AA:BB:CC:DD:EE:01', 1, '2026-01-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    db = GateDB(db_file)
    users = db.list_users()
    assert len(users) == 1
    assert users[0]["ble_token"]
    assert len(users[0]["ble_secret"]) == 32
    assert users[0]["tx_power_1m"] == pytest.approx(-59.0)

    updated_settings = db.update_settings(
        ble_required=True,
        max_proximity_m=1.25,
        proximity_ttl_sec=8.0,
        path_loss_n=2.8,
        face_distance_required=True,
        max_face_distance_m=1.1,
    )
    assert updated_settings["ble_required"] is True
    assert updated_settings["max_proximity_m"] == pytest.approx(1.25)
    assert updated_settings["proximity_ttl_sec"] == pytest.approx(8.0)
    assert updated_settings["path_loss_n"] == pytest.approx(2.8)
    assert updated_settings["face_distance_required"] is True
    assert updated_settings["max_face_distance_m"] == pytest.approx(1.1)

    log_row = db.log_access(1, "Legacy User", 0.71, "usb_camera", "GRANTED", detail="BLE 0.85m")
    assert log_row["detail"] == "BLE 0.85m"
    assert db.list_logs(1)[0]["detail"] == "BLE 0.85m"


def test_proximity_authorizes_first_and_computes_distance(tmp_path: Path):
    db = GateDB(tmp_path / "prox.db")
    alice = db.enroll_user_sample("Alice", _dummy_embedding(0.2), ble_mac="11:22:33:44:55:66")
    bob = db.enroll_user_sample("Bob", _dummy_embedding(0.4))
    db.set_user_active(bob["id"], False)

    pm = ProximityManager(credentials=db.load_ble_credentials())

    # Unknown device must be rejected immediately without tracking or distance calculation
    unauth = pm.process_sighting(rssi=-50, address="99:88:77:66:55:44", local_name="StrangerPhone")
    assert unauth["authorized"] is False
    assert unauth["accepted"] is False
    assert "distance_m" not in unauth

    # Disabled user's token must also be rejected
    disabled_res = pm.process_sighting(
        rssi=-55,
        service_data_hex={"6e400001-b5a3-f393-e0a9-e50e24dcca9e": bob["ble_token"]},
    )
    assert disabled_res["authorized"] is False

    # 1) Static MAC auth at exactly calibrated tx_power_1m (-59 dBm) -> 1.0 m
    mac_res = pm.process_sighting(rssi=-59, address="11:22:33:44:55:66", path_loss_n=2.5)
    assert mac_res["authorized"] is True
    assert mac_res["auth_method"] == "ble_mac"
    assert mac_res["distance_m"] == pytest.approx(1.0)

    # 2) Static token auth via nRF Connect style local name "AG:<TOKEN>"
    tok_res = pm.process_sighting(rssi=-59, address="AA:00:00:00:00:01", local_name=f"AG:{alice['ble_token']}")
    assert tok_res["authorized"] is True
    assert tok_res["auth_method"] == "static_token"

    # 3) Rotating offline HMAC token auth (14-byte payload)
    step = int(time.time() // 30)
    rotating_payload = compute_rotating_ble_token(alice["id"], alice["ble_secret"], step)
    rot_res = pm.process_sighting(
        rssi=-59,
        address="AA:00:00:00:00:02",
        manufacturer_data_hex={"65535": rotating_payload.hex()},
    )
    assert rot_res["authorized"] is True
    assert rot_res["auth_method"] == "signed_token"

    # 4) One-time Wi-Fi challenge nonce auth
    ch = pm.issue_challenge(alice["id"])
    ch_res = pm.process_sighting(
        rssi=-59,
        address="AA:00:00:00:00:03",
        service_data_hex={"6e400001-b5a3-f393-e0a9-e50e24dcca9e": ch["nonce_hex"]},
    )
    assert ch_res["authorized"] is True
    assert ch_res["auth_method"] == "challenge"

    verdict = pm.check_user(alice["id"], max_distance_m=1.5, ttl_sec=5.0)
    assert verdict.in_range is True
    assert verdict.distance_m == pytest.approx(1.0)


def test_ble_distance_math_and_calibration(tmp_path: Path):
    assert calculate_ble_distance_m(-59.0, tx_power_1m=-59.0, path_loss_n=2.5) == pytest.approx(1.0)
    # 25 dB drop at n=2.5 -> 10^(25 / 25) = 10.0 m
    assert calculate_ble_distance_m(-84.0, tx_power_1m=-59.0, path_loss_n=2.5) == pytest.approx(10.0)

    db = GateDB(tmp_path / "cal.db")
    user = db.enroll_user_sample("CalUser", _dummy_embedding(0.3))
    calibrated = {}

    def on_cal(uid: int, med: float) -> None:
        calibrated[uid] = med
        db.update_user_ble(uid, tx_power_1m=med)
        pm.refresh_credentials(db.load_ble_credentials())

    pm = ProximityManager(credentials=db.load_ble_credentials(), on_calibrated_fn=on_cal)
    pm.start_calibration(user["id"], duration_sec=2.0)

    for sample_rssi in (-64.0, -61.0, -62.0, -70.0, -62.0):
        pm.process_sighting(rssi=sample_rssi, token_hint=user["ble_token"])

    # Force session window elapsed by pushing started_mono back safely for deterministic test
    pm._calibrations[user["id"]].started_mono -= 5.0
    status = pm.get_calibration_status(user["id"])
    assert status["status"] == "completed"
    assert status["tx_power_1m"] == pytest.approx(-62.0)
    assert calibrated[user["id"]] == pytest.approx(-62.0)


def test_face_engine_eye_distance_geometry():
    # Eye spacing 55.4 px on 640px frame (effective focal = 640 * 0.866 = 554.24 px) -> ~0.63 m
    fake_face = np.zeros(15, dtype=np.float32)
    fake_face[4], fake_face[5] = 100.0, 120.0
    fake_face[6], fake_face[7] = 155.4, 120.0
    dist = FaceEngine.estimate_face_distance_m(fake_face, 1.0, 1.0, orig_width=640, focal_px=0.0)
    assert dist == pytest.approx(0.63, abs=0.02)


def test_camera_worker_waits_for_proximity_then_unlocks():
    decisions: list[tuple[str, dict | None]] = []
    waits: list[dict] = []
    settings = {
        "similarity_threshold": 0.38,
        "ble_required": True,
        "max_proximity_m": 1.5,
        "proximity_ttl_sec": 6.0,
        "face_distance_required": False,
        "max_face_distance_m": 1.5,
    }
    phone_in_range = {"ok": False}

    def eval_fn(match: DetectionMatch, _s: dict) -> dict:
        if phone_in_range["ok"]:
            return {"decision": "GRANTED", "reason": "OK", "detail": "BLE 0.90m", "ble_distance_m": 0.9}
        return {
            "decision": "WAIT_PROXIMITY",
            "reason": "PHONE_NOT_DETECTED",
            "detail": "Waiting for authorized phone",
            "ble_distance_m": None,
        }

    worker = CameraWorker(
        engine=None,  # type: ignore[arg-type]
        get_gallery_fn=lambda: [],
        get_settings_fn=lambda: settings,
        on_access_decision_fn=lambda _m, src, ev: decisions.append((src, ev)),
        evaluate_access_fn=eval_fn,
        on_access_wait_fn=lambda _m, ev: waits.append(ev),
    )

    match = DetectionMatch(
        name="Rahul",
        user_id=1,
        role="Resident",
        ble_mac=None,
        confidence=0.72,
        det_score=0.95,
        box=(10, 10, 100, 100),
        granted=True,
        estimated_distance_m=0.8,
    )

    # 3 consecutive frames without phone -> enters WAIT_PROXIMITY, never unlocks
    for _ in range(3):
        worker._process_matches([match], settings=settings)
    assert len(decisions) == 0
    assert len(waits) == 1
    assert worker.get_status()["last_detection"]["decision"] == "WAIT_PROXIMITY"

    # Phone enters range -> unlocks cleanly
    phone_in_range["ok"] = True
    worker._process_matches([match], settings=settings)
    assert len(decisions) == 1
    assert decisions[0][1]["decision"] == "GRANTED"


def _setup_mocked_main(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GATE_ADMIN_PIN", "4321")
    monkeypatch.setenv("GATE_BLE_BRIDGE_SECRET", "test-bridge-secret-123456")

    # Stub Arduino App Lab modules that only exist inside UNO Q container
    app_bricks_mod = types.ModuleType("arduino.app_bricks")
    web_ui_mod = types.ModuleType("arduino.app_bricks.web_ui")
    app_utils_mod = types.ModuleType("arduino.app_utils")
    arduino_mod = types.ModuleType("arduino")

    from fastapi import FastAPI

    class DummyWebUI:
        def __init__(self, port: int = 7000):
            self.port = port
            self.app = FastAPI()
            self.messages: list[tuple[str, dict]] = []

        def expose_api(self, method: str, path: str, fn):
            self.app.add_api_route(path, fn, methods=[method])

        def send_message(self, event: str, payload: dict):
            self.messages.append((event, payload))

    class DummyBridge:
        @staticmethod
        def call(_method: str, *_args):
            return "LOCKED"

    class DummyLogger:
        def __init__(self, _name: str):
            pass

        def info(self, *_args):
            pass

        def warning(self, *_args):
            pass

        def error(self, *_args):
            pass

        def debug(self, *_args):
            pass

    class DummyApp:
        @staticmethod
        def run():
            pass

    web_ui_mod.WebUI = DummyWebUI  # type: ignore[attr-defined]
    app_utils_mod.App = DummyApp  # type: ignore[attr-defined]
    app_utils_mod.Bridge = DummyBridge  # type: ignore[attr-defined]
    app_utils_mod.Logger = DummyLogger  # type: ignore[attr-defined]
    arduino_mod.app_bricks = app_bricks_mod  # type: ignore[attr-defined]
    arduino_mod.app_utils = app_utils_mod  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "arduino", arduino_mod)
    monkeypatch.setitem(sys.modules, "arduino.app_bricks", app_bricks_mod)
    monkeypatch.setitem(sys.modules, "arduino.app_bricks.web_ui", web_ui_mod)
    monkeypatch.setitem(sys.modules, "arduino.app_utils", app_utils_mod)

    import config as cfg
    import db as db_mod

    monkeypatch.setattr(cfg, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "data" / "access_gate.db")
    monkeypatch.setattr(db_mod, "DEFAULT_ADMIN_PIN", "4321")

    if "main" in sys.modules:
        del sys.modules["main"]
    return importlib.import_module("main")


def test_fastapi_phase2_endpoints_with_mocked_arduino_bridge(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)

    # Enroll one user directly in DB and refresh gallery/BLE cache
    user = main_mod.db.enroll_user_sample("Ananya", _dummy_embedding(0.35), role="Resident")
    main_mod.refresh_gallery()

    client = TestClient(main_mod.ui.app)

    # Admin login
    login = client.post("/api/auth/login", json={"pin": "4321"})
    assert login.status_code == 200
    admin_headers = {"X-Admin-Token": login.json()["token"]}

    # Enable BLE 2FA via /api/settings
    s_res = client.post(
        "/api/settings",
        headers=admin_headers,
        json={"ble_required": True, "max_proximity_m": 1.5},
    )
    assert s_res.status_code == 200
    assert s_res.json()["settings"]["ble_required"] is True

    # Unauthorized bridge header rejected
    bad_bridge = client.post("/api/ble/sighting", json={"rssi": -55})
    assert bad_bridge.status_code == 401

    # Mock FaceEngine frame decoding + recognition to return Ananya at 0.8m
    monkeypatch.setattr(main_mod.engine, "decode_base64_image", lambda _b64: np.zeros((480, 640, 3), dtype=np.uint8))
    monkeypatch.setattr(
        main_mod.engine,
        "recognize_frame",
        lambda *_args, **_kwargs: (
            [
                DetectionMatch(
                    name="Ananya",
                    user_id=user["id"],
                    role="Resident",
                    ble_mac=None,
                    confidence=0.69,
                    det_score=0.96,
                    box=(100, 100, 120, 140),
                    granted=True,
                    estimated_distance_m=0.8,
                )
            ],
            np.zeros((480, 640, 3), dtype=np.uint8),
        ),
    )

    # Step 1 face match starts 30s WAIT_PROXIMITY window (never unlocks on face alone)
    v1 = client.post("/api/verify-image", json={"image_base64": "ZmFrZQ=="})
    assert v1.status_code == 200
    assert v1.json()["decision"] == "WAIT_PROXIMITY"
    assert v1.json()["pending_verification"]["active"] is True

    # Phone requests challenge using HMAC(ble_secret, f"challenge:{uid}:{ts}")
    ts = int(time.time())
    sig = hmac.new(
        bytes.fromhex(user["ble_secret"]),
        f"challenge:{user['id']}:{ts}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    ch = client.post("/api/phone/challenge", json={"user_id": user["id"], "timestamp": ts, "signature": sig})
    assert ch.status_code == 200
    nonce_hex = ch.json()["nonce_hex"]

    # Host BLE scanner posts stranger -> rejected, then posts Ananya's challenge -> authorized at 1.0m & unlocks!
    stranger = client.post(
        "/api/ble/sighting",
        headers={"X-BLE-Bridge-Secret": "test-bridge-secret-123456"},
        json={"rssi": -45, "address": "DE:AD:BE:EF:00:01"},
    )
    assert stranger.status_code == 200
    assert stranger.json()["authorized"] is False

    valid_ble = client.post(
        "/api/ble/sighting",
        headers={"X-BLE-Bridge-Secret": "test-bridge-secret-123456"},
        json={
            "rssi": -59,
            "address": "DE:AD:BE:EF:00:02",
            "service_data_hex": {"6e400001-b5a3-f393-e0a9-e50e24dcca9e": nonce_hex},
        },
    )
    assert valid_ble.status_code == 200
    assert valid_ble.json()["authorized"] is True
    assert valid_ble.json()["distance_m"] == pytest.approx(1.0)
    assert valid_ble.json()["pending_outcome"]["unlocked"] is True
    assert valid_ble.json()["pending_outcome"]["log"]["decision"] == "GRANTED"

    # Health shows online scanner + authorized device
    health = client.get("/api/health").json()
    assert health["ble_proximity"]["scanner_online"] is True
    assert health["ble_proximity"]["authorized_devices"][0]["name"] == "Ananya"

    # Update BLE MAC + test admin calibration endpoint + test-sighting simulator
    upd = client.post(
        f"/api/users/{user['id']}/ble",
        headers=admin_headers,
        json={"ble_mac": "aa:bb:cc:dd:ee:99", "tx_power_1m": -61.0},
    )
    assert upd.status_code == 200
    assert upd.json()["user"]["ble_mac"] == "AA:BB:CC:DD:EE:99"
    assert upd.json()["user"]["tx_power_1m"] == pytest.approx(-61.0)

    cal_start = client.post(
        f"/api/users/{user['id']}/ble/calibrate",
        headers=admin_headers,
        json={"duration_sec": 3.0},
    )
    assert cal_start.status_code == 200
    for r in (-60, -61, -60):
        sim = client.post(
            "/api/ble/test-sighting",
            headers=admin_headers,
            json={"rssi": r, "address": "AA:BB:CC:DD:EE:99"},
        )
        assert sim.status_code == 200
        assert sim.json()["authorized"] is True

    cal_status = client.get(f"/api/users/{user['id']}/ble/calibrate", headers=admin_headers)
    assert cal_status.status_code == 200
    assert cal_status.json()["sample_count"] == 3

    # Camera face-closeness check blocks distant face even when phone is close
    s_face = client.post(
        "/api/settings",
        headers=admin_headers,
        json={"face_distance_required": True, "max_face_distance_m": 0.6},
    )
    assert s_face.status_code == 200
    v3 = client.post("/api/verify-image", json={"image_base64": "ZmFrZQ=="})
    assert v3.status_code == 200
    assert v3.json()["decision"] == "DENIED"
    assert v3.json()["reason"] == "STEP_CLOSER"


def test_host_scanner_secret_loader(tmp_path: Path, monkeypatch):
    sec_file = tmp_path / ".ble_bridge_secret"
    sec_file.write_text("abc123secret\n", encoding="utf-8")
    monkeypatch.delenv("GATE_BLE_BRIDGE_SECRET", raising=False)
    assert host_ble_scanner.load_bridge_secret(None, sec_file) == "abc123secret"


def test_ble_strict_dynamic_mode_and_user_logs(tmp_path: Path):
    db = GateDB(tmp_path / "strict.db")
    alice = db.enroll_user_sample("Alice", _dummy_embedding(0.21), ble_mac="11:22:33:44:55:66")
    bob = db.enroll_user_sample("Bob", _dummy_embedding(0.42), ble_mac="AA:BB:CC:DD:EE:02")

    s = db.update_settings(ble_strict_dynamic=True)
    assert s["ble_strict_dynamic"] is True

    db.log_access(alice["id"], "Alice", 0.72, "usb_camera", "GRANTED", detail="BLE 0.80m")
    db.log_access(alice["id"], "Alice", 0.70, "usb_camera", "DENIED", detail="OUT_OF_RANGE")
    db.log_access(bob["id"], "Bob", 0.65, "usb_camera", "GRANTED", detail="BLE 1.00m")

    alice_history = db.list_user_logs(alice["id"], limit=20)
    assert len(alice_history["logs"]) == 2
    assert all(row["user_id"] == alice["id"] for row in alice_history["logs"])
    assert alice_history["summary"]["total_granted"] == 1
    assert alice_history["summary"]["total_denied"] == 1
    assert alice_history["summary"]["last_granted_at"] is not None

    pm = ProximityManager(credentials=db.load_ble_credentials())
    # Strict dynamic mode must reject static token & MAC
    assert pm.process_sighting(rssi=-55, address="11:22:33:44:55:66", strict_dynamic=True)["authorized"] is False
    assert (
        pm.process_sighting(
            rssi=-55,
            local_name=f"AG:{alice['ble_token']}",
            strict_dynamic=True,
        )["authorized"]
        is False
    )

    # Read-only status before detection
    pre = pm.get_user_live_status(alice["id"], max_distance_m=1.5, ttl_sec=6.0)
    assert pre["detected"] is False
    assert pre["registered"] is True
    assert pre["reason"] == "PHONE_NOT_DETECTED"

    # Strict dynamic mode accepts 14-byte rotating HMAC token
    step = int(time.time() // 30)
    payload = compute_rotating_ble_token(alice["id"], alice["ble_secret"], step)
    ok = pm.process_sighting(
        rssi=-59,
        manufacturer_data_hex={"65535": payload.hex()},
        strict_dynamic=True,
    )
    assert ok["authorized"] is True
    assert ok["auth_method"] == "signed_token"

    live = pm.get_user_live_status(alice["id"], max_distance_m=1.5, ttl_sec=6.0)
    assert live["detected"] is True
    assert live["in_range"] is True
    assert live["reason"] == "OK"


def test_qr_util_iso18004_opencv_roundtrip():
    import cv2
    import xml.etree.ElementTree as ET

    detector = cv2.QRCodeDetector()
    samples = [
        "hi",
        "V2:" + ("X" * 22),
        "V4:" + ("Y" * 55),
        "V7:" + ("Z" * 115),
        "V10:" + ("Q" * 185),
        "V14:" + ("K" * 340),
        json.dumps(
            {
                "v": 1,
                "user_id": 7,
                "name": "Siddharth S",
                "role": "Resident",
                "uuid": "6e400001-b5a3-f393-e0a9-e50e24dcca9e",
                "token": "2C2787D4BEB1",
                "secret": "c3d512b28ccf2fd14ff1563738a74fab",
                "tx_power_1m": -59.0,
                "base_url": "https://192.168.1.42:7000",
            },
            separators=(",", ":"),
        ),
    ]
    for text in samples:
        matrix = encode_qr_matrix(text)
        arr = np.pad(np.where(np.array(matrix), 0, 255).astype(np.uint8), 4, constant_values=255)
        img = cv2.cvtColor(np.repeat(np.repeat(arr, 6, axis=0), 6, axis=1), cv2.COLOR_GRAY2BGR)
        decoded, _pts, _ = detector.detectAndDecode(img)
        assert decoded == text

    svg = render_qr_svg(samples[-1], border=4, box_size=5)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert len(list(root)) == 2  # white background <rect> + dark module <path>


def test_fastapi_phase_a_pairing_qr_and_phone_endpoints(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)

    ananya = main_mod.db.enroll_user_sample(
        "Ananya",
        _dummy_embedding(0.35),
        role="Resident",
        photo_jpeg=b"\xff\xd8\xff\xe0MOCK_JPEG",
    )
    vikram = main_mod.db.enroll_user_sample(
        "Vikram",
        _dummy_embedding(0.55),
        role="Staff",
    )
    main_mod.refresh_gallery()

    main_mod.db.log_access(ananya["id"], "Ananya", 0.78, "usb_camera", "GRANTED", detail="BLE 0.85m")
    main_mod.db.log_access(vikram["id"], "Vikram", 0.71, "usb_camera", "GRANTED", detail="BLE 0.90m")

    client = TestClient(main_mod.ui.app)
    login = client.post("/api/auth/login", json={"pin": "4321"})
    assert login.status_code == 200
    admin_headers = {"X-Admin-Token": login.json()["token"]}

    # Pairing QR requires admin auth
    assert client.get(f"/api/users/{ananya['id']}/pairing-qr").status_code == 401
    qr_res = client.get(
        f"/api/users/{ananya['id']}/pairing-qr?base_url=https://192.168.1.77:7000/",
        headers=admin_headers,
    )
    assert qr_res.status_code == 200
    qr_body = qr_res.json()
    assert qr_body["payload"]["v"] == 1
    assert qr_body["payload"]["user_id"] == ananya["id"]
    assert qr_body["payload"]["secret"] == ananya["ble_secret"]
    assert qr_body["payload"]["base_url"] == "https://192.168.1.77:7000"
    assert qr_body["svg"].startswith("<svg ")

    def phone_headers(user: dict, method: str, path: str, ts_offset: int = 0, secret_override: str | None = None):
        ts = int(time.time()) + ts_offset
        sec = secret_override or user["ble_secret"]
        sig = hmac.new(
            bytes.fromhex(sec),
            f"{method.upper()}:{path}:{ts}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return {
            "X-Phone-User-Id": str(user["id"]),
            "X-Phone-Timestamp": str(ts),
            "X-Phone-Signature": sig,
        }

    # Enable strict dynamic mode and test static token rejection vs signed_token acceptance
    assert (
        client.post(
            "/api/settings",
            headers=admin_headers,
            json={"ble_required": True, "ble_strict_dynamic": True, "max_proximity_m": 1.5},
        ).status_code
        == 200
    )
    bridge_headers = {"X-BLE-Bridge-Secret": "test-bridge-secret-123456"}
    rejected_static = client.post(
        "/api/ble/sighting",
        headers=bridge_headers,
        json={"rssi": -58, "local_name": f"AG:{ananya['ble_token']}"},
    )
    assert rejected_static.status_code == 200
    assert rejected_static.json()["authorized"] is False

    rot_payload = compute_rotating_ble_token(ananya["id"], ananya["ble_secret"], int(time.time() // 30))
    accepted_dyn = client.post(
        "/api/ble/sighting",
        headers=bridge_headers,
        json={"rssi": -59, "manufacturer_data_hex": {"65535": rot_payload.hex()}},
    )
    assert accepted_dyn.status_code == 200
    assert accepted_dyn.json()["authorized"] is True

    # Phone profile, photo, logs, and status for Ananya
    prof = client.get("/api/phone/profile", headers=phone_headers(ananya, "GET", "/api/phone/profile"))
    assert prof.status_code == 200
    assert prof.json()["user"]["name"] == "Ananya"
    assert "ble_secret" not in prof.json()["user"]
    assert prof.json()["gate_settings"]["ble_strict_dynamic"] is True

    photo = client.get("/api/phone/photo", headers=phone_headers(ananya, "GET", "/api/phone/photo"))
    assert photo.status_code == 200
    assert photo.content == b"\xff\xd8\xff\xe0MOCK_JPEG"

    logs = client.get("/api/phone/logs?limit=10", headers=phone_headers(ananya, "GET", "/api/phone/logs"))
    assert logs.status_code == 200
    assert len(logs.json()["logs"]) == 1
    assert logs.json()["logs"][0]["user_id"] == ananya["id"]
    assert logs.json()["summary"]["total_granted"] == 1

    st = client.get("/api/phone/status", headers=phone_headers(ananya, "GET", "/api/phone/status"))
    assert st.status_code == 200
    assert st.json()["proximity"]["in_range"] is True
    assert st.json()["proximity"]["distance_m"] == pytest.approx(1.0)

    # Auth hardening checks: missing headers, expired ts, cross-user signature, inactive user
    assert client.get("/api/phone/profile").status_code == 401
    assert (
        client.get(
            "/api/phone/profile",
            headers=phone_headers(ananya, "GET", "/api/phone/profile", ts_offset=-300),
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/phone/logs",
            headers=phone_headers(ananya, "GET", "/api/phone/logs", secret_override=vikram["ble_secret"]),
        ).status_code
        == 401
    )
    main_mod.db.set_user_active(vikram["id"], False)
    assert (
        client.get(
            "/api/phone/profile",
            headers=phone_headers(vikram, "GET", "/api/phone/profile"),
        ).status_code
        == 403
    )


def test_face_engine_empty_base64_and_corrupt_embedding_guards():
    import config as cfg

    for bad in ("", "   ", "data:image/jpeg;base64,", "data:image/png;base64,   "):
        with pytest.raises(ValueError):
            FaceEngine.decode_base64_image(bad)

    engine = FaceEngine(cfg.YUNET_MODEL_PATH, cfg.SFACE_MODEL_PATH)
    from db import GalleryEntry

    good = GalleryEntry(
        user_id=1,
        name="Valid",
        role="Resident",
        ble_mac=None,
        embedding=_dummy_embedding(0.25),
    )
    wrong_dim = GalleryEntry(
        user_id=2,
        name="WrongDim",
        role="Resident",
        ble_mac=None,
        embedding=np.ones((1, 64), dtype=np.float32),
    )
    nan_vec = GalleryEntry(
        user_id=3,
        name="NaNVec",
        role="Resident",
        ble_mac=None,
        embedding=np.full((1, 128), np.nan, dtype=np.float32),
    )
    score, matched = engine._match_gallery(_dummy_embedding(0.25), [wrong_dim, nan_vec, good])
    assert matched is good
    assert score == pytest.approx(1.0, abs=1e-4)


def test_db_finite_guards_corrupt_blob_and_close(tmp_path: Path):
    db_file = tmp_path / "guards.db"
    with GateDB(db_file) as db:
        user = db.enroll_user_sample("GuardUser", _dummy_embedding(0.2))
        for bad in (float("nan"), float("inf"), float("-inf"), True):
            with pytest.raises(ValueError):
                db.update_settings(similarity_threshold=bad)
            with pytest.raises(ValueError):
                db.update_user_ble(user["id"], tx_power_1m=bad)

        # Insert truncated blob and verify gallery + embeddings endpoint survive cleanly
        db._conn.execute(
            "INSERT INTO face_embeddings (user_id, embedding, sample_label, created_at) VALUES (?, ?, ?, ?)",
            (user["id"], b"\x01\x02\x03", "corrupt", "2026-01-01T00:00:00+00:00"),
        )
        db._conn.commit()
        gallery = db.load_active_gallery()
        assert len(gallery) == 1
        emb = db.get_user_embeddings(user["id"])
        assert emb is not None
        assert len(emb["embeddings"]) == 2
        assert emb["embeddings"][1]["corrupt"] is True
    db.close()  # Idempotent second close


def test_proximity_rejects_non_finite_rssi_and_corrupt_secret(tmp_path: Path):
    from db import BleCredential
    from proximity import verify_rotating_ble_payload

    with GateDB(tmp_path / "prox_nan.db") as db:
        alice = db.enroll_user_sample("Alice", _dummy_embedding(0.2), ble_mac="11:22:33:44:55:66")
        pm = ProximityManager(credentials=db.load_ble_credentials())

        for bad_rssi in (float("nan"), float("inf"), float("-inf"), "NaN", "inf", True):
            res = pm.process_sighting(rssi=bad_rssi, address="11:22:33:44:55:66")
            assert res["accepted"] is False
            assert res["authorized"] is False
            assert res["reason"] == "INVALID_RSSI"

        with pytest.raises(ValueError):
            calculate_ble_distance_m(float("nan"))
        with pytest.raises(ValueError):
            pm.issue_challenge(alice["id"], ttl_sec=float("nan"))
        with pytest.raises(ValueError):
            pm.start_calibration(alice["id"], duration_sec=float("inf"))

    # Corrupt non-hex secret must not raise unhandled ValueError during verification
    bad_cred = BleCredential(
        user_id=9,
        name="BadHex",
        role="Resident",
        ble_mac=None,
        ble_token=None,
        ble_secret="not-valid-hex!",
        tx_power_1m=-59.0,
    )
    payload = compute_rotating_ble_token(9, "00" * 16, int(time.time() // 30))
    assert verify_rotating_ble_payload(payload, {9: bad_cred}) is None


def test_camera_worker_pause_race_guard(monkeypatch):
    import camera_worker as cw_mod

    worker = CameraWorker(
        engine=None,  # type: ignore[arg-type]
        get_gallery_fn=lambda: [],
        get_settings_fn=lambda: {"similarity_threshold": 0.38},
        on_access_decision_fn=lambda *_args: None,
    )
    paused_during_open = threading.Event()
    released = threading.Event()
    read_called = threading.Event()

    class FakeCapture:
        def isOpened(self):
            return True

        def read(self):
            read_called.set()
            return False, None

        def release(self):
            released.set()

    monkeypatch.setattr(cw_mod, "discover_usb_camera_device", lambda: ("/dev/video0", "FakeCam"))

    def fake_open(_dev):
        worker.set_enabled(False)
        paused_during_open.set()
        return FakeCapture()

    monkeypatch.setattr(worker, "_open_camera", fake_open)
    worker.start()
    try:
        assert paused_during_open.wait(timeout=2.0)
        assert released.wait(timeout=2.0)
        assert not read_called.is_set()
        st = worker.get_status()
        assert st["camera_enabled"] is False
        assert st["camera_connected"] is False
        assert st["camera_name"] == "Paused"
    finally:
        worker.stop()


def test_fastapi_input_validation_and_no_500s(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)
    try:
        client = TestClient(main_mod.ui.app, raise_server_exceptions=False)
        token = client.post("/api/auth/login", json={"pin": "4321"}).json()["token"]
        hdrs = {"X-Admin-Token": token}
        u = main_mod.db.enroll_user_sample("ValidUser", _dummy_embedding(0.2), ble_mac="11:22:33:44:55:66")
        main_mod.refresh_gallery()

        # Malformed / non-object JSON must return 400 (not 500)
        assert client.post("/api/auth/login", content=b"{bad", headers={"Content-Type": "application/json"}).status_code == 400
        assert client.post("/api/auth/login", json=[1, 2]).status_code == 400
        assert client.post("/api/verify-image", content=b"", headers={"Content-Type": "application/json"}).status_code == 400

        # Empty data-URI must return 400 (not cv2.error 500)
        assert client.post("/api/verify-image", json={"image_base64": "data:image/jpeg;base64,"}).status_code == 400
        assert (
            client.post(
                "/api/enroll",
                headers=hdrs,
                json={"name": "Bob", "image_base64": "data:image/jpeg;base64,"},
            ).status_code
            == 400
        )

        # Invalid field types must return 400 (not 500)
        assert client.post("/api/settings", headers=hdrs, json={"similarity_threshold": "bad"}).status_code == 400
        assert client.post("/api/settings", headers=hdrs, json={"similarity_threshold": "NaN"}).status_code == 400
        assert client.post(f"/api/users/{u['id']}/ble", headers=hdrs, json={"tx_power_1m": "abc"}).status_code == 400
        assert client.post(f"/api/users/{u['id']}/ble/calibrate", headers=hdrs, json={"duration_sec": "abc"}).status_code == 400
        assert client.post(f"/api/users/{u['id']}/ble/calibrate", headers=hdrs, json={"duration_sec": "NaN"}).status_code == 400

        # Non-finite RSSI must be rejected without poisoning /api/health or /api/phone/status
        nan_ble = client.post(
            "/api/ble/sighting",
            headers={"X-BLE-Bridge-Secret": "test-bridge-secret-123456"},
            json={"rssi": "NaN", "address": "11:22:33:44:55:66"},
        )
        assert nan_ble.status_code == 200
        assert nan_ble.json()["accepted"] is False
        assert nan_ble.json()["reason"] == "INVALID_RSSI"
        assert client.get("/api/health").status_code == 200
    finally:
        main_mod.db.close()


def test_fastapi_unlock_duration_and_android_countdown_contract(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)
    try:
        bridge_calls: list[tuple[str, tuple]] = []
        monkeypatch.setattr(main_mod.Bridge, "call", lambda m, *a: bridge_calls.append((m, a)) or "OK")

        client = TestClient(main_mod.ui.app, raise_server_exceptions=False)
        hdrs = {"X-Admin-Token": client.post("/api/auth/login", json={"pin": "4321"}).json()["token"]}
        u = main_mod.db.enroll_user_sample("Ananya", _dummy_embedding(0.35))
        main_mod.refresh_gallery()

        s_res = client.post("/api/settings", headers=hdrs, json={"unlock_duration_ms": 12000})
        assert s_res.status_code == 200
        assert s_res.json()["settings"]["unlock_duration_ms"] == 12000

        bridge_calls.clear()
        unlock_res = client.post("/api/door/unlock", headers=hdrs)
        assert unlock_res.status_code == 200
        unlock_args = [a for m, a in bridge_calls if m == "unlock_door"]
        assert len(unlock_args) == 1
        _uname, total_ms = unlock_args[0]
        assert total_ms >= 16000  # intro (~4635ms) + 12000ms + 400ms

        ts = int(time.time())
        sig = hmac.new(
            bytes.fromhex(u["ble_secret"]),
            f"GET:/api/phone/status:{ts}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        st = client.get(
            "/api/phone/status",
            headers={
                "X-Phone-User-Id": str(u["id"]),
                "X-Phone-Timestamp": str(ts),
                "X-Phone-Signature": sig,
            },
        )
        assert st.status_code == 200
        dc = st.json()["door_countdown"]
        assert dc["active"] is True
        assert dc["phase"] in ("ANIMATING", "COUNTDOWN", "CLOSING")
        assert dc["total_ms"] == total_ms
        assert dc["remaining_ms"] > 0
        assert dc["countdown_remaining_sec"] == 12
        assert dc["name"] == "Admin"
    finally:
        main_mod.db.close()


def test_fastapi_admin_login_rate_limiter(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)
    try:
        client = TestClient(main_mod.ui.app, raise_server_exceptions=False)
        for _ in range(5):
            r = client.post("/api/auth/login", json={"pin": "0000"})
            assert r.status_code == 401
        r_blocked = client.post("/api/auth/login", json={"pin": "4321"})
        assert r_blocked.status_code == 429
    finally:
        main_mod.mpu_leds.stop()
        main_mod.db.close()


def test_default_10s_countdown_standby_blue_blink_and_deny_countdown(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)
    try:
        bridge_calls: list[tuple[str, tuple]] = []
        monkeypatch.setattr(main_mod.Bridge, "call", lambda m, *a: bridge_calls.append((m, a)) or "OK")

        client = TestClient(main_mod.ui.app, raise_server_exceptions=False)
        health = client.get("/api/health").json()
        assert health["settings"]["unlock_duration_ms"] == 5000
        assert health["deny_countdown"]["active"] is False

        # Standby Blue LED alternates (0,0,1) <-> (0,0,0) when LOCKED
        main_mod.mpu_leds.set_standby()
        assert main_mod.mpu_leds._last_written_rgb == (0, 0, 1)
        main_mod.mpu_leds._standby_blink_on = False
        main_mod.mpu_leds._write_rgb(0, 0, 0)
        assert main_mod.mpu_leds._last_written_rgb == (0, 0, 0)

        # Unrecognized face -> DENIED holds Red LED (1,0,0), plays momentary intro, then 10s countdown
        monkeypatch.setattr(
            main_mod.engine,
            "decode_base64_image",
            lambda _b64: np.zeros((100, 100, 3), dtype=np.uint8),
        )
        monkeypatch.setattr(
            main_mod.engine,
            "recognize_frame",
            lambda *_a, **_kw: (
                [DetectionMatch("Unknown", None, None, None, 0.12, 0.91, (0, 0, 40, 40), granted=False)],
                np.zeros((100, 100, 3), dtype=np.uint8),
            ),
        )
        res = client.post("/api/verify-image", json={"image_base64": "ZmFrZQ=="})
        assert res.status_code == 200
        body = res.json()
        assert body["decision"] == "DENIED"
        assert ("deny_access", ()) in bridge_calls
        assert main_mod.mpu_leds.get_state() == "DENIED"
        assert main_mod.mpu_leds._last_written_rgb == (1, 0, 0)

        dc_deny = body["countdown"]
        assert dc_deny["active"] is True
        assert dc_deny["phase"] == "ANIMATING"
        assert dc_deny["countdown_remaining_sec"] == 10
        assert dc_deny["total_ms"] == 14000

        # Check /api/health reports deny_countdown while Android door_countdown stays inactive
        h_deny = client.get("/api/health").json()
        assert h_deny["deny_countdown"]["active"] is True
        assert h_deny["deny_countdown"]["countdown_remaining_sec"] == 10
        assert h_deny["door_countdown"]["active"] is False

        # Simulated progression past momentary intro (3.7s) -> COUNTDOWN phase with Red still ON
        main_mod.mpu_leds._active_started_mono -= 3.7
        dc_mid = main_mod.mpu_leds.get_deny_countdown_info()
        assert dc_mid["active"] is True
        assert dc_mid["phase"] == "COUNTDOWN"
        assert dc_mid["countdown_remaining_sec"] == 10
        assert main_mod.mpu_leds._last_written_rgb == (1, 0, 0)

        # Manual unlock defaults to 5s countdown
        hdrs = {"X-Admin-Token": client.post("/api/auth/login", json={"pin": "4321"}).json()["token"]}
        bridge_calls.clear()
        unl = client.post("/api/door/unlock", headers=hdrs).json()
        assert unl["countdown"]["countdown_remaining_sec"] == 5
        assert main_mod.mpu_leds._last_written_rgb == (0, 1, 0)
    finally:
        main_mod.mpu_leds.stop()
        main_mod.db.close()


def test_camera_worker_skips_retrigger_while_denied_or_unlocked():
    decisions: list[tuple[str, dict | None]] = []
    settings = {
        "similarity_threshold": 0.38,
        "ble_required": False,
        "face_distance_required": False,
    }
    state = {"val": "LOCKED"}
    worker = CameraWorker(
        engine=None,  # type: ignore[arg-type]
        get_gallery_fn=lambda: [],
        get_settings_fn=lambda: settings,
        on_access_decision_fn=lambda _m, src, ev: decisions.append((src, ev)),
        get_gate_state_fn=lambda: state["val"],
    )
    unknown = DetectionMatch(
        name="Unknown",
        user_id=None,
        role=None,
        ble_mac=None,
        confidence=0.15,
        det_score=0.90,
        box=(10, 10, 80, 80),
        granted=False,
    )
    worker._process_matches([unknown], settings=settings)
    assert len(decisions) == 1

    # While active DENIED or UNLOCKED countdown is running, continuous camera frames don't retrigger
    worker._last_deny_ts = 0.0
    state["val"] = "DENIED"
    worker._process_matches([unknown], settings=settings)
    state["val"] = "UNLOCKED"
    worker._process_matches([unknown], settings=settings)
    assert len(decisions) == 1

    state["val"] = "LOCKED"
    worker._process_matches([unknown], settings=settings)
    assert len(decisions) == 2


def test_pending_30s_window_tap_then_ble_unlock_and_timeout(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)
    try:
        bridge_calls: list[tuple[str, tuple]] = []
        monkeypatch.setattr(main_mod.Bridge, "call", lambda m, *a: bridge_calls.append((m, a)) or "OK")
        monkeypatch.setattr(main_mod, "_detect_lan_ipv4", lambda: "192.168.1.88")

        client = TestClient(main_mod.ui.app, raise_server_exceptions=False)
        admin_hdrs = {"X-Admin-Token": client.post("/api/auth/login", json={"pin": "4321"}).json()["token"]}
        bridge_hdrs = {"X-BLE-Bridge-Secret": "test-bridge-secret-123456"}

        alice = main_mod.db.enroll_user_sample("Alice", _dummy_embedding(0.25), role="Resident")
        bob = main_mod.db.enroll_user_sample("Bob", _dummy_embedding(0.55), role="Staff")
        main_mod.refresh_gallery()

        # Pairing QR replaces loopback ?base_url=127.0.0.1 with detected LAN IPv4
        qr = client.get(
            f"/api/users/{alice['id']}/pairing-qr?base_url=http://127.0.0.1:7000",
            headers=admin_hdrs,
        )
        assert qr.status_code == 200
        assert qr.json()["payload"]["base_url"] == "http://192.168.1.88:7000"

        def phone_hdrs(user: dict, method: str, path: str):
            ts = int(time.time())
            sig = hmac.new(
                bytes.fromhex(user["ble_secret"]),
                f"{method.upper()}:{path}:{ts}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            return {
                "X-Phone-User-Id": str(user["id"]),
                "X-Phone-Timestamp": str(ts),
                "X-Phone-Signature": sig,
            }

        # Enable BLE 2FA + Strict Dynamic mode
        assert (
            client.post(
                "/api/settings",
                headers=admin_hdrs,
                json={"ble_required": True, "ble_strict_dynamic": True, "max_proximity_m": 1.5},
            ).status_code
            == 200
        )

        # Tap before face verify -> 409 NO_PENDING_VERIFICATION
        pre_tap = client.post("/api/phone/proximity-tap", headers=phone_hdrs(alice, "POST", "/api/phone/proximity-tap"))
        assert pre_tap.status_code == 409
        assert pre_tap.json()["reason"] == "NO_PENDING_VERIFICATION"

        # Pre-session BLE sighting must NOT bypass post-face timer check
        pre_payload = compute_rotating_ble_token(alice["id"], alice["ble_secret"], int(time.time() // 30))
        client.post(
            "/api/ble/sighting",
            headers=bridge_hdrs,
            json={"rssi": -55, "manufacturer_data_hex": {"65535": pre_payload.hex()}},
        )

        # Step 1: Verify Alice's face -> starts 30s pending window & wipes stale BLE cache
        monkeypatch.setattr(main_mod.engine, "decode_base64_image", lambda _b64: np.zeros((240, 320, 3), dtype=np.uint8))
        monkeypatch.setattr(
            main_mod.engine,
            "recognize_frame",
            lambda *_a, **_kw: (
                [DetectionMatch("Alice", alice["id"], "Resident", None, 0.74, 0.96, (20, 20, 80, 80), granted=True)],
                np.zeros((240, 320, 3), dtype=np.uint8),
            ),
        )
        v_res = client.post("/api/verify-image", json={"image_base64": "ZmFrZQ=="})
        assert v_res.status_code == 200
        assert v_res.json()["decision"] == "WAIT_PROXIMITY"
        assert v_res.json()["pending_verification"]["active"] is True

        # Wrong user tapping -> 403 USER_MISMATCH
        wrong_tap = client.post("/api/phone/proximity-tap", headers=phone_hdrs(bob, "POST", "/api/phone/proximity-tap"))
        assert wrong_tap.status_code == 403
        assert wrong_tap.json()["reason"] == "USER_MISMATCH"

        # Alice taps button BEFORE BLE arrives -> 409 PHONE_NOT_DETECTED (pre-session wiped), marks phone_tap_received=True
        tap1 = client.post("/api/phone/proximity-tap", headers=phone_hdrs(alice, "POST", "/api/phone/proximity-tap"))
        assert tap1.status_code == 409
        assert tap1.json()["reason"] == "PHONE_NOT_DETECTED"
        assert client.get("/api/health").json()["pending_verification"]["phone_tap_received"] is True

        # Out-of-range BLE sighting (-82 dBm ~ 8.3m) -> updates distance, does NOT unlock
        far_res = client.post(
            "/api/ble/sighting",
            headers=bridge_hdrs,
            json={"rssi": -82, "manufacturer_data_hex": {"65535": pre_payload.hex()}},
        )
        assert far_res.status_code == 200
        assert far_res.json()["pending_outcome"]["unlocked"] is False

        # Step closer into range (-48 dBm brings EMA well below 1.5m) -> auto-unlocks door!
        for _ in range(3):
            near_res = client.post(
                "/api/ble/sighting",
                headers=bridge_hdrs,
                json={"rssi": -48, "manufacturer_data_hex": {"65535": pre_payload.hex()}},
            )
            if near_res.json().get("pending_outcome", {}).get("unlocked"):
                break
        assert near_res.json()["pending_outcome"]["unlocked"] is True
        assert client.get("/api/health").json()["door_countdown"]["active"] is True
        assert any(m == "unlock_door" for m, _a in bridge_calls)

        # Phone logs now contain Alice's granted BLE entry
        alice_logs = client.get("/api/phone/logs", headers=phone_hdrs(alice, "GET", "/api/phone/logs")).json()
        assert alice_logs["summary"]["total_granted"] >= 1

        # Simulate timeout expiry path cleanly
        main_mod.mpu_leds.set_standby()
        bridge_calls.clear()
        v2 = client.post("/api/verify-image", json={"image_base64": "ZmFrZQ=="})
        assert v2.json()["decision"] == "WAIT_PROXIMITY"
        sid = v2.json()["pending_verification"]["session_id"]
        main_mod.pending_mgr._timer_fired(sid)
        assert ("deny_access", ()) in bridge_calls
        assert main_mod.mpu_leds.get_deny_countdown_info()["active"] is True
    finally:
        main_mod.pending_mgr.stop()
        main_mod.mpu_leds.stop()
        main_mod.db.close()


def test_host_ble_scanner_reloads_secret_and_posts(tmp_path: Path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    sec_file = tmp_path / ".ble_bridge_secret"
    sec_file.write_text("old-secret", encoding="utf-8")
    state = {"expected": "new-secret", "seen": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            hdr = self.headers.get("X-BLE-Bridge-Secret", "")
            if hdr != state["expected"]:
                self.send_response(401)
                self.end_headers()
                return
            state["seen"].append((self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "authorized": True}).encode("utf-8"))

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        res1, code1 = host_ble_scanner.post_json(f"{base}/api/ble/heartbeat", {"adapter": "hci0"}, "old-secret")
        assert code1 == 401 and res1 is None

        # Simulate container rotating secret and host scanner reloading it
        sec_file.write_text("new-secret", encoding="utf-8")
        reloaded = host_ble_scanner.load_bridge_secret(None, sec_file)
        res2, code2 = host_ble_scanner.post_json(f"{base}/api/ble/heartbeat", {"adapter": "hci0"}, reloaded)
        assert code2 == 200 and res2["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_proximity_layer_race_settings_reset_and_calibration_cleanup(tmp_path: Path, monkeypatch):
    main_mod = _setup_mocked_main(tmp_path, monkeypatch)
    try:
        bridge_calls: list[tuple[str, tuple]] = []
        monkeypatch.setattr(main_mod.Bridge, "call", lambda m, *a: bridge_calls.append((m, a)) or "OK")

        client = TestClient(main_mod.ui.app, raise_server_exceptions=False)
        admin_hdrs = {"X-Admin-Token": client.post("/api/auth/login", json={"pin": "4321"}).json()["token"]}
        bridge_hdrs = {"X-BLE-Bridge-Secret": "test-bridge-secret-123456"}

        alice = main_mod.db.enroll_user_sample("Alice", _dummy_embedding(0.25), ble_mac="AA:11:22:33:44:55")
        main_mod.refresh_gallery()

        # 1) Updating calibrated tx_power_1m invalidates stale _tracked distance and disabled user clears calibration/challenge
        main_mod.proximity.process_sighting(rssi=-59, address="AA:11:22:33:44:55", path_loss_n=2.5)
        main_mod.proximity.start_calibration(alice["id"], duration_sec=6.0)
        main_mod.proximity.issue_challenge(alice["id"])
        assert alice["id"] in main_mod.proximity._tracked
        upd = client.post(
            f"/api/users/{alice['id']}/ble",
            headers=admin_hdrs,
            json={"tx_power_1m": -75.0},
        )
        assert upd.status_code == 200
        assert alice["id"] not in main_mod.proximity._tracked

        assert client.post(f"/api/users/{alice['id']}/toggle", headers=admin_hdrs, json={"is_active": False}).status_code == 200
        assert alice["id"] not in main_mod.proximity._calibrations
        assert not any(ch.user_id == alice["id"] for ch in main_mod.proximity._challenges.values())
        assert client.post(f"/api/users/{alice['id']}/toggle", headers=admin_hdrs, json={"is_active": True}).status_code == 200

        # 2) Configurable proximity_window_sec=60 forwards ~62000ms to MCU proximity_wait_ms
        assert (
            client.post(
                "/api/settings",
                headers=admin_hdrs,
                json={"ble_required": True, "ble_strict_dynamic": False, "proximity_window_sec": 60},
            ).status_code
            == 200
        )
        alice_match = DetectionMatch("Alice", alice["id"], "Resident", None, 0.78, 0.95, (10, 10, 80, 80), granted=True)
        eval1 = main_mod.evaluate_gate_access(alice_match, main_mod.db.get_settings())
        assert eval1["decision"] == "WAIT_PROXIMITY"
        bridge_calls.clear()
        snap = main_mod.handle_access_wait(alice_match, eval1, source="usb_camera")
        assert snap is not None and snap["active"] is True
        wait_ms_calls = [a[0] for m, a in bridge_calls if m == "proximity_wait_ms"]
        assert len(wait_ms_calls) == 1 and wait_ms_calls[0] >= 60000

        # 3) Concurrent BLE completion + stale usb_camera evaluation must NOT double-unlock or log duplicate GRANTED
        client.post("/api/ble/sighting", headers=bridge_hdrs, json={"rssi": -50, "address": "AA:11:22:33:44:55"})
        stale_eval = main_mod.evaluate_gate_access(alice_match, main_mod.db.get_settings())
        # Inject stale session id as if CameraWorker evaluated right before BLE consumed session
        stale_eval = dict(stale_eval, decision="GRANTED", pending_session_id=snap["session_id"])
        logs_before = len(main_mod.db.list_logs(limit=50))
        bridge_calls.clear()
        main_mod.handle_access_decision(alice_match, source="usb_camera", evaluation=stale_eval)
        assert not [m for m, _a in bridge_calls if m == "unlock_door"]
        assert len(main_mod.db.list_logs(limit=50)) == logs_before
        assert main_mod.camera_worker.get_status()["last_detection"]["decision"] == "GRANTED"

        # Disabling ble_required clears active WAIT_PROXIMITY session and reverts LED state cleanly
        client.post("/api/door/lock", headers=admin_hdrs)
        eval2 = main_mod.evaluate_gate_access(alice_match, main_mod.db.get_settings())
        main_mod.handle_access_wait(alice_match, eval2, source="usb_camera")
        assert main_mod.pending_mgr.get_snapshot()["active"] is True
        assert main_mod.mpu_leds.get_state() == "WAIT_PROXIMITY"
        client.post("/api/settings", headers=admin_hdrs, json={"ble_required": False})
        assert main_mod.pending_mgr.get_snapshot()["active"] is False
        assert main_mod.mpu_leds.get_state() == "LOCKED"

        # Host scanner heartbeat host_lan_ip is used for Pairing QR even behind Docker bridge
        assert (
            client.post(
                "/api/ble/heartbeat",
                headers=bridge_hdrs,
                json={"adapter": "hci0", "host_lan_ip": "192.168.137.81"},
            ).status_code
            == 200
        )
        assert main_mod._detect_lan_ipv4() == "192.168.137.81"
    finally:
        main_mod.pending_mgr.stop()
        main_mod.mpu_leds.stop()
        main_mod.db.close()
