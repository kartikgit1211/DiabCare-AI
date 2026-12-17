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
