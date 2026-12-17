"""Forms for patient consent management."""

from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import SelectField, StringField, SubmitField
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
