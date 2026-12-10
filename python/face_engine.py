"""OpenCV YuNet (face detection) + SFace (face recognition) inference engine."""

from __future__ import annotations

import base64
import math
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from config import MAX_UPLOAD_EDGE_PX
from db import GalleryEntry


AVERAGE_EYE_DISTANCE_M = 0.063


@dataclass(frozen=True)
class DetectionMatch:
    name: str
    user_id: int | None
    role: str | None
    ble_mac: str | None
    confidence: float
    det_score: float
    box: tuple[int, int, int, int]
    granted: bool
    estimated_distance_m: float | None = None


class FaceEngine:
    """Thread-safe wrapper around OpenCV FaceDetectorYN and FaceRecognizerSF."""

    def __init__(self, yunet_path: Path, sface_path: Path):
        if not yunet_path.exists():
            raise FileNotFoundError(f"YuNet model not found: {yunet_path}")
        if not sface_path.exists():
            raise FileNotFoundError(f"SFace model not found: {sface_path}")

        cv2.setNumThreads(2)
        self._lock = threading.Lock()
        self._detector = cv2.FaceDetectorYN.create(
            model=str(yunet_path),
            config="",
            input_size=(320, 320),
            score_threshold=0.82,
            nms_threshold=0.3,
            top_k=5000,
            backend_id=cv2.dnn.DNN_BACKEND_OPENCV,
            target_id=cv2.dnn.DNN_TARGET_CPU,
        )
        self._recognizer = cv2.FaceRecognizerSF.create(
            model=str(sface_path),
            config="",
            backend_id=cv2.dnn.DNN_BACKEND_OPENCV,
            target_id=cv2.dnn.DNN_TARGET_CPU,
        )

    @staticmethod
    def decode_base64_image(data: str) -> np.ndarray:
        if not isinstance(data, str):
            raise ValueError("Image data must be a base64 string.")
        raw = data.strip()
        if "," in raw and raw.lower().startswith("data:"):
            raw = raw.split(",", 1)[1].strip()
        if not raw:
            raise ValueError("Image data is empty.")
        img_bytes = base64.b64decode(raw, validate=True)
        if not img_bytes:
            raise ValueError("Image data is empty.")
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        if arr.size == 0:
            raise ValueError("Image data is empty.")
        try:
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except cv2.error as exc:
            raise ValueError("Could not decode image data.") from exc
        if frame is None or frame.size == 0:
            raise ValueError("Could not decode image data.")
        return frame

    @staticmethod
    def _resize_if_needed(image_bgr: np.ndarray, max_edge: int = MAX_UPLOAD_EDGE_PX) -> np.ndarray:
        h, w = image_bgr.shape[:2]
        longest = max(h, w)
        if longest <= max_edge:
            return image_bgr
        scale = max_edge / float(longest)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        return cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)

    @staticmethod
    def encode_jpeg(image_bgr: np.ndarray, quality: int = 80) -> bytes:
        ok, buf = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            raise RuntimeError("Failed to encode JPEG image.")
        return buf.tobytes()

    def _extract_single_face(self, image_bgr: np.ndarray) -> tuple[np.ndarray, dict, np.ndarray, tuple[int, int, int, int]]:
        """Detect one face and return (embedding, meta, resized_img, box)."""
        img = self._resize_if_needed(image_bgr)
        h, w = img.shape[:2]
        with self._lock:
            self._detector.setInputSize((w, h))
            _, faces = self._detector.detect(img)
            if faces is None or len(faces) == 0:
                raise ValueError("No face detected. Ensure good lighting and face the camera.")
            if len(faces) > 1:
                raise ValueError(f"Detected {len(faces)} faces. Enrollment requires exactly one face in frame.")

            face = faces[0]
            det_score = float(face[-1])
            aligned = self._recognizer.alignCrop(img, face)
            feature = self._recognizer.feature(aligned)

        box = tuple(int(v) for v in face[:4])
        meta = {"det_score": round(det_score, 4), "box": list(box), "image_size": [w, h]}
        return np.asarray(feature, dtype=np.float32).reshape(1, -1), meta, img, box

    def extract_single_face_embedding(self, image_bgr: np.ndarray) -> tuple[np.ndarray, dict]:
        """Detect a single clear face in an enrollment photo and extract its 128-D feature."""
        embedding, meta, _, _ = self._extract_single_face(image_bgr)
        return embedding, meta

    def extract_single_face_with_thumbnail(
        self,
        image_bgr: np.ndarray,
        thumb_size: int = 240,
    ) -> tuple[np.ndarray, dict, bytes]:
        """Extract single-face 128-D feature plus a cropped JPEG portrait thumbnail."""
        embedding, meta, img, box = self._extract_single_face(image_bgr)
        thumb_jpeg = self.encode_face_thumbnail(img, box, size=thumb_size)
        return embedding, meta, thumb_jpeg

    @classmethod
    def encode_face_thumbnail(
        cls,
        image_bgr: np.ndarray,
        box: tuple[int, int, int, int],
        size: int = 240,
    ) -> bytes:
        """Crop padded portrait around detected face box and encode as compact JPEG."""
        img_h, img_w = image_bgr.shape[:2]
        x, y, bw, bh = box
        pad_x = int(bw * 0.35)
        pad_top = int(bh * 0.45)
        pad_bot = int(bh * 0.35)
        x1 = max(0, x - pad_x)
        y1 = max(0, y - pad_top)
        x2 = min(img_w, x + bw + pad_x)
        y2 = min(img_h, y + bh + pad_bot)
        crop = image_bgr[y1:y2, x1:x2] if (x2 > x1 and y2 > y1) else image_bgr
        thumb = cls._resize_if_needed(crop, max_edge=size)
        return cls.encode_jpeg(thumb, quality=82)

    @staticmethod
    def estimate_face_distance_m(
        face: np.ndarray,
        inv_scale_x: float,
        inv_scale_y: float,
        orig_width: int,
        focal_px: float = 0.0,
    ) -> float | None:
        """Estimate person-to-camera distance (m) from YuNet eye landmarks via pinhole geometry."""
        if face is None or len(face) < 8:
            return None
        rx, ry = float(face[4]) * inv_scale_x, float(face[5]) * inv_scale_y
        lx, ly = float(face[6]) * inv_scale_x, float(face[7]) * inv_scale_y
        eye_px = math.hypot(rx - lx, ry - ly)
        if eye_px < 4.0:
            return None
        eff_focal = float(focal_px) if focal_px > 0.0 else float(orig_width) * 0.866
        dist_m = (AVERAGE_EYE_DISTANCE_M * eff_focal) / eye_px
        return round(max(0.15, min(12.0, dist_m)), 2)

    def _match_gallery(
        self,
        live_feature: np.ndarray,
        gallery: list[GalleryEntry],
    ) -> tuple[float, GalleryEntry | None]:
        """Match a live SFace descriptor against valid gallery entries of matching shape."""
        best_score = -1.0
        best_entry: GalleryEntry | None = None
        for entry in gallery:
            vec = entry.embedding
            if vec.ndim != 2 or vec.shape != live_feature.shape or not np.all(np.isfinite(vec)):
                continue
            try:
                score = float(
                    self._recognizer.match(
                        live_feature,
                        vec,
                        cv2.FaceRecognizerSF_FR_COSINE,
                    )
                )
            except cv2.error:
                continue
            if math.isfinite(score) and score > best_score:
                best_score = score
                best_entry = entry
        return best_score, best_entry

    def recognize_frame(
        self,
        frame_bgr: np.ndarray,
        gallery: list[GalleryEntry],
        similarity_threshold: float,
        annotate: bool = True,
        max_edge: int = 720,
        focal_px: float = 0.0,
    ) -> tuple[list[DetectionMatch], np.ndarray]:
        """Detect faces in a frame, match them against enrolled gallery embeddings, and optionally draw overlays."""
        if frame_bgr is None or frame_bgr.size == 0:
            return [], frame_bgr
        orig_h, orig_w = frame_bgr.shape[:2]
        img = self._resize_if_needed(frame_bgr, max_edge=max_edge)
        h, w = img.shape[:2]
        inv_scale_x = orig_w / float(w)
        inv_scale_y = orig_h / float(h)
        matches: list[DetectionMatch] = []

        with self._lock:
            self._detector.setInputSize((w, h))
            _, faces = self._detector.detect(img)
            if faces is None or len(faces) == 0:
                output_img = frame_bgr.copy() if annotate else frame_bgr
                return matches, output_img

            for face in faces:
                box = (
                    int(round(face[0] * inv_scale_x)),
                    int(round(face[1] * inv_scale_y)),
                    int(round(face[2] * inv_scale_x)),
                    int(round(face[3] * inv_scale_y)),
                )
                det_score = float(face[-1])
                est_dist_m = self.estimate_face_distance_m(
                    face,
                    inv_scale_x=inv_scale_x,
                    inv_scale_y=inv_scale_y,
                    orig_width=orig_w,
                    focal_px=focal_px,
                )
                aligned = self._recognizer.alignCrop(img, face)
                live_feature = self._recognizer.feature(aligned)
                best_score, best_entry = self._match_gallery(live_feature, gallery)

                granted = best_entry is not None and best_score >= similarity_threshold
                if granted and best_entry is not None:
                    match = DetectionMatch(
                        name=best_entry.name,
                        user_id=best_entry.user_id,
                        role=best_entry.role,
                        ble_mac=best_entry.ble_mac,
                        confidence=max(0.0, best_score),
                        det_score=det_score,
                        box=box,
                        granted=True,
                        estimated_distance_m=est_dist_m,
                    )
                else:
                    match = DetectionMatch(
                        name="Unknown",
                        user_id=None,
                        role=None,
                        ble_mac=None,
                        confidence=max(0.0, best_score),
                        det_score=det_score,
                        box=box,
                        granted=False,
                        estimated_distance_m=est_dist_m,
                    )
                matches.append(match)

        output_img = self.draw_matches(frame_bgr, matches) if annotate else frame_bgr
        return matches, output_img

    @classmethod
    def draw_matches(cls, frame_bgr: np.ndarray, matches: list[DetectionMatch]) -> np.ndarray:
        """Return a copy of frame_bgr annotated with face bounding boxes and labels."""
        output_img = frame_bgr.copy()
        for match in matches:
            cls._draw_overlay(output_img, match)
        return output_img

    @staticmethod
    def _draw_overlay(img: np.ndarray, match: DetectionMatch) -> None:
        x, y, bw, bh = match.box
        color = (46, 204, 113) if match.granted else (60, 76, 231)
        dist_suffix = f" ~{match.estimated_distance_m:.1f}m" if match.estimated_distance_m is not None else ""
        label = (
            f"{match.name} ({match.confidence:.2f}){dist_suffix}"
            if match.granted
            else f"Unknown ({match.confidence:.2f}){dist_suffix}"
        )
        cv2.rectangle(img, (x, y), (x + bw, y + bh), color, 2)
        text_y = max(20, y - 8)
        cv2.putText(img, label, (x, text_y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)
