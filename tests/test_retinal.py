"""Phase 2 tests: preprocessing, quality gate, Grad-CAM, calibration, uploads, and permissions."""

from io import BytesIO

import cv2
import numpy as np
from PIL import Image

from app.models.retinal import RetinalImage
from app.services.consent import grant_consent
from tests.conftest import create_user, extract_csrf_token, login_via_client


def _make_synthetic_fundus_array(
    size: int = 256,
    brightness_scale: float = 1.0,
    blur_ksize: int = 0,
    fov_radius_ratio: float = 0.44,
    blue_override: bool = False,
) -> np.ndarray:
    """Create a synthetic retinal-like RGB image (for unit tests only; labelled synthetic)."""
    img = np.zeros((size, size, 3), dtype=np.uint8)
    center = (size // 2, size // 2)
    radius = int(size * fov_radius_ratio)

    yy, xx = np.ogrid[:size, :size]
    mask = (xx - center[0]) ** 2 + (yy - center[1]) ** 2 <= radius**2

    if blue_override:
        img[mask] = [30, 80, 200]
    else:
        # Warm orange/red fundus background with optic-disc and vessel-like crisp texture
        img[mask] = [190, 95, 45]
        cv2.circle(img, (int(size * 0.62), center[1]), max(6, size // 18), (245, 200, 120), -1)
        for angle in range(0, 180, 30):
            dx = int(radius * 0.7 * np.cos(np.deg2rad(angle)))
            dy = int(radius * 0.7 * np.sin(np.deg2rad(angle)))
            cv2.line(img, center, (center[0] + dx, center[1] + dy), (110, 25, 15), 2)
        # Re-mask outer border to pure black
        img[~mask] = 0

    if brightness_scale != 1.0:
        img = np.clip(img.astype(np.float32) * brightness_scale, 0, 255).astype(np.uint8)
    if blur_ksize > 1:
        img = cv2.GaussianBlur(img, (blur_ksize, blur_ksize), 0)
    return img


def _encode_png_bytes(rgb: np.ndarray, with_exif: bool = False) -> bytes:
    pil_img = Image.fromarray(rgb, mode="RGB")
    buf = BytesIO()
    if with_exif:
        exif = Image.Exif()
        exif[0x010E] = "Sensitive Patient Name In EXIF"
        pil_img.save(buf, format="PNG", exif=exif.tobytes())
    else:
        pil_img.save(buf, format="PNG")
    return buf.getvalue()


def test_preprocessing_determinism_and_fundus_sanity():
    from ml.retinal.preprocessing import load_retinal_config, preprocess_fundus_image

    cfg = load_retinal_config()
    fundus = _make_synthetic_fundus_array(size=256)
    d1, m1 = preprocess_fundus_image(fundus, cfg=cfg, validate_fundus=True)
    d2, m2 = preprocess_fundus_image(fundus, cfg=cfg, validate_fundus=True)

    assert d1.shape == (224, 224, 3)
    assert d1.dtype == np.uint8
    assert m1.dtype == np.float32
    assert np.array_equal(d1, d2)
    assert np.array_equal(m1, m2)

    # Non-fundus blue rectangle should fail fundus appearance sanity check
    non_fundus = _make_synthetic_fundus_array(size=256, blue_override=True)
    try:
        preprocess_fundus_image(non_fundus, cfg=cfg, validate_fundus=True)
        raised = False
    except ValueError:
        raised = True
    assert raised is True


def test_quality_gate_blur_dark_and_fov():
    from ml.retinal.preprocessing import load_retinal_config
    from ml.retinal.quality import assess_image_quality

    cfg = load_retinal_config()
    good = _make_synthetic_fundus_array(size=256)
    good_q = assess_image_quality(good, cfg)
    assert good_q.passed is True
    assert good_q.quality_score >= 0.5

    blurry = _make_synthetic_fundus_array(size=256, blur_ksize=25)
    blur_q = assess_image_quality(blurry, cfg)
    assert blur_q.passed is False
    assert any("blurry" in r.lower() for r in blur_q.reasons)

    dark = _make_synthetic_fundus_array(size=256, brightness_scale=0.08)
    dark_q = assess_image_quality(dark, cfg)
    assert dark_q.passed is False
    assert any("dark" in r.lower() for r in dark_q.reasons)

    small_fov = _make_synthetic_fundus_array(size=256, fov_radius_ratio=0.18)
    fov_q = assess_image_quality(small_fov, cfg)
    assert fov_q.passed is False


def test_gradcam_shape_and_prediction_contract(tmp_path):
    import tensorflow as tf

    from ml.retinal.gradcam import generate_gradcam_overlay
    from ml.retinal.predict import predict_retinal_image
    from ml.retinal.preprocessing import load_retinal_config
    from ml.retinal.train import build_retinal_model

    cfg = load_retinal_config()
    # Verify Grad-CAM works on the real nested EfficientNetB0 architecture
    eff_model, _ = build_retinal_model(cfg, use_imagenet=False, head_type="softmax")
    good_img = _make_synthetic_fundus_array(size=256)
    display_rgb = cv2.resize(good_img, (224, 224))
    heatmap, overlay = generate_gradcam_overlay(
        eff_model, display_rgb.astype(np.float32), display_rgb, class_index=0
    )
    assert heatmap.shape == (224, 224)
    assert overlay.shape == (224, 224, 3)
    assert overlay.dtype == np.uint8

    # Build a deterministic high-confidence model and a low-confidence model to test contracts
    inp = tf.keras.Input(shape=(224, 224, 3))
    conv = tf.keras.layers.Conv2D(4, 3, activation="relu")(inp)
    pool = tf.keras.layers.GlobalAveragePooling2D()(conv)
    high_out = tf.keras.layers.Dense(
        5,
        activation="softmax",
        kernel_initializer="zeros",
        bias_initializer=tf.keras.initializers.Constant([4.0, 0.0, 0.0, 0.0, 0.0]),
    )(pool)
    high_model = tf.keras.Model(inp, high_out)

    res_graded = predict_retinal_image(good_img, cfg=cfg, model_override=high_model)
    assert res_graded.model_available is True
    assert res_graded.outcome == "graded"
    assert res_graded.predicted_grade == 0
    assert abs(sum(res_graded.probabilities) - 1.0) < 1e-4
    assert res_graded.gradcam_overlay_rgb is not None
    assert res_graded.gradcam_overlay_rgb.shape == (224, 224, 3)

    # Low confidence -> abstained
    low_out = tf.keras.layers.Dense(
        5,
        activation="softmax",
        kernel_initializer="zeros",
        bias_initializer="zeros",  # uniform 0.20 < 0.55 threshold
    )(pool)
    low_model = tf.keras.Model(inp, low_out)
    res_low = predict_retinal_image(good_img, cfg=cfg, model_override=low_model)
    assert res_low.outcome == "abstained"
    assert res_low.predicted_grade is None
    assert "unable to grade confidently" in res_low.abstention_reason.lower()

    # Poor quality image -> abstained even with high-confidence model
    dark_img = _make_synthetic_fundus_array(size=256, brightness_scale=0.05)
    res_dark = predict_retinal_image(dark_img, cfg=cfg, model_override=high_model)
    assert res_dark.outcome == "abstained"

    # Missing weights -> model_unavailable
    res_unavail = predict_retinal_image(
        good_img, cfg=cfg, weights_path_override=tmp_path / "does_not_exist.keras"
    )
    assert res_unavail.model_available is False
    assert res_unavail.outcome == "model_unavailable"


def test_calibration_and_metrics_functions():
    from ml.retinal.calibrate import apply_temperature_scaling, expected_calibration_error
    from ml.retinal.evaluate import compute_suite_metrics

    probs = np.array([[0.8, 0.1, 0.05, 0.03, 0.02], [0.1, 0.1, 0.7, 0.05, 0.05]])
    scaled = apply_temperature_scaling(probs, temperature=1.5)
    assert np.allclose(np.sum(scaled, axis=1), 1.0)
    ece = expected_calibration_error(scaled, np.array([0, 2]))
    assert 0.0 <= ece <= 1.0

    y_true = np.array([0, 1, 2, 3, 4, 0, 2, 4])
    y_pred = np.array([0, 1, 2, 3, 4, 0, 1, 4])
    ref_scores = np.array([0.1, 0.2, 0.8, 0.9, 0.95, 0.05, 0.4, 0.9])
    metrics = compute_suite_metrics(y_true, y_pred, ref_scores, n_bootstrap=25, seed=42)
    assert "accuracy" in metrics
    assert "quadratic_weighted_kappa" in metrics
    assert "referable_dr" in metrics
    assert metrics["bootstrap_ci"]["n_bootstrap"] == 25


def test_retinal_upload_validation_exif_and_permissions(client, app):
    with app.app_context():
        pat_a = create_user("ret_a@example.com", "Pass12345", "patient", "Patient A")
        create_user("ret_b@example.com", "Pass12345", "patient", "Patient B")
        doc = create_user(
            "ret_doc@example.com", "Pass12345", "doctor", "Doc Retinal", approval_status="approved"
        )
        pat_a_id = pat_a.id
        doc_id = doc.id

    login_via_client(client, "ret_a@example.com", "Pass12345")
    up_page = client.get("/patient/retinal/upload")
    assert up_page.status_code == 200
    token = extract_csrf_token(up_page.data)

    # 1. Wrong file type rejected
    bad_ext = client.post(
        "/patient/retinal/upload",
        data={
            "csrf_token": token,
            "eye_side": "left",
            "image": (BytesIO(b"not an image"), "notes.txt"),
        },
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 200
    assert b"Only JPG, PNG, BMP, or WEBP" in bad_ext.data

    # 2. Fake magic bytes / corrupt PNG rejected
    bad_magic = client.post(
        "/patient/retinal/upload",
        data={
            "csrf_token": token,
            "eye_side": "left",
            "image": (BytesIO(b"NOT_A_REAL_PNG_HEADER_12345"), "fake.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Unsupported or invalid image file signature" in bad_magic.data

    # 3. Oversized file rejected
    app.config["RETINAL_MAX_BYTES"] = 50
    png_bytes = _encode_png_bytes(_make_synthetic_fundus_array(size=128), with_exif=True)
    too_big = client.post(
        "/patient/retinal/upload",
        data={
            "csrf_token": token,
            "eye_side": "left",
            "image": (BytesIO(png_bytes), "fundus.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"exceeds maximum allowed size" in too_big.data
    app.config["RETINAL_MAX_BYTES"] = 10 * 1024 * 1024

    # 4. Valid synthetic fundus upload succeeds, strips EXIF, shows Model not available if no weights
    ok_resp = client.post(
        "/patient/retinal/upload",
        data={
            "csrf_token": token,
            "eye_side": "right",
            "captured_on": "2026-12-01",
            "image": (BytesIO(png_bytes), "fundus.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert ok_resp.status_code == 200
    assert b"Model not available" in ok_resp.data

    with app.app_context():
        rec = RetinalImage.query.filter_by(patient_id=pat_a_id).first()
        assert rec is not None
        assert rec.eye_side == "right"
        img_id = rec.id
        # Verify stored file on disk has no EXIF metadata
        from app.services.storage import resolve_private_path

        stored_path = resolve_private_path(rec.storage_path)
        assert "static" not in str(stored_path)
        with Image.open(stored_path) as stored_img:
            assert len(stored_img.getexif()) == 0

    # Patient A can fetch own private image
    assert client.get(f"/patient/retinal/{img_id}/image").status_code == 200

    # Patient B cannot view Patient A's image or result
    logout_tok = extract_csrf_token(client.get("/patient/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": logout_tok})
    login_via_client(client, "ret_b@example.com", "Pass12345")
    assert client.get(f"/patient/retinal/{img_id}").status_code == 404
    assert client.get(f"/patient/retinal/{img_id}/image").status_code == 404

    # Doctor without consent denied (403); doctor with blood_only denied (403); doctor with retinal_only allowed (200)
    logout_tok2 = extract_csrf_token(client.get("/patient/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": logout_tok2})
    login_via_client(client, "ret_doc@example.com", "Pass12345")
    assert client.get(f"/doctor/patients/{pat_a_id}/retinal/{img_id}/image").status_code == 403

    with app.app_context():
        grant_consent(pat_a_id, doc_id, scope="blood_only", duration_days=7)
    assert client.get(f"/doctor/patients/{pat_a_id}/retinal/{img_id}/image").status_code == 403

    with app.app_context():
        grant_consent(pat_a_id, doc_id, scope="retinal_only", duration_days=7)
    assert client.get(f"/doctor/patients/{pat_a_id}/retinal/{img_id}/image").status_code == 200
