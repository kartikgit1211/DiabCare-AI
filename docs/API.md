# DiabCare AI — Route & API Reference

## Public & Auth Routes
- `GET /` — Landing page with scope & non-diagnostic notice.
- `GET /privacy` — DPDP Act 2023 principle alignment notice.
- `GET, POST /auth/login` — Rate-limited (`10/min`) sign-in with 5-failure lockout (`423`) and optional 2FA redirect.
- `GET, POST /auth/register/patient` — Patient sign-up.
- `GET, POST /auth/register/doctor` — Doctor sign-up (creates `pending` account).
- `POST /auth/logout` — CSRF-protected sign-out.
- `GET, POST /auth/2fa/setup` & `/auth/2fa/verify` — Optional TOTP 2FA for doctor/admin.
- `POST /auth/language/<en|hi|mr>` — Switch session UI locale.

## Patient Routes (`@role_required("patient")`)
- `GET /patient/dashboard` — Profile summary, recent retinal & blood screenings, consent count.
- `GET, POST /patient/consents` & `POST /patient/consents/<id>/revoke` — Grant/revoke doctor consent.
- `GET, POST /patient/retinal/upload` & `GET /patient/retinal/<id>` — Upload fundus photo and inspect result/Grad-CAM.
- `GET /patient/retinal/<id>/image` & `/gradcam` — Private owner-only image retrieval.
- `GET, POST /patient/blood/upload`, `GET, POST /patient/blood/<id>/verify`, `GET /patient/blood/<id>` — Upload, mandatory verification, and analysis.
- `GET, POST /patient/screening` — Five-level priority scale + optional IDRS questionnaire.
- `GET /patient/trends` & `GET /patient/api/trends` — Owner-only Chart.js trend series (`>= 2` readings rule).
- `GET /patient/report.pdf` — Audit-logged ReportLab PDF summary download.
- `GET, POST /patient/appointments` & `POST /patient/appointments/<id>/cancel` — Request/cancel appointments.
- `GET, POST /patient/reminders` & `POST /patient/reminders/<id>/toggle` — Manage screening/user-note reminders.
- `GET, POST /patient/chatbot` — RAG educational assistant with per-session opt-in.
- `GET, POST /patient/privacy`, `GET /patient/privacy/export.json`, `POST /patient/privacy/delete-account` — Correction, JSON export, and file/account erasure.

## Doctor Routes (`@role_required("doctor")` / `@consent_required`)
- `GET /doctor/dashboard` — Consented patients & appointment requests.
- `POST /doctor/appointments/<id>/status` — Confirm, decline, reschedule, or complete appointments.
- `GET /doctor/patients/<id>` — Consented patient summary, retinal/blood records, screening history.
- `POST /doctor/patients/<id>/observe` — Add separate `Doctor-confirmed` clinical observation.
- `POST /doctor/patients/<id>/retinal/<pred_id>/feedback` — Record prediction feedback for curated export.
- `GET /doctor/patients/<id>/report.pdf` — Consented patient PDF download.

## Admin Routes (`@role_required("admin")`)
- `GET /admin/dashboard` — Aggregate counts, account activation toggles, manual doctor approval/rejection.
- `GET /admin/audit-logs` — Paginated immutable audit log viewer.

## GIS & Health JSON APIs
- `GET /api/health` — Service liveness JSON.
- `GET /api/gis/states`, `/api/gis/districts?state=...`, `/api/gis/pincode/<pin>`, `/api/gis/autocomplete?q=...`
- `GET /api/gis/nearby?lat=...&lon=...&radius=...&category=...&ownership=...&page=...`
- `GET /api/gis/bbox?min_lat=...&min_lon=...&max_lat=...&max_lon=...&zoom=...&cap=...`
- `GET /api/gis/route?orig_lat=...&orig_lon=...&dest_lat=...&dest_lon=...`
- `GET /api/gis/recommend?lat=...&lon=...&radius=...`
- `GET /api/gis/boundaries?level=state|district&parent=...`
