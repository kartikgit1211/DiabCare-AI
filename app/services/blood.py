"""Service layer for blood report upload, extraction, verification, and interpretation."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from flask import current_app
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models.blood import BloodParameter, BloodReport
from app.models.user import User, utcnow
from app.services.audit import log_event
from app.services.storage import save_private_bytes
from blood_analysis.analyzer import (
    analyze_verified_parameters,
    interpret_parameter,
    load_parameters_catalog,
)
from blood_analysis.ocr import crop_region_png, run_ocr_with_boxes
from blood_analysis.parameter_extractor import check_plausibility, extract_report_parameters
from blood_analysis.pdf_extractor import extract_pdf_content
from ml.retinal.preprocessing import encode_stripped_png, strip_exif_and_decode

ALLOWED_BLOOD_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}


def _names_mismatch(account_name: str, extracted_name: str | None) -> bool:
    if not extracted_name:
        return False
    acct_tokens = {t for t in account_name.lower().split() if len(t) >= 2}
    ext_tokens = {t for t in extracted_name.lower().split() if len(t) >= 2}
    if not acct_tokens or not ext_tokens:
        return False
    return len(acct_tokens & ext_tokens) == 0


def process_blood_report_upload(
    patient: User,
    file_storage: FileStorage,
    max_bytes: int = 12 * 1024 * 1024,
    max_pages: int = 10,
) -> tuple[BloodReport, list[str]]:
    """Validate uploaded PDF/image, extract candidate parameters, and save pending verification."""
    orig_name = secure_filename(file_storage.filename or "report.pdf") or "report.pdf"
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_BLOOD_EXTENSIONS:
        raise ValueError("Unsupported file type. Please upload a PDF, JPG, or PNG lab report.")

    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Report exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")

    has_enc_key = bool(
        current_app.config.get("FILE_ENCRYPTION_KEY") or os.environ.get("FILE_ENCRYPTION_KEY")
    )

    page_images_rgb = []
    ocr_lines_by_page = []
    digital_lines = []
    tables = []
    messages: list[str] = []

    if ext == ".pdf":
        pdf_content = extract_pdf_content(raw_bytes, max_pages=max_pages)
        page_images_rgb = pdf_content.rasterized_pages_rgb
        digital_lines = pdf_content.lines
        tables = pdf_content.tables
        if pdf_content.is_scanned:
            for pg in page_images_rgb:
                ocr_res = run_ocr_with_boxes(pg)
                if not ocr_res.ocr_available and ocr_res.message:
                    messages.append(ocr_res.message)
                ocr_lines_by_page.append(ocr_res.lines)
        file_type = "pdf"
        stored_bytes = raw_bytes
        save_ext = "pdf"
    else:
        rgb = strip_exif_and_decode(raw_bytes)
        stored_bytes = encode_stripped_png(rgb)
        page_images_rgb = [rgb]
        ocr_res = run_ocr_with_boxes(rgb)
        if not ocr_res.ocr_available and ocr_res.message:
            messages.append(ocr_res.message)
        ocr_lines_by_page.append(ocr_res.lines)
        file_type = "image"
        save_ext = "png"

    storage_rel_path, sha256_hex = save_private_bytes(
        stored_bytes, "blood", save_ext, encrypt=has_enc_key
    )
    is_encrypted = has_enc_key

    extraction = extract_report_parameters(
        digital_lines=digital_lines,
        tables=tables,
        ocr_lines_by_page=ocr_lines_by_page,
    )
    messages.extend(extraction.warnings)

    mismatch = _names_mismatch(patient.full_name, extraction.extracted_patient_name)
    if mismatch:
        messages.append(
            "The name printed on the report appears different from your account name. Please verify this is your report."
        )

    report = BloodReport(
        patient_id=patient.id,
        original_filename=orig_name[:255],
        storage_path=storage_rel_path,
        sha256=sha256_hex,
        file_type=file_type,
        is_encrypted=is_encrypted,
        report_date_str=extraction.report_date,
        lab_name=extraction.lab_name,
        name_mismatch_warning=mismatch,
        status="pending_verification",
    )
    db.session.add(report)
    db.session.flush()

    for item in extraction.parameters:
        crop_rel = None
        if item.bbox is not None and item.page_index < len(page_images_rgb):
            crop_bytes = crop_region_png(page_images_rgb[item.page_index], item.bbox)
            crop_rel, _ = save_private_bytes(crop_bytes, "blood_crops", "png", encrypt=has_enc_key)
        elif page_images_rgb:
            # Store top preview crop of page 0 for digital PDFs so verification always shows context
            pg = page_images_rgb[0]
            h, w = pg.shape[:2]
            crop_bytes = crop_region_png(pg, (0, 0, w, min(h, 900)), pad=0)
            crop_rel, _ = save_private_bytes(crop_bytes, "blood_crops", "png", encrypt=has_enc_key)

        db.session.add(
            BloodParameter(
                blood_report_id=report.id,
                param_key=item.param_key,
                display_name=item.display_name,
                extracted_value=item.extracted_value,
                verified_value=None,
                unit=item.unit,
                reference_range=item.reference_range,
                lab_flag=item.flag,
                source=item.source,
                source_confidence=item.confidence,
                plausible=item.plausible,
                crop_path=crop_rel,
            )
        )

    log_event(
        action="blood.uploaded",
        resource_type="blood_report",
        resource_id=report.id,
        details={"file_type": file_type, "extracted_count": len(extraction.parameters)},
        actor=patient,
        commit=False,
    )
    db.session.commit()
    return report, list(dict.fromkeys(messages))


def verify_and_analyze_blood_report(
    report: BloodReport,
    updates: list[dict[str, Any]],
    new_entries: list[dict[str, Any]] | None = None,
    actor: User | None = None,
) -> BloodReport:
    """Persist patient-verified values (preserving extracted_value) and run clinical analyzer."""
    catalog = load_parameters_catalog()
    now = utcnow()
    param_by_id = {p.id: p for p in report.parameters}

    for upd in updates:
        param = param_by_id.get(int(upd["id"]))
        if param is None:
            continue
        raw_val = upd.get("verified_value")
        param.verified_value = float(raw_val) if raw_val not in (None, "") else None
        if upd.get("unit"):
            param.unit = str(upd["unit"]).strip()[:40]
        param.reference_range = (upd.get("reference_range") or "").strip()[:80] or None
        param.is_ogtt_2hr = bool(upd.get("is_ogtt_2hr", False))
        if param.verified_value is not None:
            plaus, _ = check_plausibility(param.param_key, param.verified_value, param.unit, catalog)
            param.plausible = plaus
            param.verified_at = now

    for entry in new_entries or []:
        key = entry.get("param_key")
        val = entry.get("verified_value")
        if not key or key not in catalog["parameters"] or val in (None, ""):
            continue
        meta = catalog["parameters"][key]
        unit = (entry.get("unit") or meta["canonical_unit"]).strip()[:40]
        fval = float(val)
        plaus, _ = check_plausibility(key, fval, unit, catalog)
        db.session.add(
            BloodParameter(
                blood_report_id=report.id,
                param_key=key,
                display_name=meta["display_name"],
                extracted_value=None,
                verified_value=fval,
                unit=unit,
                reference_range=(entry.get("reference_range") or "").strip()[:80] or None,
                source="manual",
                source_confidence=100.0,
                plausible=plaus,
                is_ogtt_2hr=bool(entry.get("is_ogtt_2hr", False)),
                verified_at=now,
            )
        )

    db.session.flush()
    db.session.refresh(report)

    verified_payload = [
        {
            "param_key": p.param_key,
            "verified_value": p.verified_value,
            "unit": p.unit,
            "reference_range": p.reference_range,
            "is_ogtt_2hr": p.is_ogtt_2hr,
        }
        for p in report.parameters
    ]
    analysis = analyze_verified_parameters(verified_payload, catalog=catalog)

    for p in report.parameters:
        interp = interpret_parameter(
            param_key=p.param_key,
            verified_value=p.verified_value,
            unit=p.unit,
            lab_reference_range=p.reference_range,
            is_ogtt_2hr=p.is_ogtt_2hr,
            catalog=catalog,
        )
        p.interpretation_status = interp.status
        p.interpretation_text = interp.explanation
        p.citation = interp.citation[:255]

    report.status = "verified"
    report.verified_at = now
    report.analysis_json = json.dumps(analysis)

    log_event(
        action="blood.verified_and_analyzed",
        resource_type="blood_report",
        resource_id=report.id,
        details={"param_count": len(report.parameters)},
        actor=actor,
        commit=False,
    )
    db.session.commit()
    return report
