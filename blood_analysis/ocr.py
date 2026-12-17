"""OpenCV preprocessing and Tesseract OCR retaining word bounding boxes and confidences."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass

import cv2
import numpy as np
import pytesseract
from pytesseract import Output


@dataclass
class OcrWord:
    """Single recognized OCR token with box coordinates and confidence."""

    text: str
    left: int
    top: int
    width: int
    height: int
    confidence: float
    line_num: int


@dataclass
class OcrPageResult:
    """OCR output for one preprocessed image/page."""

    ocr_available: bool
    words: list[OcrWord]
    lines: list[dict]
    mean_confidence: float
    message: str | None = None


def configure_tesseract() -> str | None:
    """Resolve Tesseract executable path from TESSERACT_CMD env or PATH."""
    env_cmd = os.environ.get("TESSERACT_CMD")
    if env_cmd and os.path.exists(env_cmd):
        pytesseract.pytesseract.tesseract_cmd = env_cmd
        return env_cmd
    found = shutil.which("tesseract")
    if found:
        pytesseract.pytesseract.tesseract_cmd = found
        return found
    for candidate in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ):
        if os.path.exists(candidate):
            pytesseract.pytesseract.tesseract_cmd = candidate
            return candidate
    return None


def preprocess_for_ocr(rgb_image: np.ndarray) -> np.ndarray:
    """Apply grayscale conversion, deskew, denoising, and adaptive thresholding."""
    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)

    # Denoise lightly before thresholding
    denoised = cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21)

    # Deskew small rotational tilt using foreground text pixels
    thresh_inv = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coords = np.column_stack(np.where(thresh_inv > 0))
    if len(coords) > 50:
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if 0.3 < abs(angle) < 15.0:
            h, w = denoised.shape[:2]
            mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
            denoised = cv2.warpAffine(
                denoised, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
            )

    binary = cv2.adaptiveThreshold(
        denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )
    return binary


def run_ocr_with_boxes(rgb_image: np.ndarray) -> OcrPageResult:
    """Run Tesseract image_to_data on preprocessed image, keeping word boxes and confidences."""
    if configure_tesseract() is None:
        return OcrPageResult(
            ocr_available=False,
            words=[],
            lines=[],
            mean_confidence=0.0,
            message="Tesseract OCR binary is not installed on this host; enter or verify values manually.",
        )

    processed = preprocess_for_ocr(rgb_image)
    data = pytesseract.image_to_data(processed, output_type=Output.DICT)

    words: list[OcrWord] = []
    line_groups: dict[tuple[int, int, int], list[OcrWord]] = {}

    n = len(data["text"])
    for i in range(n):
        txt = (data["text"][i] or "").strip()
        if not txt:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue

        line_key = (
            int(data["block_num"][i]),
            int(data["par_num"][i]),
            int(data["line_num"][i]),
        )
        word = OcrWord(
            text=txt,
            left=int(data["left"][i]),
            top=int(data["top"][i]),
            width=int(data["width"][i]),
            height=int(data["height"][i]),
            confidence=round(conf, 2),
            line_num=int(data["line_num"][i]),
        )
        words.append(word)
        line_groups.setdefault(line_key, []).append(word)

    lines: list[dict] = []
    for key in sorted(line_groups.keys()):
        grp = sorted(line_groups[key], key=lambda w: w.left)
        x0 = min(w.left for w in grp)
        y0 = min(w.top for w in grp)
        x1 = max(w.left + w.width for w in grp)
        y1 = max(w.top + w.height for w in grp)
        mean_c = sum(w.confidence for w in grp) / len(grp)
        lines.append(
            {
                "text": " ".join(w.text for w in grp),
                "bbox": (x0, y0, x1 - x0, y1 - y0),
                "confidence": round(mean_c, 2),
            }
        )

    overall_conf = round(sum(w.confidence for w in words) / len(words), 2) if words else 0.0
    return OcrPageResult(
        ocr_available=True,
        words=words,
        lines=lines,
        mean_confidence=overall_conf,
    )


def crop_region_png(rgb_image: np.ndarray, bbox: tuple[int, int, int, int], pad: int = 16) -> bytes:
    """Crop a padded bounding-box region from rgb_image as PNG bytes for user verification."""
    h, w = rgb_image.shape[:2]
    x, y, bw, bh = bbox
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(w, x + bw + pad)
    y1 = min(h, y + bh + pad)
    crop = rgb_image[y0:y1, x0:x1]
    ok, buf = cv2.imencode(".png", cv2.cvtColor(crop, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError("Failed to encode verification crop.")
    return buf.tobytes()
