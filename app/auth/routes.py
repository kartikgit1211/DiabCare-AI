"""Authentication routes: registration, login with throttling/lockout, logout."""

from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import pyotp
from flask import flash, redirect, render_template, request, session, url_for
from flask_babel import gettext as _
from flask_login import current_user, login_required, login_user, logout_user

from app.auth import auth_bp
from app.auth.forms import DoctorRegisterForm, LoginForm, PatientRegisterForm
from app.extensions import db, limiter
from app.models.user import DoctorProfile, PatientProfile, User, utcnow
from app.services.audit import log_event

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15


def _role_home_url(user: User) -> str:
    if user.role == "patient":
        return url_for("patient.dashboard")
    if user.role == "doctor":
        return url_for("doctor.dashboard")
    if user.role == "admin":
        return url_for("admin.dashboard")
    return url_for("landing")


def _is_safe_next_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(_role_home_url(current_user))

    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()

        if user is None:
            log_event(
                action="auth.login.failed",
                resource_type="user",
                details={"reason": "unknown_email"},
            )
            flash(_("Invalid email or password."), "danger")
            return render_template("auth/login.html", form=form), 401

        if user.is_locked():
            log_event(
                action="auth.login.blocked_locked",
                resource_type="user",
                resource_id=user.id,
                actor=user,
            )
            flash(
                _("Account temporarily locked after repeated failed attempts. Try again later."),
                "danger",
            )
            return render_template("auth/login.html", form=form), 423

        if not user.check_password(form.password.data):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= MAX_FAILED_LOGINS:
                user.locked_until = utcnow() + timedelta(minutes=LOCKOUT_MINUTES)
                log_event(
                    action="auth.login.locked",
                    resource_type="user",
                    resource_id=user.id,
                    actor=user,
                    commit=False,
                )
            else:
                log_event(
                    action="auth.login.failed",
                    resource_type="user",
                    resource_id=user.id,
                    details={"attempts": user.failed_login_attempts},
                    actor=user,
                    commit=False,
                )
            db.session.commit()
            flash(_("Invalid email or password."), "danger")
            return render_template("auth/login.html", form=form), 401

        if not user.is_active:
            log_event(
                action="auth.login.blocked_inactive",
                resource_type="user",
                resource_id=user.id,
                actor=user,
            )
            flash(_("This account has been deactivated. Contact an administrator."), "danger")
            return render_template("auth/login.html", form=form), 403

        if user.role == "doctor" and not user.is_approved_doctor:
            status = user.doctor_profile.approval_status if user.doctor_profile else "pending"
            log_event(
                action="auth.login.blocked_unapproved_doctor",
                resource_type="doctor_profile",
                resource_id=user.id,
                details={"approval_status": status},
                actor=user,
            )
            if status == "rejected":
                flash(_("Your doctor registration was not approved by the administrator."), "danger")
            else:
                flash(
                    _("Your doctor account is pending manual approval by an administrator."),
                    "warning",
                )
            return render_template("auth/login.html", form=form), 403

        # Successful password check; check optional TOTP 2FA for doctor/admin
        if user.totp_enabled and user.totp_secret:
            session["pending_2fa_user_id"] = user.id
            return redirect(url_for("auth.verify_2fa"))

        # Successful login
        user.failed_login_attempts = 0
        user.locked_until = None
        db.session.commit()

        login_user(user)
        session.permanent = True
        session["last_activity_ts"] = datetime.now(UTC).timestamp()

        log_event(
            action="auth.login.success",
            resource_type="user",
            resource_id=user.id,
            actor=user,
        )
        flash(_("Signed in successfully."), "success")

        next_url = request.args.get("next")
        if _is_safe_next_url(next_url):
            return redirect(next_url)
        return redirect(_role_home_url(user))

    return render_template("auth/login.html", form=form)


