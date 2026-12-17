"""ReportLab PDF screening summary generator with Matplotlib trend chart and disclaimers."""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.blood import BloodReport
from app.models.clinical import DoctorObservation
from app.models.retinal import RetinalImage
from app.models.screening import ScreeningAssessment
from app.models.user import User
from app.services.storage import resolve_private_path
from app.services.trends import build_patient_trends
from gis.facility_search import recommend_facilities


def _build_trend_chart_png(points: list[dict[str, Any]], label: str) -> bytes | None:
    if len(points) < 2:
        return None
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dates = [p["date"] for p in points]
    vals = [p["value"] for p in points]
    fig, ax = plt.subplots(figsize=(5.5, 2.3))
    ax.plot(dates, vals, marker="o", color="#0f766e", linewidth=2)
    ax.set_title(label)
    ax.set_ylabel("Value")
    ax.tick_params(axis="x", rotation=25, labelsize=8)
    fig.tight_layout()
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    plt.close(fig)
    return buf.getvalue()


def _draw_page_footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.grey)
    canvas.drawString(
        40,
        24,
        "DiabCare AI — Academic Screening Support Only (NOT a medical device / NOT a diagnosis)",
    )
    canvas.drawRightString(A4[0] - 40, 24, f"Page {doc.page}")
    canvas.restoreState()


