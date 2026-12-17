"""Shared fundus image validation, preprocessing, and training-only augmentation."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml
from PIL import Image, ImageOps

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"

# Magic-byte prefixes for allowed image types
_MAGIC_SIGNATURES = (
    b"\xff\xd8\xff",       # JPEG
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"BM",                 # BMP
    b"RIFF",               # WEBP container (checked with WEBP tag below)
)


def load_retinal_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load retinal pipeline YAML configuration."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def validate_image_magic_bytes(raw_bytes: bytes) -> None:
    """Verify file starts with a supported image header (JPEG, PNG, BMP, or WEBP)."""
    if len(raw_bytes) < 12:
        raise ValueError("File is too small to be a valid image.")
    if raw_bytes.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        return
    if any(raw_bytes.startswith(sig) for sig in _MAGIC_SIGNATURES[:3]):
        return
    raise ValueError("Unsupported or invalid image file signature.")


def strip_exif_and_decode(raw_bytes: bytes) -> np.ndarray:
    """Decode raw image bytes to an RGB uint8 array with EXIF orientation applied and metadata stripped."""
    validate_image_magic_bytes(raw_bytes)
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(BytesIO(raw_bytes)) as img:
            oriented = ImageOps.exif_transpose(img).convert("RGB")
            return np.asarray(oriented, dtype=np.uint8)
    except Exception as exc:
        raise ValueError(f"Could not decode image: {exc}") from exc


def encode_stripped_png(rgb_image: np.ndarray) -> bytes:
    """Re-encode an RGB array as clean PNG bytes without EXIF metadata."""
    buf = BytesIO()
    Image.fromarray(rgb_image, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def decode_image_source(source: bytes | str | Path | np.ndarray) -> np.ndarray:
    """Decode bytes, file path, or RGB numpy array into a contiguous uint8 RGB array."""
    if isinstance(source, np.ndarray):
        if source.ndim != 3 or source.shape[2] != 3:
            raise ValueError("Expected an RGB image array with shape (H, W, 3).")
        return source.astype(np.uint8, copy=False)
    if isinstance(source, (str, Path)):
        raw = Path(source).read_bytes()
        return strip_exif_and_decode(raw)
    if isinstance(source, (bytes, bytearray)):
        return strip_exif_and_decode(bytes(source))
    raise TypeError("Unsupported image source type.")


def check_fundus_appearance(
    rgb_image: np.ndarray, cfg: dict[str, Any] | None = None
) -> tuple[bool, str | None]:
    """Sanity-check that an image resembles a retinal fundus photograph."""
    cfg = cfg or load_retinal_config()
    img_cfg = cfg["image"]

    if rgb_image.shape[0] < 64 or rgb_image.shape[1] < 64:
        return False, "Image resolution is too small for retinal screening."

    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)
    fg_mask = gray > int(img_cfg["black_border_threshold"])
    fg_fraction = float(np.mean(fg_mask))
    if fg_fraction < 0.20:
        return False, "Image appears mostly blank or black; no retinal field detected."

    fg_pixels = rgb_image[fg_mask]
    mean_r = float(np.mean(fg_pixels[:, 0]))
    mean_g = float(np.mean(fg_pixels[:, 1]))
    mean_b = float(np.mean(fg_pixels[:, 2]))

    # Fundus photos have warm red/orange tones (red exceeds blue, with visible luminance)
    min_ratio = float(img_cfg.get("min_fundus_red_ratio", 0.90))
    if mean_r < 25.0 or (mean_r / max(mean_b, 1.0)) < min_ratio or mean_r < mean_g * 0.75:
        return (
            False,
            "Image color profile does not match a typical retinal fundus photograph.",
        )

    return True, None


def crop_black_borders(rgb_image: np.ndarray, tol: int = 10) -> np.ndarray:
    """Crop outer black margins surrounding the circular retinal field of view."""
    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)
    mask = gray > tol
    if not np.any(mask):
        return rgb_image
    coords = np.argwhere(mask)
    y0, x0 = coords.min(axis=0)
    y1, x1 = coords.max(axis=0) + 1
    return rgb_image[y0:y1, x0:x1]


def apply_clahe_lab(
    rgb_image: np.ndarray,
    clip_limit: float = 2.0,
    tile_grid: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """Apply CLAHE on the LAB lightness channel to enhance microvascular contrast."""
    lab = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=float(clip_limit), tileGridSize=tuple(tile_grid))
    l_enhanced = clahe.apply(l_chan)
    merged = cv2.merge((l_enhanced, a_chan, b_chan))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2RGB)


def apply_local_color_normalization(rgb_image: np.ndarray, sigma_ratio: float = 0.05) -> np.ndarray:
    """Apply Graham (2015 Kaggle DR) local average subtraction to reduce lighting variation."""
    sigma = max(rgb_image.shape[0], rgb_image.shape[1]) * sigma_ratio
    blurred = cv2.GaussianBlur(rgb_image, (0, 0), sigmaX=sigma)
    normalized = cv2.addWeighted(rgb_image, 4.0, blurred, -4.0, 128.0)
    return np.clip(normalized, 0, 255).astype(np.uint8)


def preprocess_fundus_image(
    source: bytes | str | Path | np.ndarray,
    cfg: dict[str, Any] | None = None,
    validate_fundus: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Deterministic preprocessing shared by training and inference.

    Returns:
        display_rgb: uint8 RGB array (H, W, 3) after cropping, resizing, and enhancement.
        model_input: float32 array (H, W, 3) scaled in [0, 255] for EfficientNetB0.
    """
    cfg = cfg or load_retinal_config()
    img_cfg = cfg["image"]
    target_size = int(img_cfg["input_size"])

    rgb = decode_image_source(source)
    if validate_fundus:
        ok, reason = check_fundus_appearance(rgb, cfg)
        if not ok:
            raise ValueError(reason or "Image failed fundus sanity check.")

    cropped = crop_black_borders(rgb, tol=int(img_cfg["black_border_threshold"]))
    interp = cv2.INTER_AREA if min(cropped.shape[:2]) >= target_size else cv2.INTER_CUBIC
    resized = cv2.resize(cropped, (target_size, target_size), interpolation=interp)

    if img_cfg.get("clahe_enabled", True):
        tile = tuple(img_cfg.get("clahe_tile_grid", [8, 8]))
        resized = apply_clahe_lab(
            resized,
            clip_limit=float(img_cfg.get("clahe_clip_limit", 2.0)),
            tile_grid=(int(tile[0]), int(tile[1])),
        )

    if img_cfg.get("local_color_norm", False):
        resized = apply_local_color_normalization(resized)

    display_rgb = np.ascontiguousarray(resized, dtype=np.uint8)
    model_input = display_rgb.astype(np.float32)
    return display_rgb, model_input


def build_train_augmentation():
    """Return training-only Keras augmentation layers that preserve clinical DR semantics."""
    import tensorflow as tf

    return tf.keras.Sequential(
        [
            tf.keras.layers.RandomFlip("horizontal_and_vertical"),
            tf.keras.layers.RandomRotation(0.08),
            tf.keras.layers.RandomZoom(0.10),
            tf.keras.layers.RandomContrast(0.10),
        ],
        name="retinal_train_augmentation",
    )
