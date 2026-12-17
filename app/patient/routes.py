"""Patient dashboard, consent management, and retinal screening routes."""

import json
from datetime import UTC, datetime
from io import BytesIO

from flask import (
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_babel import gettext as _
from flask_login import current_user, logout_user

from app.extensions import db
from app.models.blood import BloodParameter, BloodReport
from app.models.chatbot import ChatbotConversation, ChatbotMessage
from app.models.clinical import Appointment, DoctorObservation, Reminder
from app.models.consent import PatientConsent
from app.models.retinal import RetinalImage
from app.models.screening import ScreeningAssessment
from app.models.user import DoctorProfile, User
from app.patient import patient_bp
from app.patient.forms import BloodReportUploadForm, GrantConsentForm, RetinalUploadForm
from app.services.audit import log_event
from app.services.blood import process_blood_report_upload, verify_and_analyze_blood_report
from app.services.clinical import (
    create_reminder,
    request_appointment,
    transition_appointment_status,
)
from app.services.consent import grant_consent, revoke_consent
from app.services.decorators import role_required
from app.services.retinal import process_retinal_upload
from app.services.screening import run_patient_screening_assessment
from app.services.storage import delete_private_file, read_private_bytes, resolve_private_path
from app.services.trends import build_patient_trends
from blood_analysis.analyzer import load_parameters_catalog
from chatbot.assistant import ASSISTANT_DISCLAIMER, answer_educational_query
from ml.retinal.predict import load_metrics_summary
from reports.pdf_generator import generate_patient_pdf_report
from screening.engine import load_screening_rules


@patient_bp.route("/dashboard")
@role_required("patient")
def dashboard():
    consents = (
        PatientConsent.query.filter_by(patient_id=current_user.id)
        .order_by(PatientConsent.granted_at.desc())
        .all()
    )
    active_count = sum(1 for c in consents if c.is_currently_active)
    recent_retinal = (
        RetinalImage.query.filter_by(patient_id=current_user.id)
        .order_by(RetinalImage.created_at.desc())
        .limit(5)
        .all()
    )
    recent_blood = (
        BloodReport.query.filter_by(patient_id=current_user.id)
        .order_by(BloodReport.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "patient/dashboard.html",
        profile=current_user.patient_profile,
        active_consent_count=active_count,
        recent_retinal=recent_retinal,
        recent_blood=recent_blood,
    )


@patient_bp.route("/consents", methods=["GET", "POST"])
@role_required("patient")
def consents():
    approved_doctors = (
        User.query.join(DoctorProfile, DoctorProfile.user_id == User.id)
        .filter(
            User.role == "doctor",
            User.is_active.is_(True),
            DoctorProfile.approval_status == "approved",
        )
        .order_by(User.full_name.asc())
        .all()
    )

    form = GrantConsentForm()
    form.doctor_id.choices = [
        (
            doc.id,
            f"Dr. {doc.full_name} — {doc.doctor_profile.specialization}"
            + (f" ({doc.doctor_profile.city})" if doc.doctor_profile.city else ""),
        )
        for doc in approved_doctors
    ]

    if form.validate_on_submit():
        try:
            grant_consent(
                patient_id=current_user.id,
                doctor_id=form.doctor_id.data,
                scope=form.scope.data,
                duration_days=form.duration_days.data,
                notes=form.notes.data.strip() if form.notes.data else None,
                actor=current_user,
            )
            flash(_("Consent granted to the selected doctor."), "success")
            return redirect(url_for("patient.consents"))
        except ValueError as exc:
            flash(str(exc), "danger")

    existing_consents = (
        PatientConsent.query.filter_by(patient_id=current_user.id)
        .order_by(PatientConsent.granted_at.desc())
        .all()
    )
    return render_template(
        "patient/consents.html",
        form=form,
        consents=existing_consents,
        has_approved_doctors=len(approved_doctors) > 0,
    )


@patient_bp.route("/consents/<int:consent_id>/revoke", methods=["POST"])
@role_required("patient")
def revoke(consent_id: int):
    revoked = revoke_consent(
        consent_id=consent_id,
        patient_id=current_user.id,
        actor=current_user,
    )
    if revoked is None:
        flash(_("Consent record not found."), "warning")
    else:
        flash(_("Consent revoked immediately."), "info")
    return redirect(url_for("patient.consents"))


@patient_bp.route("/retinal/upload", methods=["GET", "POST"])
@role_required("patient")
def retinal_upload():
    form = RetinalUploadForm()
    if form.validate_on_submit():
        try:
            image_record = process_retinal_upload(
                patient_id=current_user.id,
                file_storage=form.image.data,
                eye_side=form.eye_side.data,
                captured_on=form.captured_on.data,
                max_bytes=int(current_app.config.get("RETINAL_MAX_BYTES", 10 * 1024 * 1024)),
            )
            flash(_("Retinal image processed."), "success")
            return redirect(url_for("patient.retinal_result", image_id=image_record.id))
        except ValueError as exc:
            flash(str(exc), "danger")

    return render_template("patient/retinal_upload.html", form=form)


def _build_retinal_view_context(image_record: RetinalImage) -> dict:
    pred = image_record.prediction
    probabilities = (
        json.loads(pred.probabilities_json) if pred and pred.probabilities_json else None
    )
    quality_reasons = (
        json.loads(image_record.quality_reasons_json)
        if image_record.quality_reasons_json
        else []
    )
    metrics_summary = load_metrics_summary()
    return {
        "image": image_record,
        "prediction": pred,
        "probabilities": probabilities,
        "quality_reasons": quality_reasons,
        "metrics_summary": metrics_summary,
    }


@patient_bp.route("/retinal/<int:image_id>")
@role_required("patient")
def retinal_result(image_id: int):
    image_record = RetinalImage.query.filter_by(id=image_id, patient_id=current_user.id).first()
    if image_record is None:
        abort(404)
    ctx = _build_retinal_view_context(image_record)
    return render_template("patient/retinal_result.html", **ctx)


@patient_bp.route("/retinal/<int:image_id>/image")
@role_required("patient")
def retinal_image_file(image_id: int):
    image_record = RetinalImage.query.filter_by(id=image_id, patient_id=current_user.id).first()
    if image_record is None:
        abort(404)
    path = resolve_private_path(image_record.storage_path)
    return send_file(path, mimetype="image/png")


@patient_bp.route("/retinal/<int:image_id>/gradcam")
@role_required("patient")
def retinal_gradcam_file(image_id: int):
    image_record = RetinalImage.query.filter_by(id=image_id, patient_id=current_user.id).first()
    if image_record is None or image_record.prediction is None or not image_record.prediction.gradcam_path:
        abort(404)
    path = resolve_private_path(image_record.prediction.gradcam_path)
    return send_file(path, mimetype="image/png")


@patient_bp.route("/blood/upload", methods=["GET", "POST"])
@role_required("patient")
def blood_upload():
    form = BloodReportUploadForm()
    if form.validate_on_submit():
        try:
            report, messages = process_blood_report_upload(
                patient=current_user,
                file_storage=form.report.data,
                max_bytes=int(current_app.config.get("BLOOD_MAX_BYTES", 12 * 1024 * 1024)),
                max_pages=int(current_app.config.get("BLOOD_MAX_PAGES", 10)),
            )
            for msg in messages:
                flash(msg, "warning")
            flash(_("Please review and confirm the extracted values before analysis."), "info")
            return redirect(url_for("patient.blood_verify", report_id=report.id))
        except ValueError as exc:
            flash(str(exc), "danger")

    return render_template("patient/blood_upload.html", form=form)


@patient_bp.route("/blood/<int:report_id>/verify", methods=["GET", "POST"])
@role_required("patient")
def blood_verify(report_id: int):
    report = BloodReport.query.filter_by(id=report_id, patient_id=current_user.id).first()
    if report is None:
        abort(404)

    catalog = load_parameters_catalog()
    if request.method == "POST":
        updates = []
        for param in report.parameters:
            val_raw = request.form.get(f"val_{param.id}")
            updates.append(
                {
                    "id": param.id,
                    "verified_value": val_raw.strip() if val_raw else "",
                    "unit": request.form.get(f"unit_{param.id}", param.unit),
                    "reference_range": request.form.get(f"ref_{param.id}", ""),
                    "is_ogtt_2hr": request.form.get(f"ogtt_{param.id}") == "on",
                }
            )

        new_entries = []
        new_key = request.form.get("new_param_key")
        new_val = (request.form.get("new_param_value") or "").strip()
        if new_key and new_val:
            new_entries.append(
                {
                    "param_key": new_key,
                    "verified_value": new_val,
                    "unit": request.form.get("new_param_unit"),
                    "reference_range": request.form.get("new_param_ref"),
                    "is_ogtt_2hr": request.form.get("new_param_ogtt") == "on",
                }
            )

        verify_and_analyze_blood_report(
            report=report,
            updates=updates,
            new_entries=new_entries,
            actor=current_user,
        )
        flash(_("Verified blood values saved and analyzed."), "success")
        return redirect(url_for("patient.blood_result", report_id=report.id))

    return render_template(
        "patient/blood_verify.html",
        report=report,
        catalog_params=catalog["parameters"],
    )


@patient_bp.route("/blood/<int:report_id>")
@role_required("patient")
def blood_result(report_id: int):
    report = BloodReport.query.filter_by(id=report_id, patient_id=current_user.id).first()
    if report is None:
        abort(404)
    if report.status != "verified":
        flash(_("Verification is mandatory before viewing analysis."), "warning")
        return redirect(url_for("patient.blood_verify", report_id=report.id))

    analysis = json.loads(report.analysis_json) if report.analysis_json else {"clinical_notes": []}
    return render_template("patient/blood_result.html", report=report, analysis=analysis)


@patient_bp.route("/blood/crop/<int:param_id>")
@role_required("patient")
def blood_crop_file(param_id: int):
    param = BloodParameter.query.get_or_404(param_id)
    if param.blood_report.patient_id != current_user.id or not param.crop_path:
        abort(404)
    data = read_private_bytes(param.crop_path, encrypted=param.blood_report.is_encrypted)
    return send_file(BytesIO(data), mimetype="image/png")


@patient_bp.route("/screening", methods=["GET", "POST"])
@role_required("patient")
def screening():
    if request.method == "POST":
        idrs_params = {
            "age_years": request.form.get("age_years"),
            "sex": request.form.get("sex"),
            "waist_cm": request.form.get("waist_cm"),
            "physical_activity": request.form.get("physical_activity"),
            "family_history": request.form.get("family_history"),
        }
        run_patient_screening_assessment(
            patient=current_user,
            classic_symptoms=request.form.get("classic_symptoms") == "on",
            idrs_params=idrs_params,
        )
        flash(_("Screening priority assessment saved."), "success")
        return redirect(url_for("patient.screening"))

    history = (
        ScreeningAssessment.query.filter_by(patient_id=current_user.id)
        .order_by(ScreeningAssessment.created_at.desc())
        .all()
    )
    latest = history[0] if history else None
    latest_inputs_used = (
        json.loads(latest.inputs_snapshot).get("inputs_used", []) if latest else []
    )
    latest_missing = json.loads(latest.missing_inputs) if latest else []
    rules_cfg = load_screening_rules()

    return render_template(
        "patient/screening.html",
        latest=latest,
        latest_inputs_used=latest_inputs_used,
        latest_missing=latest_missing,
        history=history,
        framing_notice=rules_cfg["framing_notice"].strip(),
    )


@patient_bp.route("/trends")
@role_required("patient")
def trends():
    start_str = request.args.get("start_date", "").strip()
    end_str = request.args.get("end_date", "").strip()
    start_d = datetime.strptime(start_str, "%Y-%m-%d").date() if start_str else None
    end_d = datetime.strptime(end_str, "%Y-%m-%d").date() if end_str else None
    trend_data = build_patient_trends(current_user.id, start_date=start_d, end_date=end_d)
    observations = (
        DoctorObservation.query.filter_by(patient_id=current_user.id)
        .order_by(DoctorObservation.created_at.desc())
        .all()
    )
    return render_template(
        "patient/trends.html",
        trends=trend_data,
        observations=observations,
        start_date=start_str,
        end_date=end_str,
    )


@patient_bp.route("/api/trends")
@role_required("patient")
def api_trends():
    start_str = request.args.get("start_date", "").strip()
    end_str = request.args.get("end_date", "").strip()
    start_d = datetime.strptime(start_str, "%Y-%m-%d").date() if start_str else None
    end_d = datetime.strptime(end_str, "%Y-%m-%d").date() if end_str else None
    return jsonify(build_patient_trends(current_user.id, start_date=start_d, end_date=end_d)), 200


@patient_bp.route("/report.pdf")
@role_required("patient")
def download_pdf_report():
    pdf_bytes = generate_patient_pdf_report(current_user)
    log_event(
        action="report.pdf_downloaded",
        resource_type="patient_report",
        resource_id=current_user.id,
        actor=current_user,
    )
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"diabcare_screening_report_{current_user.id}.pdf",
    )


@patient_bp.route("/appointments", methods=["GET", "POST"])
@role_required("patient")
def appointments():
    approved_doctors = (
        User.query.join(DoctorProfile, DoctorProfile.user_id == User.id)
        .filter(
            User.role == "doctor",
            User.is_active.is_(True),
            DoctorProfile.approval_status == "approved",
        )
        .order_by(User.full_name.asc())
        .all()
    )
    if request.method == "POST":
        try:
            doc_id = int(request.form["doctor_id"])
            reason = request.form["reason"]
            dt_str = request.form["preferred_datetime"]
            pref_dt = datetime.fromisoformat(dt_str).replace(tzinfo=UTC)
            request_appointment(current_user, doc_id, reason, pref_dt)
            flash(_("Appointment request sent (awaiting doctor confirmation)."), "success")
            return redirect(url_for("patient.appointments"))
        except (ValueError, KeyError) as exc:
            flash(str(exc), "danger")

    appts = (
        Appointment.query.filter_by(patient_id=current_user.id)
        .order_by(Appointment.created_at.desc())
        .all()
    )
    return render_template(
        "patient/appointments.html",
        approved_doctors=approved_doctors,
        appointments=appts,
    )


@patient_bp.route("/appointments/<int:appt_id>/cancel", methods=["POST"])
@role_required("patient")
def cancel_appointment(appt_id: int):
    appt = Appointment.query.filter_by(id=appt_id, patient_id=current_user.id).first_or_404()
    try:
        transition_appointment_status(appt, "cancelled", actor=current_user)
        flash(_("Appointment cancelled."), "info")
    except (ValueError, PermissionError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("patient.appointments"))


@patient_bp.route("/reminders", methods=["GET", "POST"])
@role_required("patient")
def reminders():
    if request.method == "POST":
        try:
            r_type = request.form["reminder_type"]
            title = request.form["title"]
            dt_str = request.form["remind_at"]
            remind_dt = datetime.fromisoformat(dt_str).replace(tzinfo=UTC)
            notes = request.form.get("notes")
            create_reminder(current_user, r_type, title, remind_dt, notes=notes)
            flash(_("Reminder saved."), "success")
            return redirect(url_for("patient.reminders"))
        except (ValueError, KeyError) as exc:
            flash(str(exc), "danger")

    items = (
        Reminder.query.filter_by(patient_id=current_user.id)
        .order_by(Reminder.remind_at.asc())
        .all()
    )
    return render_template("patient/reminders.html", reminders=items)


@patient_bp.route("/reminders/<int:rem_id>/toggle", methods=["POST"])
@role_required("patient")
def toggle_reminder(rem_id: int):
    rem = Reminder.query.filter_by(id=rem_id, patient_id=current_user.id).first_or_404()
    rem.is_completed = not rem.is_completed
    db.session.commit()
    return redirect(url_for("patient.reminders"))


def _build_deidentified_summary(patient_id: int) -> str | None:
    parts = []
    latest_blood = (
        BloodReport.query.filter_by(patient_id=patient_id, status="verified")
        .order_by(BloodReport.verified_at.desc())
        .first()
    )
    if latest_blood:
        for p in latest_blood.parameters:
            if p.verified_value is not None:
                parts.append(f"{p.param_key}={p.verified_value} {p.unit} ({p.interpretation_status})")
    latest_ret = (
        RetinalImage.query.filter_by(patient_id=patient_id)
        .order_by(RetinalImage.created_at.desc())
        .first()
    )
    if latest_ret and latest_ret.prediction and latest_ret.prediction.outcome == "graded":
        parts.append(f"retinal_grade={latest_ret.prediction.predicted_grade} ({latest_ret.eye_side})")
    latest_stage = (
        ScreeningAssessment.query.filter_by(patient_id=patient_id)
        .order_by(ScreeningAssessment.created_at.desc())
        .first()
    )
    if latest_stage:
        parts.append(f"priority_level={latest_stage.stage}")
    return "; ".join(parts) if parts else None


@patient_bp.route("/chatbot", methods=["GET", "POST"])
@role_required("patient")
def chatbot():
    conv_id = request.args.get("conv_id", type=int)
    convs = (
        ChatbotConversation.query.filter_by(patient_id=current_user.id)
        .order_by(ChatbotConversation.created_at.desc())
        .all()
    )
    active_conv = None
    if conv_id:
        active_conv = ChatbotConversation.query.filter_by(
            id=conv_id, patient_id=current_user.id
        ).first()
    if active_conv is None and convs:
        active_conv = convs[0]

    if request.method == "POST":
        query_text = (request.form.get("message") or "").strip()
        opt_in = request.form.get("include_report") == "on"
        if active_conv is None:
            active_conv = ChatbotConversation(
                patient_id=current_user.id,
                title=query_text[:60] or "Diabetes Screening Q&A",
                include_report_opt_in=opt_in,
            )
            db.session.add(active_conv)
            db.session.flush()
        else:
            active_conv.include_report_opt_in = opt_in

        if query_text:
            db.session.add(
                ChatbotMessage(conversation_id=active_conv.id, sender="user", content=query_text)
            )
            deid_summary = _build_deidentified_summary(current_user.id) if opt_in else None
            reply = answer_educational_query(
                query_text,
                deidentified_report_summary=deid_summary,
                patient_names_to_strip=[current_user.full_name],
            )
            db.session.add(
                ChatbotMessage(
                    conversation_id=active_conv.id,
                    sender="assistant",
                    content=reply.answer,
                    citations_json=json.dumps(reply.citations),
                    mode=reply.mode,
                )
            )
            db.session.commit()
            return redirect(url_for("patient.chatbot", conv_id=active_conv.id))

    suggested = [
        "What is HbA1c and what is the prediabetes range?",
        "Explain diabetic retinopathy Grade 2 Moderate NPDR.",
        "What do eGFR and urine ACR measure?",
        "Can anemia affect HbA1c results?",
    ]
    return render_template(
        "patient/chatbot.html",
        conversations=convs,
        active_conv=active_conv,
        suggested_questions=suggested,
        disclaimer=ASSISTANT_DISCLAIMER,
    )


@patient_bp.route("/chatbot/<int:conv_id>/new", methods=["POST"])
@role_required("patient")
def chatbot_new(conv_id: int):
    conv = ChatbotConversation(patient_id=current_user.id, title="New Screening Conversation")
    db.session.add(conv)
    db.session.commit()
    return redirect(url_for("patient.chatbot", conv_id=conv.id))


@patient_bp.route("/chatbot/<int:conv_id>/delete", methods=["POST"])
@role_required("patient")
def chatbot_delete(conv_id: int):
    conv = ChatbotConversation.query.filter_by(
        id=conv_id, patient_id=current_user.id
    ).first_or_404()
    db.session.delete(conv)
    db.session.commit()
    flash(_("Conversation deleted."), "info")
    return redirect(url_for("patient.chatbot"))


@patient_bp.route("/privacy", methods=["GET", "POST"])
@role_required("patient")
def privacy_settings():
    if request.method == "POST":
        current_user.full_name = (request.form.get("full_name") or current_user.full_name).strip()[:150]
        if current_user.patient_profile:
            current_user.patient_profile.city = (request.form.get("city") or "").strip()[:100] or None
            current_user.patient_profile.district = (request.form.get("district") or "").strip()[:100] or None
            current_user.patient_profile.state = (request.form.get("state") or "").strip()[:100] or None
            current_user.patient_profile.pincode = (request.form.get("pincode") or "").strip()[:10] or None
        log_event(action="privacy.profile_corrected", resource_type="user", resource_id=current_user.id)
        db.session.commit()
        flash(_("Profile details updated."), "success")
        return redirect(url_for("patient.privacy_settings"))

    return render_template("patient/privacy.html", profile=current_user.patient_profile)


@patient_bp.route("/privacy/export.json")
@role_required("patient")
def export_data_json():
    retinal = [
        {
            "id": r.id,
            "eye_side": r.eye_side,
            "quality_score": r.quality_score,
            "outcome": r.prediction.outcome if r.prediction else None,
            "predicted_grade": r.prediction.predicted_grade if r.prediction else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in RetinalImage.query.filter_by(patient_id=current_user.id).all()
    ]
    blood = [
        {
            "id": b.id,
            "status": b.status,
            "created_at": b.created_at.isoformat(),
            "parameters": [
                {
                    "param_key": p.param_key,
                    "extracted_value": p.extracted_value,
                    "verified_value": p.verified_value,
                    "unit": p.unit,
                    "status": p.interpretation_status,
                }
                for p in b.parameters
            ],
        }
        for b in BloodReport.query.filter_by(patient_id=current_user.id).all()
    ]
    assessments = [
        {
            "id": s.id,
            "stage": s.stage,
            "stage_title": s.stage_title,
            "status": s.status,
            "why": s.why_text,
            "created_at": s.created_at.isoformat(),
        }
        for s in ScreeningAssessment.query.filter_by(patient_id=current_user.id).all()
    ]
    payload = {
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {
            "id": current_user.id,
            "email": current_user.email,
            "full_name": current_user.full_name,
        },
        "retinal_screenings": retinal,
        "blood_reports": blood,
        "screening_assessments": assessments,
    }
    log_event(action="privacy.data_exported_json", resource_type="user", resource_id=current_user.id)
    return send_file(
        BytesIO(json.dumps(payload, indent=2).encode("utf-8")),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"diabcare_export_{current_user.id}.json",
    )


@patient_bp.route("/privacy/delete-account", methods=["POST"])
@role_required("patient")
def delete_account():
    if request.form.get("confirm_delete") != "DELETE":
        flash(_("Please type DELETE to confirm permanent account erasure."), "warning")
        return redirect(url_for("patient.privacy_settings"))

    uid = current_user.id
    # Delete stored private medical files from disk first
    for img in RetinalImage.query.filter_by(patient_id=uid).all():
        delete_private_file(img.storage_path)
        if img.prediction and img.prediction.gradcam_path:
            delete_private_file(img.prediction.gradcam_path)
    for rep in BloodReport.query.filter_by(patient_id=uid).all():
        delete_private_file(rep.storage_path)
        for p in rep.parameters:
            delete_private_file(p.crop_path)

    user_obj = db.session.get(User, uid)
    logout_user()
    session.clear()
    if user_obj is not None:
        db.session.delete(user_obj)
    log_event(action="privacy.account_erased", resource_type="user", resource_id=None, actor=None, commit=False)
    db.session.commit()
    flash(_("Your account and stored medical files have been permanently erased."), "info")
    return redirect(url_for("landing"))
