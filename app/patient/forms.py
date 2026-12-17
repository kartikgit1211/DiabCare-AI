"""Forms for patient consent management and retinal screening uploads."""

from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import DateField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, Optional

from app.models.consent import CONSENT_SCOPES


class GrantConsentForm(FlaskForm):
    """Form allowing a patient to grant time-limited record access to an approved doctor."""

    doctor_id = SelectField(_l("Approved Doctor"), coerce=int, validators=[DataRequired()])
    scope = SelectField(
        _l("Access Scope"),
        choices=[(code, _l(label)) for code, label in CONSENT_SCOPES],
        validators=[DataRequired()],
    )
    duration_days = SelectField(
        _l("Consent Duration"),
        choices=[
            (7, _l("7 days")),
            (30, _l("30 days")),
            (90, _l("90 days")),
        ],
        coerce=int,
        default=30,
        validators=[DataRequired()],
    )
    notes = StringField(_l("Optional note"), validators=[Optional(), Length(max=255)])
    submit = SubmitField(_l("Grant Consent"))


class RetinalUploadForm(FlaskForm):
    """Form for uploading a retinal fundus image with eye side and capture date."""

    image = FileField(
        _l("Retinal Fundus Image (JPG, PNG, BMP, WEBP; max 10 MB)"),
        validators=[
            FileRequired(message=_l("Please choose a retinal image file.")),
            FileAllowed(
                ["jpg", "jpeg", "png", "bmp", "webp"],
                message=_l("Only JPG, PNG, BMP, or WEBP images are allowed."),
            ),
        ],
    )
    eye_side = SelectField(
        _l("Eye Side"),
        choices=[("left", _l("Left Eye (OS)")), ("right", _l("Right Eye (OD)"))],
        validators=[DataRequired()],
    )
    captured_on = DateField(
        _l("Capture Date (optional)"),
        format="%Y-%m-%d",
        validators=[Optional()],
    )
    submit = SubmitField(_l("Run Retinal Screening"))


class BloodReportUploadForm(FlaskForm):
    """Form for uploading a PDF, JPG, or PNG blood laboratory report."""

    report = FileField(
        _l("Blood Report File (PDF, JPG, or PNG; max 12 MB, 10 pages)"),
        validators=[
            FileRequired(message=_l("Please choose a blood report file.")),
            FileAllowed(
                ["pdf", "jpg", "jpeg", "png"],
                message=_l("Only PDF, JPG, or PNG files are allowed."),
            ),
        ],
    )
    submit = SubmitField(_l("Extract Report Values"))