@auth_bp.route("/register/patient", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def register_patient():
    if current_user.is_authenticated:
        return redirect(_role_home_url(current_user))

    form = PatientRegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first() is not None:
            flash(_("An account with this email already exists."), "warning")
            return render_template("auth/register_patient.html", form=form), 409

        user = User(
            email=email,
            role="patient",
            full_name=form.full_name.data.strip(),
            phone=form.phone.data.strip() if form.phone.data else None,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()

        profile = PatientProfile(
            user_id=user.id,
            state=form.state.data.strip() if form.state.data else None,
            district=form.district.data.strip() if form.district.data else None,
            city=form.city.data.strip() if form.city.data else None,
            pincode=form.pincode.data.strip() if form.pincode.data else None,
            known_diabetes=bool(form.known_diabetes.data),
        )
        db.session.add(profile)
        log_event(
            action="auth.register.patient",
            resource_type="user",
            resource_id=user.id,
            actor=user,
            commit=False,
        )
        db.session.commit()

        flash(_("Patient account created. You may now sign in."), "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register_patient.html", form=form)


@auth_bp.route("/register/doctor", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def register_doctor():
    if current_user.is_authenticated:
        return redirect(_role_home_url(current_user))

    form = DoctorRegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first() is not None:
            flash(_("An account with this email already exists."), "warning")
            return render_template("auth/register_doctor.html", form=form), 409

        user = User(
            email=email,
            role="doctor",
            full_name=form.full_name.data.strip(),
            phone=form.phone.data.strip() if form.phone.data else None,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()

        profile = DoctorProfile(
            user_id=user.id,
            registration_number=form.registration_number.data.strip(),
            medical_council=(
                form.medical_council.data.strip() if form.medical_council.data else None
            ),
            specialization=form.specialization.data,
            hospital_or_clinic=(
                form.hospital_or_clinic.data.strip() if form.hospital_or_clinic.data else None
            ),
            city=form.city.data.strip() if form.city.data else None,
            state=form.state.data.strip() if form.state.data else None,
            approval_status="pending",
        )
        db.session.add(profile)
        log_event(
            action="auth.register.doctor",
            resource_type="doctor_profile",
            resource_id=user.id,
            actor=user,
            commit=False,
        )
        db.session.commit()

        flash(
            _(
                "Doctor registration submitted. Your account is pending manual approval by an administrator."
            ),
            "info",
        )
        return redirect(url_for("auth.login"))

    return render_template("auth/register_doctor.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    log_event(
        action="auth.logout",
        resource_type="user",
        resource_id=current_user.id,
    )
    logout_user()
    session.clear()
    flash(_("You have been signed out."), "info")
    return redirect(url_for("landing"))


@auth_bp.route("/language/<lang>", methods=["POST"])
def set_language(lang: str):
    if lang in ("en", "hi", "mr"):
        session["lang"] = lang
    referrer = request.referrer
    if referrer:
        parsed = urlparse(referrer)
        if parsed.netloc == request.host and parsed.path.startswith("/"):
            return redirect(parsed.path)
    return redirect(url_for("landing"))


@auth_bp.route("/2fa/setup", methods=["GET", "POST"])
@login_required
def setup_2fa():
    if current_user.role not in ("doctor", "admin"):
        flash(_("Optional TOTP 2FA is reserved for doctor and admin accounts."), "info")
        return redirect(_role_home_url(current_user))

    if not current_user.totp_secret:
        current_user.totp_secret = pyotp.random_base32()
        db.session.commit()

    totp = pyotp.TOTP(current_user.totp_secret)
    if request.method == "POST":
        code = (request.form.get("code") or "").strip()
        if totp.verify(code, valid_window=1):
            current_user.totp_enabled = True
            db.session.commit()
            log_event(action="auth.2fa.enabled", resource_type="user", resource_id=current_user.id)
            flash(_("Two-factor authentication enabled."), "success")
            return redirect(_role_home_url(current_user))
        flash(_("Invalid authenticator code."), "danger")

    return render_template(
        "auth/setup_2fa.html",
        secret=current_user.totp_secret,
        provisioning_uri=totp.provisioning_uri(name=current_user.email, issuer_name="DiabCare AI"),
    )


@auth_bp.route("/2fa/verify", methods=["GET", "POST"])
def verify_2fa():
    uid = session.get("pending_2fa_user_id")
    if not uid:
        return redirect(url_for("auth.login"))
    user = db.session.get(User, int(uid))
    if user is None:
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        code = (request.form.get("code") or "").strip()
        if user.totp_secret and pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
            session.pop("pending_2fa_user_id", None)
            user.failed_login_attempts = 0
            user.locked_until = None
            db.session.commit()
            login_user(user)
            session.permanent = True
            session["last_activity_ts"] = datetime.now(UTC).timestamp()
            log_event(action="auth.login.2fa_success", resource_type="user", resource_id=user.id, actor=user)
            return redirect(_role_home_url(user))
        flash(_("Invalid 2FA code."), "danger")

    return render_template("auth/verify_2fa.html")
