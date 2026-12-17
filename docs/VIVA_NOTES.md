# Viva Examination Notes — Phase 1 (Foundation)

1. **Q: Why did you use Flask's application factory pattern (`create_app`) instead of a single global `app` object?**  
   **A:** `create_app(config_name)` in `app/__init__.py` binds extensions cleanly to different configurations (`development`, `testing`, `production`), avoids circular imports between blueprints and models, and lets `pytest` spin up isolated app instances with separate SQLite test databases.

2. **Q: How are user passwords stored, and can an administrator recover a forgotten password?**  
   **A:** Passwords are never stored in plaintext; `User.set_password()` in `app/models/user.py` hashes them with `scrypt` (`werkzeug.security.generate_password_hash(..., method="scrypt")`). Because hashing is one-way, nobody—including admins—can read or recover the original password.

3. **Q: How do you prevent brute-force login attempts?**  
   **A:** Two layers protect `POST /auth/login` in `app/auth/routes.py`: `Flask-Limiter` throttles requests to `10 per minute` per IP (`429`), and the `User` model tracks `failed_login_attempts`, locking the account for `15` minutes (`423`) after `5` consecutive wrong passwords.

4. **Q: How does the system verify that someone registering as a doctor is actually a doctor?**  
   **A:** It does not perform automated medical council verification. `DoctorProfile.approval_status` defaults to `"pending"`, login is blocked until an admin manually reviews the submitted registration number/council and approves it, and the UI explicitly states `"Approved by admin"`.

5. **Q: How is patient privacy enforced against doctors who are already approved by an admin?**  
   **A:** Approval only lets a doctor log into the doctor portal. Viewing a specific patient's route (`/doctor/patients/<patient_id>`) is guarded by `@consent_required` in `app/services/decorators.py`, which calls `has_active_consent()` to verify an unrevoked, unexpired `PatientConsent` record (`403` otherwise).

6. **Q: What happens when a patient revokes consent?**  
   **A:** `revoke_consent()` in `app/services/consent.py` sets `status = "revoked"` and `revoked_at = utcnow()` and logs `consent.revoked`. Any subsequent request from that doctor immediately fails `has_active_consent()` and receives HTTP `403`.

7. **Q: Can an administrator read a patient's medical records?**  
   **A:** No. By design, `@role_required("admin")` only grants access to account management (`/admin/dashboard` with aggregate counts and doctor approval rows) and `/admin/audit-logs`. Patient and doctor clinical routes reject the `"admin"` role with `403`.

8. **Q: How does CSRF protection work on state-changing requests?**  
   **A:** `CSRFProtect` (`app/extensions.py`) enforces a valid CSRF token tied to the user's session on every `POST` form (login, registration, logout, consent grant/revoke, doctor approval/rejection). Missing or invalid tokens return HTTP `400`.

9. **Q: What security attributes are set on the session cookie, and how does idle timeout work?**  
   **A:** `config.py` sets `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, and `SESSION_COOKIE_SECURE = True` in production. In addition, `enforce_idle_timeout()` in `app/__init__.py` checks `session["last_activity_ts"]` on every request and logs out users idle longer than `PERMANENT_SESSION_LIFETIME` (default `30` minutes).

10. **Q: What gets recorded in `audit_logs`, and how do you avoid leaking secrets in logs?**  
    **A:** `log_event()` in `app/services/audit.py` records `actor_user_id`, `actor_role`, `action`, `resource_type`, `resource_id`, `ip_address`, and `created_at` for logins, lockouts, registrations, approvals, consent changes, record views, and access denials. `_sanitize_details()` redacts keys like `password`, `token`, and `secret` before JSON serialization.

---

# Viva Examination Notes — Phase 2 (Retinal DR Detection)

1. **Q: How do you prevent data leakage when splitting APTOS 2019 into train, validation, and test sets?**  
   **A:** `scripts/prepare_data.py` computes perceptual hashes (`imagehash.phash`) for all images and removes near-duplicates within Hamming distance `<= 4` before running `train_test_split(..., stratify=...)` with fixed seed `42`.

2. **Q: Why do you evaluate on IDRiD separately without retraining on it?**  
   **A:** `evaluate.py` supports `--external-csv` (IDRiD Disease Grading) with zero fine-tuning to measure out-of-domain generalization across different camera optics (e.g., Kowa VX-10 alpha), patient populations, and grading protocols.

3. **Q: Why is `preprocess_fundus_image()` shared between `train.py` and `predict.py`?**  
   **A:** Using one shared function guarantees identical border cropping, interpolation, and LAB CLAHE parameters during training and production inference, eliminating training-serving skew.

4. **Q: What checks does the retinal image quality gate perform, and where are the thresholds defined?**  
   **A:** `assess_image_quality()` in `ml/retinal/quality.py` checks Laplacian blur variance (`min_laplacian_var`), foreground brightness (`min_mean_brightness` / `max_mean_brightness`), field-of-view coverage (`min_fov_coverage`), and fundus color profile—all loaded from `ml/retinal/config.yaml`.

5. **Q: Why do you use two-stage training (Stage A frozen, Stage B partial unfreeze) for EfficientNetB0?**  
   **A:** Stage A trains the randomly initialized classification head (`lr=1e-3`) without corrupting pretrained ImageNet filters; Stage B unfreezes the top `30` layers at a much lower learning rate (`3e-5`) while keeping `BatchNormalization` layers frozen for stability.

6. **Q: How do you handle severe class imbalance in diabetic retinopathy datasets?**  
   **A:** `train.py` computes balanced per-class weights (`sklearn.utils.class_weight.compute_class_weight("balanced", ...)`) for the 5-class softmax objective and monitors validation loss/QWK with early stopping.

7. **Q: What is Quadratic Weighted Kappa (QWK), and why is it reported alongside accuracy and Referable DR AUC?**  
   **A:** Because DR grades `0`–`4` are ordinal, accuracy treats a Grade 0 vs 4 error the same as Grade 1 vs 2, whereas QWK penalizes errors quadratically by grade distance. Referable DR (`grade >= 2`) sensitivity, specificity, and AUC directly measure clinical screening triage performance, accompanied by 95% bootstrap confidence intervals.

8. **Q: How does temperature scaling calibration work, and when does the model abstain?**  
   **A:** `calibrate.py` fits a scalar temperature `T` on validation predictions by minimizing negative log-likelihood in log-probability space (`apply_temperature_scaling`) and computes Expected Calibration Error (ECE). `predict.py` abstains if the quality gate fails OR calibrated confidence is below the validation-tuned threshold.

9. **Q: What does Grad-CAM show, and what is its key limitation?**  
   **A:** `generate_gradcam_overlay()` in `ml/retinal/gradcam.py` uses `tf.GradientTape` on the last convolutional layer of EfficientNetB0 to highlight regions most influential to the predicted class. As stated in the UI, it is a coarse attention aid—NOT pixel-accurate lesion segmentation or detection.

10. **Q: How are uploaded patient retinal images secured against metadata leaks and unauthorized access?**  
    **A:** `process_retinal_upload()` validates file extensions and magic bytes, strips all EXIF metadata by decoding and re-encoding clean PNGs, stores files under random UUID names inside `instance/uploads/` (outside `static/`), and serves them only through `@role_required` / `@consent_required` Flask endpoints.
