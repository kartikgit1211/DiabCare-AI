"""Inference pipeline for retinal DR screening with calibration, abstention, and Grad-CAM."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    import tensorflow as tf

from ml.retinal.calibrate import apply_temperature_scaling
from ml.retinal.gradcam import generate_gradcam_overlay
from ml.retinal.preprocessing import load_retinal_config, preprocess_fundus_image
from ml.retinal.quality import QualityReport, assess_image_quality


@dataclass
class RetinalPredictionResult:
    """Contract returned by retinal inference for web views and persistence."""

    model_available: bool
    outcome: str  # "graded" | "abstained" | "model_unavailable"
    predicted_grade: int | None
    grade_name: str | None
    probabilities: list[float] | None
    calibrated_confidence: float | None
    abstention_reason: str | None
    quality: QualityReport
    followup_recommendation: str | None
    gradcam_overlay_rgb: np.ndarray | None
    model_version_tag: str
    inference_ms: float


@lru_cache(maxsize=2)
def _load_keras_model_cached(weights_path_str: str) -> tf.keras.Model:
    import tensorflow as tf

    return tf.keras.models.load_model(weights_path_str)


def load_calibration_params(cfg: dict[str, Any]) -> tuple[float, float]:
    """Return (temperature, abstention_threshold) from calibration.json or config defaults."""
    cal_path = Path(cfg["artifacts"]["calibration_path"])
    temp = float(cfg["calibration"]["default_temperature"])
    thresh = float(cfg["calibration"]["abstention_confidence_threshold"])
    if cal_path.exists():
        data = json.loads(cal_path.read_text(encoding="utf-8"))
        temp = float(data.get("temperature", temp))
        thresh = float(data.get("abstention_confidence_threshold", thresh))
    return temp, thresh


def load_metrics_summary(cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Load real evaluated metrics from metrics.json; return None if not present."""
    cfg = cfg or load_retinal_config()
    metrics_path = Path(cfg["artifacts"]["metrics_path"])
    if not metrics_path.exists():
        return None
    return json.loads(metrics_path.read_text(encoding="utf-8"))


def predict_retinal_image(
    source: bytes | str | Path | np.ndarray,
    cfg: dict[str, Any] | None = None,
    weights_path_override: str | Path | None = None,
    model_override: tf.keras.Model | None = None,
) -> RetinalPredictionResult:
    """Run shared preprocessing, quality gate, calibrated DR prediction, and Grad-CAM."""
    t0 = time.perf_counter()
    cfg = cfg or load_retinal_config()

    display_rgb, model_input = preprocess_fundus_image(source, cfg=cfg, validate_fundus=False)
    quality = assess_image_quality(display_rgb, cfg=cfg)

    weights_path = Path(weights_path_override) if weights_path_override else Path(cfg["artifacts"]["weights_path"])

    if model_override is None and not weights_path.exists():
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return RetinalPredictionResult(
            model_available=False,
            outcome="model_unavailable",
            predicted_grade=None,
            grade_name=None,
            probabilities=None,
            calibrated_confidence=None,
            abstention_reason="Trained retinal model weights are not installed yet.",
            quality=quality,
            followup_recommendation=None,
            gradcam_overlay_rgb=None,
            model_version_tag="unavailable",
            inference_ms=elapsed,
        )

    model = model_override or _load_keras_model_cached(str(weights_path.resolve()))
    raw_out = model.predict(np.expand_dims(model_input, axis=0), verbose=0)

    temperature, conf_thresh = load_calibration_params(cfg)
    if raw_out.shape[-1] == 1:
        # Regression head fallback conversion
        val = float(raw_out[0][0])
        grade = int(np.clip(round(val), 0, 4))
        probs_arr = np.full((1, 5), 0.05, dtype=np.float32)
        probs_arr[0, grade] = 0.80
        probs_arr /= np.sum(probs_arr)
    else:
        probs_arr = apply_temperature_scaling(raw_out.astype(np.float64), temperature)

    probs_list = [round(float(p), 6) for p in probs_arr[0]]
    # Ensure exact unit sum after rounding by adjusting largest entry
    diff = round(1.0 - sum(probs_list), 6)
    max_idx = int(np.argmax(probs_arr[0]))
    probs_list[max_idx] = round(probs_list[max_idx] + diff, 6)

    calibrated_conf = float(probs_arr[0][max_idx])
    pred_grade = max_idx

    _, gradcam_overlay = generate_gradcam_overlay(
        model=model,
        model_input=model_input,
        display_rgb_uint8=display_rgb,
        class_index=pred_grade,
    )

    # Abstention rule: quality gate failure OR calibrated confidence below threshold
    if not quality.passed:
        outcome = "abstained"
        abstention_reason = (
            "Unable to grade confidently — please retake the image or see an eye specialist. "
            + " ".join(quality.reasons)
        )
        grade_info = None
    elif calibrated_conf < conf_thresh:
        outcome = "abstained"
        abstention_reason = (
            "Unable to grade confidently — please retake the image or see an eye specialist. "
            f"(Calibrated confidence {calibrated_conf:.0%} is below threshold {conf_thresh:.0%}.)"
        )
        grade_info = None
    else:
        outcome = "graded"
        abstention_reason = None
        grade_info = cfg["grades"][pred_grade]

    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return RetinalPredictionResult(
        model_available=True,
        outcome=outcome,
        predicted_grade=pred_grade if outcome == "graded" else None,
        grade_name=grade_info["name"] if grade_info else None,
        probabilities=probs_list,
        calibrated_confidence=round(calibrated_conf, 4),
        abstention_reason=abstention_reason,
        quality=quality,
        followup_recommendation=grade_info["ico_followup"] if grade_info else None,
        gradcam_overlay_rgb=gradcam_overlay,
        model_version_tag=weights_path.name if weights_path_override or weights_path.exists() else "custom-loaded",
        inference_ms=elapsed,
    )
