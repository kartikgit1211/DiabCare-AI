"""Retinal image quality gate: blur, exposure, and field-of-view checks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from ml.retinal.preprocessing import check_fundus_appearance, load_retinal_config


@dataclass(frozen=True)
class QualityReport:
    """Structured output from the retinal image quality gate."""

    passed: bool
    quality_score: float
    laplacian_var: float
    mean_brightness: float
    fov_coverage: float
    reasons: list[str]


def assess_image_quality(
    rgb_image: np.ndarray, cfg: dict[str, Any] | None = None
) -> QualityReport:
    """Evaluate focus blur, exposure, and field-of-view coverage against config thresholds."""
    cfg = cfg or load_retinal_config()
    q_cfg = cfg["quality_gate"]
    border_tol = int(cfg["image"]["black_border_threshold"])

    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)
    fg_mask = gray > border_tol
    fov_coverage = float(np.mean(fg_mask))

    if np.any(fg_mask):
        fg_gray = gray[fg_mask]
        mean_brightness = float(np.mean(fg_gray))
        # Compute Laplacian variance across full image masked to foreground region
        lap = cv2.Laplacian(gray, cv2.CV_64F)
        laplacian_var = float(np.var(lap[fg_mask]))
    else:
        mean_brightness = 0.0
        laplacian_var = 0.0

    reasons: list[str] = []

    is_fundus, fundus_reason = check_fundus_appearance(rgb_image, cfg)
    if not is_fundus and fundus_reason:
        reasons.append(fundus_reason)

    min_lap = float(q_cfg["min_laplacian_var"])
    min_bright = float(q_cfg["min_mean_brightness"])
    max_bright = float(q_cfg["max_mean_brightness"])
    min_fov = float(q_cfg["min_fov_coverage"])

    if fov_coverage < min_fov:
        reasons.append("Insufficient retinal field of view.")
    if laplacian_var < min_lap:
        reasons.append("Image is too blurry for reliable grading.")
    if mean_brightness < min_bright:
        reasons.append("Image is too dark (underexposed).")
    elif mean_brightness > max_bright:
        reasons.append("Image is too bright (overexposed).")

    # Smooth normalized sub-scores in [0, 1]
    blur_score = min(1.0, laplacian_var / max(min_lap * 2.5, 1.0))
    fov_score = min(1.0, fov_coverage / max(min_fov * 1.5, 0.01))
    if mean_brightness < min_bright:
        exposure_score = max(0.0, mean_brightness / max(min_bright, 1.0))
    elif mean_brightness > max_bright:
        exposure_score = max(0.0, (255.0 - mean_brightness) / max(255.0 - max_bright, 1.0))
    else:
        exposure_score = 1.0

    composite = round(0.45 * blur_score + 0.35 * exposure_score + 0.20 * fov_score, 4)
    if composite < float(q_cfg["min_overall_score"]) and not reasons:
        reasons.append("Overall image quality score below minimum threshold.")

    passed = len(reasons) == 0
    return QualityReport(
        passed=passed,
        quality_score=composite,
        laplacian_var=round(laplacian_var, 2),
        mean_brightness=round(mean_brightness, 2),
        fov_coverage=round(fov_coverage, 4),
        reasons=reasons,
    )
