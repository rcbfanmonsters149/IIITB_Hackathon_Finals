"""Thread-safe SQLite persistence for authorized users, face embeddings, logs, and settings."""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from config import (
    DEFAULT_ADMIN_PIN,
    DEFAULT_SIMILARITY_THRESHOLD,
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


class GateDB:
    """SQLite database wrapper for face enrollment and access auditing."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    role TEXT NOT NULL DEFAULT 'Resident',
                    ble_mac TEXT,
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
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._ensure_default_setting("admin_pin_hash", _hash_pin(DEFAULT_ADMIN_PIN))
            self._ensure_default_setting("similarity_threshold", str(DEFAULT_SIMILARITY_THRESHOLD))
            self._ensure_default_setting("unlock_duration_ms", str(DEFAULT_UNLOCK_DURATION_MS))
            self._ensure_default_setting("ble_required", "false")
            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(users)").fetchall()
            }
            if "photo_jpeg" not in cols:
                self._conn.execute("ALTER TABLE users ADD COLUMN photo_jpeg BLOB")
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
            "ble_required": raw.get("ble_required", "false").lower() == "true",
        }

    def update_settings(
        self,
        similarity_threshold: float | None = None,
        unlock_duration_ms: int | None = None,
        ble_required: bool | None = None,
    ) -> dict:
        with self._lock:
            if similarity_threshold is not None:
                clamped_th = max(0.20, min(0.85, float(similarity_threshold)))
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES ('similarity_threshold', ?)",
                    (f"{clamped_th:.3f}",),
                )
            if unlock_duration_ms is not None:
                clamped_ms = max(1000, min(15000, int(unlock_duration_ms)))
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES ('unlock_duration_ms', ?)",
                    (str(clamped_ms),),
                )
            if ble_required is not None:
                self._conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES ('ble_required', ?)",
                    ("true" if ble_required else "false",),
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
        vec_bytes = np.asarray(embedding, dtype=np.float32).reshape(-1).tobytes()
        photo_blob = sqlite3.Binary(photo_jpeg) if photo_jpeg is not None else None
        now = _utc_now_iso()

        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM users WHERE name = ?",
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
                params.append(user_id)
                self._conn.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
            else:
                cur = self._conn.execute(
                    "INSERT INTO users (name, role, ble_mac, photo_jpeg, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                    (clean_name, clean_role, clean_mac, photo_blob, now),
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
                SELECT u.id, u.name, u.role, u.ble_mac, u.is_active, u.created_at,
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
                SELECT u.id, u.name, u.role, u.ble_mac, u.is_active, u.created_at,
                       (u.photo_jpeg IS NOT NULL) AS has_photo,
                       COUNT(e.id) AS sample_count
                FROM users u
                LEFT JOIN face_embeddings e ON e.user_id = u.id
                GROUP BY u.id
                ORDER BY u.name ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_user_photo(self, user_id: int) -> bytes | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT photo_jpeg FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if not row or row["photo_jpeg"] is None:
                return None
            return bytes(row["photo_jpeg"])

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
            vec = np.frombuffer(row["embedding"], dtype=np.float32).reshape(-1)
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
            vec = np.frombuffer(row["embedding"], dtype=np.float32).reshape(1, -1).copy()
            gallery.append(
                GalleryEntry(
                    user_id=int(row["user_id"]),
                    name=row["name"],
                    role=row["role"],
                    ble_mac=row["ble_mac"],
                    embedding=vec,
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
    ) -> dict:
        now = _utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO access_logs (user_id, detected_name, confidence, source, decision, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, detected_name, round(float(confidence), 4), source, decision, now),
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
            "created_at": now,
        }

    def list_logs(self, limit: int = 30) -> list[dict]:
        safe_limit = max(1, min(200, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, user_id, detected_name, confidence, source, decision, created_at
                FROM access_logs
                ORDER BY id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            return [dict(r) for r in rows]
