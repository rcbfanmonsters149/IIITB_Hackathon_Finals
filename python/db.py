"""Thread-safe SQLite persistence for authorized users, face embeddings, logs, and settings."""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from config import (
    DEFAULT_ADMIN_PIN,
    DEFAULT_BLE_REQUIRED,
    DEFAULT_BLE_STRICT_DYNAMIC,
    DEFAULT_CAMERA_FOCAL_PX,
    DEFAULT_FACE_DISTANCE_REQUIRED,
    DEFAULT_MAX_FACE_DISTANCE_M,
    DEFAULT_MAX_PROXIMITY_M,
    DEFAULT_PATH_LOSS_N,
    DEFAULT_PROXIMITY_TTL_SEC,
    DEFAULT_PROXIMITY_WINDOW_SEC,
    DEFAULT_SIMILARITY_THRESHOLD,
    DEFAULT_TX_POWER_1M,
    DEFAULT_UNLOCK_DURATION_MS,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash_pin(pin: str, salt: bytes | None = None) -> str:
    if salt is None:
        salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, 120_000)
    return f"{salt.hex()}:{digest.hex()}"


def _verify_pin_hash(pin: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, 120_000)
    return hmac.compare_digest(candidate, expected)


@dataclass(frozen=True)
class GalleryEntry:
    user_id: int
    name: str
    role: str
    ble_mac: str | None
    embedding: np.ndarray


@dataclass(frozen=True)
class BleCredential:
    user_id: int
    name: str
    role: str
    ble_mac: str | None
    ble_token: str | None
    ble_secret: str
    tx_power_1m: float


def _generate_ble_token() -> str:
    return secrets.token_hex(6).upper()


def _generate_ble_secret() -> str:
    return secrets.token_hex(16)