def generate_patient_pdf_report(patient: User) -> bytes:
    """Generate a complete patient PDF report including retinal, blood, stage, doctor notes, and disclaimers."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=45)
    styles = getSampleStyleSheet()
    story = []

    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    latest_retinal = (
        RetinalImage.query.filter_by(patient_id=patient.id)
        .order_by(RetinalImage.created_at.desc())
        .first()
    )
    latest_blood = (
        BloodReport.query.filter_by(patient_id=patient.id, status="verified")
        .order_by(BloodReport.verified_at.desc(), BloodReport.created_at.desc())
        .first()
    )
    latest_stage = (
        ScreeningAssessment.query.filter_by(patient_id=patient.id)
        .order_by(ScreeningAssessment.created_at.desc())
        .first()
    )
    observations = (
        DoctorObservation.query.filter_by(patient_id=patient.id)
        .order_by(DoctorObservation.created_at.desc())
        .limit(5)
        .all()
    )

    story.append(Paragraph("<b>DiabCare AI — Screening Summary Report</b>", styles["Title"]))
    story.append(
        Paragraph(
            f"Report ID: DC-{patient.id}-{datetime.now(UTC).strftime('%Y%m%d%H%M')} &bull; Generated: {now_str}<br/>"
            f"Patient: {patient.full_name} &bull; Role ID: #{patient.id}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "<b>DISCLAIMER:</b> Academic engineering demonstration only. Screening-support tool — NOT a medical device, "
            "NOT clinically validated, and does NOT diagnose. Always consult a qualified physician.",
            styles["BodyText"],
        )
    )
    story.append(Spacer(1, 12))

    # 1. Retinal Screening Section
    story.append(Paragraph("<b>1. Retinal Screening Summary</b>", styles["Heading2"]))
    if latest_retinal and latest_retinal.prediction:
        pred = latest_retinal.prediction
        mv_tag = pred.model_version.version_tag if pred.model_version else "unavailable"
        story.append(
            Paragraph(
                f"Eye: {latest_retinal.eye_side.upper()} &bull; Quality Score: {latest_retinal.quality_score:.2f} "
                f"({'Passed' if latest_retinal.quality_passed else 'Failed'}) &bull; Model Version: {mv_tag}<br/>"
                f"Outcome: <b>{pred.outcome}</b>"
                + (
                    f" — Grade {pred.predicted_grade} ({pred.grade_name}), Calibrated Confidence: {pred.calibrated_confidence:.1%}"
                    if pred.outcome == "graded" and pred.calibrated_confidence is not None
                    else (f" — {pred.abstention_reason}" if pred.abstention_reason else "")
                ),
                styles["Normal"],
            )
        )
        if pred.gradcam_path:
            try:
                gpath = resolve_private_path(pred.gradcam_path)
                if gpath.exists():
                    story.append(Spacer(1, 6))
                    story.append(RLImage(str(gpath), width=140, height=140))
                    story.append(
                        Paragraph(
                            "<i>Grad-CAM is an explanatory attention aid only, NOT lesion detection.</i>",
                            styles["Normal"],
                        )
                    )
            except Exception:
                pass
    else:
        story.append(Paragraph("No retinal screening recorded.", styles["Normal"]))
    story.append(Spacer(1, 10))

    # 2. Blood Report Section
    story.append(Paragraph("<b>2. Verified Blood Report Values</b>", styles["Heading2"]))
    if latest_blood and latest_blood.parameters:
        rows = [["Parameter", "Verified Value", "Unit", "Status"]]
        for p in latest_blood.parameters:
            rows.append(
                [
                    p.display_name,
                    str(p.verified_value if p.verified_value is not None else "-"),
                    p.unit,
                    (p.interpretation_status or "-").title(),
                ]
            )
        tbl = Table(rows, hAlign="LEFT", colWidths=[190, 95, 85, 95])
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                ]
            )
        )
        story.append(tbl)
    else:
        story.append(Paragraph("No verified blood report available.", styles["Normal"]))
    story.append(Spacer(1, 10))

    # 3. Five-Level Screening Priority Scale
    story.append(Paragraph("<b>3. Five-Level Screening Priority Scale (Application-Specific)</b>", styles["Heading2"]))
    if latest_stage:
        story.append(
            Paragraph(
                f"<b>Level {latest_stage.stage} — {latest_stage.stage_title}</b> ({latest_stage.status}, Rules v{latest_stage.rules_version})<br/>"
                f"Why: {latest_stage.why_text}<br/>"
                f"Next step: {latest_stage.next_step}<br/>"
                "<i>Note: This is an application-specific screening-priority scale, NOT an official medical staging system.</i>",
                styles["Normal"],
            )
        )
    else:
        story.append(Paragraph("No screening priority assessment recorded.", styles["Normal"]))
    story.append(Spacer(1, 10))

    # 4. Trend Chart
    trends = build_patient_trends(patient.id)
    hba1c_pts = trends["blood_series"]["hba1c"]["points"]
    chart_bytes = _build_trend_chart_png(hba1c_pts, "Verified HbA1c Trend (%)")
    if chart_bytes:
        story.append(Paragraph("<b>4. Lab Trend</b>", styles["Heading2"]))
        story.append(RLImage(BytesIO(chart_bytes), width=360, height=150))
        story.append(Spacer(1, 8))

    # 5. Nearby Facilities (if state/city coords available; default Pune centroid fallback omitted if no location)
    story.append(Paragraph("<b>5. Healthcare Facility Suggestions</b>", styles["Heading2"]))
    recs = recommend_facilities(18.5204, 73.8567, radius_km=50, limit=3)
    if recs:
        for r in recs:
            story.append(
                Paragraph(
                    f"&bull; {r['name']} ({r['category'].replace('_', ' ')}) — {r['distance_km']} km straight-line "
                    f"[Source: {r['source']}, {r['verification_status']}]",
                    styles["Normal"],
                )
            )
    else:
        story.append(Paragraph("No imported facilities found near default coordinates; use the India Map to search your location.", styles["Normal"]))
    story.append(Spacer(1, 10))

    # 6. Visually Separate Doctor-Confirmed Section
    story.append(Paragraph("<b>6. Doctor-Confirmed Observations</b>", styles["Heading2"]))
    if observations:
        for obs in observations:
            story.append(
                Paragraph(
                    f"<b>[{obs.confirmed_label}] Dr. {obs.doctor.full_name}</b> ({obs.created_at.strftime('%Y-%m-%d')}): "
                    f"{obs.observation_text}"
                    + (f" | Recommendation: {obs.recommendations}" if obs.recommendations else ""),
                    styles["Normal"],
                )
            )
    else:
        story.append(Paragraph("<b>Not reviewed by a doctor.</b>", styles["Normal"]))

    doc.build(story, onFirstPage=_draw_page_footer, onLaterPages=_draw_page_footer)
    return buf.getvalue()
