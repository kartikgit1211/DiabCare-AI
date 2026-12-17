"""Service layer bridging Flask retinal uploads, ML inference, and persistence."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models.retinal import ModelVersion, RetinalImage, RetinalPrediction
from app.services.audit import log_event
from app.services.storage import save_private_bytes
from ml.retinal.predict import load_metrics_summary, predict_retinal_image
from ml.retinal.preprocessing import (
    encode_stripped_png,
    load_retinal_config,
    strip_exif_and_decode,
)

ALLOWED_RETINAL_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def _get_or_create_model_version(version_tag: str, cfg: dict[str, Any]) -> ModelVersion:
    mv = ModelVersion.query.filter_by(version_tag=version_tag).first()
    metrics = load_metrics_summary(cfg)
    metrics_str = json.dumps(metrics) if metrics else None

    if mv is None:
        mv = ModelVersion(
            name=cfg["model"]["backbone"],
            version_tag=version_tag,
            backbone=cfg["model"]["backbone"],
            input_size=int(cfg["image"]["input_size"]),
            metrics_json=metrics_str,
            is_active=True,
        )
        db.session.add(mv)
        db.session.flush()
    elif metrics_str and mv.metrics_json != metrics_str:
        mv.metrics_json = metrics_str
    return mv


def process_retinal_upload(
    patient_id: int,
    file_storage: FileStorage,
    eye_side: str,
    captured_on: date | None = None,
    max_bytes: int = 10 * 1024 * 1024,
    weights_path_override: str | Path | None = None,
    model_override: Any = None,
) -> RetinalImage:
    """Validate, strip EXIF, store privately, run DR inference, and persist results."""
    orig_name = secure_filename(file_storage.filename or "retinal_upload.png") or "retinal_upload.png"
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_RETINAL_EXTENSIONS:
        raise ValueError("Unsupported file extension. Please upload a JPG, PNG, BMP, or WEBP image.")

    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Image exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.")

    # Decode with Pillow + validate magic bytes; strips all EXIF metadata
    rgb_array = strip_exif_and_decode(raw_bytes)
    clean_png_bytes = encode_stripped_png(rgb_array)
    storage_rel_path, sha256_hex = save_private_bytes(clean_png_bytes, "retinal", "png")

    cfg = load_retinal_config()
    pred_result = predict_retinal_image(
        rgb_array,
        cfg=cfg,
        weights_path_override=weights_path_override,
        model_override=model_override,
    )

    gradcam_rel_path = None
    if pred_result.gradcam_overlay_rgb is not None:
        gradcam_png = encode_stripped_png(pred_result.gradcam_overlay_rgb)
        gradcam_rel_path, _ = save_private_bytes(gradcam_png, "gradcam", "png")

    mv = _get_or_create_model_version(pred_result.model_version_tag, cfg)

    retinal_img = RetinalImage(
        patient_id=patient_id,
        eye_side=eye_side,
        captured_on=captured_on,
        original_filename=orig_name[:255],
        storage_path=storage_rel_path,
        sha256=sha256_hex,
        quality_score=pred_result.quality.quality_score,
        quality_passed=pred_result.quality.passed,
        quality_reasons_json=json.dumps(pred_result.quality.reasons),
    )
    db.session.add(retinal_img)
    db.session.flush()

    prediction = RetinalPrediction(
        retinal_image_id=retinal_img.id,
        model_version_id=mv.id,
        outcome=pred_result.outcome,
        predicted_grade=pred_result.predicted_grade,
        grade_name=pred_result.grade_name,
        probabilities_json=(
            json.dumps(pred_result.probabilities) if pred_result.probabilities is not None else None
        ),
        calibrated_confidence=pred_result.calibrated_confidence,
        abstention_reason=pred_result.abstention_reason,
        followup_recommendation=pred_result.followup_recommendation,
        gradcam_path=gradcam_rel_path,
        inference_ms=pred_result.inference_ms,
    )
    db.session.add(prediction)

    log_event(
        action="retinal.uploaded",
        resource_type="retinal_image",
        resource_id=retinal_img.id,
        details={"eye_side": eye_side, "outcome": pred_result.outcome},
        commit=False,
    )
    db.session.commit()
    return retinal_img