def _clamp_finite(value, caster, lo, hi, field_name: str):
    """Cast value to a finite number and clamp within [lo, hi]."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a number.")
    num = caster(value)
    if not math.isfinite(float(num)):
        raise ValueError(f"{field_name} must be a finite number.")
    return max(lo, min(hi, num))


class GateDB:
    """SQLite database wrapper for face enrollment, BLE proximity credentials, and access auditing."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._init_schema()

    def close(self) -> None:
        """Close the underlying SQLite connection safely and idempotently."""
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def __enter__(self) -> GateDB:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    role TEXT NOT NULL DEFAULT 'Resident',
                    ble_mac TEXT,
                    ble_token TEXT,
                    ble_secret TEXT,
                    tx_power_1m REAL NOT NULL DEFAULT -59.0,
                    photo_jpeg BLOB,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS face_embeddings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    embedding BLOB NOT NULL,
                    sample_label TEXT NOT NULL DEFAULT 'default',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS access_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    detected_name TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    source TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            defaults = {
                "admin_pin_hash": _hash_pin(DEFAULT_ADMIN_PIN),
                "similarity_threshold": str(DEFAULT_SIMILARITY_THRESHOLD),
                "unlock_duration_ms": str(DEFAULT_UNLOCK_DURATION_MS),
                "ble_required": "true" if DEFAULT_BLE_REQUIRED else "false",
                "ble_strict_dynamic": "true" if DEFAULT_BLE_STRICT_DYNAMIC else "false",
                "max_proximity_m": str(DEFAULT_MAX_PROXIMITY_M),
                "proximity_ttl_sec": str(DEFAULT_PROXIMITY_TTL_SEC),
                "proximity_window_sec": str(DEFAULT_PROXIMITY_WINDOW_SEC),
                "path_loss_n": str(DEFAULT_PATH_LOSS_N),
                "face_distance_required": "true" if DEFAULT_FACE_DISTANCE_REQUIRED else "false",
                "max_face_distance_m": str(DEFAULT_MAX_FACE_DISTANCE_M),
                "camera_focal_px": str(DEFAULT_CAMERA_FOCAL_PX),
            }
            for key, value in defaults.items():
                self._ensure_default_setting(key, value)

            migrated = self._conn.execute(
                "SELECT value FROM settings WHERE key = 'two_step_v1_migrated'"
            ).fetchone()
            if migrated is None:
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("ble_required", "true" if DEFAULT_BLE_REQUIRED else "false"),
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("unlock_duration_ms", str(DEFAULT_UNLOCK_DURATION_MS)),
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("proximity_window_sec", str(DEFAULT_PROXIMITY_WINDOW_SEC)),
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("two_step_v1_migrated", "true"),
                )

            user_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(users)").fetchall()
            }
            user_migrations = {
                "photo_jpeg": "BLOB",
                "ble_token": "TEXT",
                "ble_secret": "TEXT",
                "tx_power_1m": f"REAL NOT NULL DEFAULT {DEFAULT_TX_POWER_1M}",
            }
            for col_name, col_type in user_migrations.items():
                if col_name not in user_cols:
                    self._conn.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}")

            log_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(access_logs)").fetchall()
            }
            if "detail" not in log_cols:
                self._conn.execute("ALTER TABLE access_logs ADD COLUMN detail TEXT NOT NULL DEFAULT ''")

            # Backfill missing BLE credentials for existing Phase 1 enrolled users
            missing_rows = self._conn.execute(
                "SELECT id, ble_token, ble_secret FROM users WHERE ble_token IS NULL OR ble_secret IS NULL"
            ).fetchall()
            for r in missing_rows:
                tok = r["ble_token"] or _generate_ble_token()
                sec = r["ble_secret"] or _generate_ble_secret()
                self._conn.execute(
                    "UPDATE users SET ble_token = ?, ble_secret = ? WHERE id = ?",
                    (tok, sec, int(r["id"])),
                )
            self._conn.commit()

    def _ensure_default_setting(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )

    def verify_admin_pin(self, pin: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key = 'admin_pin_hash'"
            ).fetchone()
            if not row:
                return False
            return _verify_pin_hash(pin, row["value"])

    def update_admin_pin(self, new_pin: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('admin_pin_hash', ?)",
                (_hash_pin(new_pin),),
            )
            self._conn.commit()

    def get_settings(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, value FROM settings WHERE key != 'admin_pin_hash'"
            ).fetchall()
            raw = {r["key"]: r["value"] for r in rows}
        return {
            "similarity_threshold": float(raw.get("similarity_threshold", DEFAULT_SIMILARITY_THRESHOLD)),
            "unlock_duration_ms": int(raw.get("unlock_duration_ms", DEFAULT_UNLOCK_DURATION_MS)),
            "ble_required": raw.get("ble_required", "true" if DEFAULT_BLE_REQUIRED else "false").lower() == "true",
            "ble_strict_dynamic": raw.get("ble_strict_dynamic", "false").lower() == "true",
            "max_proximity_m": float(raw.get("max_proximity_m", DEFAULT_MAX_PROXIMITY_M)),
            "proximity_ttl_sec": float(raw.get("proximity_ttl_sec", DEFAULT_PROXIMITY_TTL_SEC)),
            "proximity_window_sec": float(raw.get("proximity_window_sec", DEFAULT_PROXIMITY_WINDOW_SEC)),
            "path_loss_n": float(raw.get("path_loss_n", DEFAULT_PATH_LOSS_N)),
            "face_distance_required": raw.get("face_distance_required", "false").lower() == "true",
            "max_face_distance_m": float(raw.get("max_face_distance_m", DEFAULT_MAX_FACE_DISTANCE_M)),
            "camera_focal_px": float(raw.get("camera_focal_px", DEFAULT_CAMERA_FOCAL_PX)),
        }

    def update_settings(
        self,
        similarity_threshold: float | None = None,
        unlock_duration_ms: int | None = None,
        ble_required: bool | None = None,
        ble_strict_dynamic: bool | None = None,
        max_proximity_m: float | None = None,
        proximity_ttl_sec: float | None = None,
        proximity_window_sec: float | None = None,
        path_loss_n: float | None = None,
        face_distance_required: bool | None = None,
        max_face_distance_m: float | None = None,
        camera_focal_px: float | None = None,
    ) -> dict:
        numeric_specs = [
            ("similarity_threshold", similarity_threshold, float, 0.20, 0.85, "{:.3f}"),
            ("unlock_duration_ms", unlock_duration_ms, int, 1000, 15000, "{}"),
            ("max_proximity_m", max_proximity_m, float, 0.3, 15.0, "{:.2f}"),
            ("proximity_ttl_sec", proximity_ttl_sec, float, 1.5, 60.0, "{:.1f}"),
            ("proximity_window_sec", proximity_window_sec, float, 5.0, 120.0, "{:.1f}"),
            ("path_loss_n", path_loss_n, float, 1.5, 4.5, "{:.2f}"),
            ("max_face_distance_m", max_face_distance_m, float, 0.4, 8.0, "{:.2f}"),
            ("camera_focal_px", camera_focal_px, float, 0.0, 4000.0, "{:.1f}"),
        ]
        bool_specs = [
            ("ble_required", ble_required),
            ("ble_strict_dynamic", ble_strict_dynamic),
            ("face_distance_required", face_distance_required),
        ]
        with self._lock:
            for key, val, caster, lo, hi, fmt in numeric_specs:
                if val is not None:
                    clamped = _clamp_finite(val, caster, lo, hi, key)
                    self._conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        (key, fmt.format(clamped)),
                    )
            for key, val in bool_specs:
                if val is not None:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        (key, "true" if bool(val) else "false"),
                    )
            self._conn.commit()
        return self.get_settings()

    def enroll_user_sample(
        self,
        name: str,
        embedding: np.ndarray,
        role: str = "Resident",
        ble_mac: str | None = None,
        sample_label: str = "sample",
        photo_jpeg: bytes | None = None,
    ) -> dict:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("User name cannot be empty.")
        clean_role = role.strip() or "Resident"
        clean_mac = ble_mac.strip().upper() if ble_mac and ble_mac.strip() else None
        vec_arr = np.asarray(embedding, dtype=np.float32).reshape(-1)
        if vec_arr.size == 0 or not np.all(np.isfinite(vec_arr)):
            raise ValueError("Embedding must be a non-empty finite float32 vector.")
        vec_bytes = vec_arr.tobytes()
        photo_blob = sqlite3.Binary(photo_jpeg) if photo_jpeg is not None else None
        now = _utc_now_iso()

        with self._lock:
            existing = self._conn.execute(
                "SELECT id, ble_token, ble_secret FROM users WHERE name = ?",
                (clean_name,),
            ).fetchone()
            if existing:
                user_id = int(existing["id"])
                updates = ["role = ?"]
                params: list = [clean_role]
                if clean_mac is not None:
                    updates.append("ble_mac = ?")
                    params.append(clean_mac)
                if photo_blob is not None:
                    updates.append("photo_jpeg = ?")
                    params.append(photo_blob)
                if not existing["ble_token"]:
                    updates.append("ble_token = ?")
                    params.append(_generate_ble_token())
                if not existing["ble_secret"]:
                    updates.append("ble_secret = ?")
                    params.append(_generate_ble_secret())
                params.append(user_id)
                self._conn.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
            else:
                cur = self._conn.execute(
                    """
                    INSERT INTO users (name, role, ble_mac, ble_token, ble_secret, tx_power_1m, photo_jpeg, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        clean_name,
                        clean_role,
                        clean_mac,
                        _generate_ble_token(),
                        _generate_ble_secret(),
                        DEFAULT_TX_POWER_1M,
                        photo_blob,
                        now,
                    ),
                )
                user_id = int(cur.lastrowid)

            self._conn.execute(
                "INSERT INTO face_embeddings (user_id, embedding, sample_label, created_at) VALUES (?, ?, ?, ?)",
                (user_id, sqlite3.Binary(vec_bytes), sample_label, now),
            )
            self._conn.commit()
            return self.get_user(user_id)

    def get_user(self, user_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT u.id, u.name, u.role, u.ble_mac, u.ble_token, u.ble_secret,
                       u.tx_power_1m, u.is_active, u.created_at,
                       (u.photo_jpeg IS NOT NULL) AS has_photo,
                       COUNT(e.id) AS sample_count
                FROM users u
                LEFT JOIN face_embeddings e ON e.user_id = u.id
                WHERE u.id = ?
                GROUP BY u.id
                """,
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_users(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT u.id, u.name, u.role, u.ble_mac, u.ble_token, u.ble_secret,
                       u.tx_power_1m, u.is_active, u.created_at,
                       (u.photo_jpeg IS NOT NULL) AS has_photo,
                       COUNT(e.id) AS sample_count
                FROM users u
                LEFT JOIN face_embeddings e ON e.user_id = u.id
                GROUP BY u.id
                ORDER BY u.name ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def update_user_ble(
        self,
        user_id: int,
        ble_mac: str | None = None,
        clear_mac: bool = False,
        tx_power_1m: float | None = None,
        rotate_credentials: bool = False,
    ) -> dict | None:
        """Update per-user BLE MAC, calibrated 1 m TxPower, or rotate phone token/secret."""
        with self._lock:
            existing = self.get_user(user_id)
            if existing is None:
                return None
            updates: list[str] = []
            params: list = []
            if clear_mac:
                updates.append("ble_mac = NULL")
            elif ble_mac is not None:
                clean_mac = ble_mac.strip().upper() or None
                updates.append("ble_mac = ?")
                params.append(clean_mac)
            if tx_power_1m is not None:
                clamped_tx = _clamp_finite(tx_power_1m, float, -95.0, -25.0, "tx_power_1m")
                updates.append("tx_power_1m = ?")
                params.append(round(clamped_tx, 1))
            if rotate_credentials:
                updates.append("ble_token = ?")
                params.append(_generate_ble_token())
                updates.append("ble_secret = ?")
                params.append(_generate_ble_secret())
            if updates:
                params.append(user_id)
                self._conn.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
                self._conn.commit()
        return self.get_user(user_id)

    def load_ble_credentials(self) -> list[BleCredential]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, name, role, ble_mac, ble_token, ble_secret, tx_power_1m
                FROM users
                WHERE is_active = 1
                """
            ).fetchall()
        return [
            BleCredential(
                user_id=int(r["id"]),
                name=r["name"],
                role=r["role"],
                ble_mac=r["ble_mac"],
                ble_token=r["ble_token"],
                ble_secret=r["ble_secret"] or "",
                tx_power_1m=float(r["tx_power_1m"] if r["tx_power_1m"] is not None else DEFAULT_TX_POWER_1M),
            )
            for r in rows
        ]

    def get_user_photo(self, user_id: int) -> bytes | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT photo_jpeg FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if not row or row["photo_jpeg"] is None:
                return None
            return bytes(row["photo_jpeg"])

    @staticmethod
    def _decode_embedding_blob(raw_blob: bytes | memoryview | None) -> np.ndarray | None:
        raw = bytes(raw_blob) if raw_blob is not None else b""
        if not raw or len(raw) % 4 != 0:
            return None
        vec = np.frombuffer(raw, dtype=np.float32).reshape(-1)
        if vec.size == 0 or not np.all(np.isfinite(vec)):
            return None
        return vec

    def get_user_embeddings(self, user_id: int) -> dict | None:
        user = self.get_user(user_id)
        if user is None:
            return None
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, embedding, sample_label, created_at
                FROM face_embeddings
                WHERE user_id = ?
                ORDER BY id ASC
                """,
                (user_id,),
            ).fetchall()
        samples = []
        for row in rows:
            vec = self._decode_embedding_blob(row["embedding"])
            if vec is None:
                samples.append(
                    {
                        "id": int(row["id"]),
                        "sample_label": row["sample_label"],
                        "created_at": row["created_at"],
                        "dimensions": 0,
                        "l2_norm": 0.0,
                        "vector": [],
                        "corrupt": True,
                    }
                )
                continue
            samples.append(
                {
                    "id": int(row["id"]),
                    "sample_label": row["sample_label"],
                    "created_at": row["created_at"],
                    "dimensions": int(vec.size),
                    "l2_norm": round(float(np.linalg.norm(vec)), 6),
                    "vector": [round(float(x), 6) for x in vec.tolist()],
                }
            )
        return {"user": user, "embeddings": samples}

    def set_user_active(self, user_id: int, is_active: bool) -> dict | None:
        with self._lock:
            self._conn.execute(
                "UPDATE users SET is_active = ? WHERE id = ?",
                (1 if is_active else 0, user_id),
            )
            self._conn.commit()
        return self.get_user(user_id)

    def delete_user(self, user_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def load_active_gallery(self) -> list[GalleryEntry]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT u.id AS user_id, u.name, u.role, u.ble_mac, e.embedding
                FROM face_embeddings e
                JOIN users u ON u.id = e.user_id
                WHERE u.is_active = 1
                """
            ).fetchall()
        gallery: list[GalleryEntry] = []
        for row in rows:
            vec = self._decode_embedding_blob(row["embedding"])
            if vec is None:
                continue
            gallery.append(
                GalleryEntry(
                    user_id=int(row["user_id"]),
                    name=row["name"],
                    role=row["role"],
                    ble_mac=row["ble_mac"],
                    embedding=vec.reshape(1, -1).copy(),
                )
            )
        return gallery

    def log_access(
        self,
        user_id: int | None,
        detected_name: str,
        confidence: float,
        source: str,
        decision: str,
        detail: str = "",
    ) -> dict:
        now = _utc_now_iso()
        clean_detail = str(detail or "").strip()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO access_logs (user_id, detected_name, confidence, source, decision, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, detected_name, round(float(confidence), 4), source, decision, clean_detail, now),
            )
            self._conn.commit()
            log_id = int(cur.lastrowid)
        return {
            "id": log_id,
            "user_id": user_id,
            "detected_name": detected_name,
            "confidence": round(float(confidence), 4),
            "source": source,
            "decision": decision,
            "detail": clean_detail,
            "created_at": now,
        }

    def list_logs(
        self,
        limit: int = 30,
        decision: str | None = None,
        source: str | None = None,
        search: str | None = None,
    ) -> list[dict]:
        safe_limit = max(1, min(500, int(limit)))
        clauses: list[str] = []
        params: list[object] = []

        clean_dec = (decision or "").strip().upper()
        if clean_dec and clean_dec != "ALL":
            clauses.append("UPPER(decision) = ?")
            params.append(clean_dec)

        clean_src = (source or "").strip().lower()
        if clean_src and clean_src != "all":
            clauses.append("LOWER(source) = ?")
            params.append(clean_src)

        clean_q = (search or "").strip().lower()
        if clean_q:
            like = f"%{clean_q}%"
            clauses.append("(LOWER(detected_name) LIKE ? OR LOWER(detail) LIKE ? OR LOWER(source) LIKE ?)")
            params.extend([like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT id, user_id, detected_name, confidence, source, decision, detail, created_at
            FROM access_logs
            {where_sql}
            ORDER BY id DESC
            LIMIT ?
        """
        params.append(safe_limit)
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def list_user_logs(self, user_id: int, limit: int = 40) -> dict:
        """Return access logs and aggregate counters strictly scoped to one user_id."""
        safe_limit = max(1, min(200, int(limit)))
        uid = int(user_id)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, user_id, detected_name, confidence, source, decision, detail, created_at
                FROM access_logs
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (uid, safe_limit),
            ).fetchall()
            summary_row = self._conn.execute(
                """
                SELECT
                    SUM(CASE WHEN LOWER(decision) LIKE 'granted%' THEN 1 ELSE 0 END) AS total_granted,
                    SUM(CASE WHEN LOWER(decision) LIKE 'denied%' THEN 1 ELSE 0 END) AS total_denied,
                    MAX(CASE WHEN LOWER(decision) LIKE 'granted%' THEN created_at ELSE NULL END) AS last_granted_at
                FROM access_logs
                WHERE user_id = ?
                """,
                (uid,),
            ).fetchone()
        return {
            "logs": [dict(r) for r in rows],
            "summary": {
                "total_granted": int((summary_row["total_granted"] or 0) if summary_row else 0),
                "total_denied": int((summary_row["total_denied"] or 0) if summary_row else 0),
                "last_granted_at": summary_row["last_granted_at"] if summary_row else None,
            },
        }
