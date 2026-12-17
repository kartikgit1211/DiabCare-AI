"""WTForms for login and patient/doctor registration."""

from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional


class LoginForm(FlaskForm):
    """Sign-in form with CSRF protection."""

    email = StringField(_l("Email address"), validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField(_l("Password"), validators=[DataRequired(), Length(min=1, max=128)])
    submit = SubmitField(_l("Sign in"))


class PatientRegisterForm(FlaskForm):
    """Patient registration form."""

    full_name = StringField(_l("Full name"), validators=[DataRequired(), Length(min=2, max=150)])
    email = StringField(_l("Email address"), validators=[DataRequired(), Email(), Length(max=255)])
    phone = StringField(_l("Phone number (optional)"), validators=[Optional(), Length(max=20)])
    state = StringField(_l("State / UT"), validators=[Optional(), Length(max=100)])
    district = StringField(_l("District"), validators=[Optional(), Length(max=100)])
    city = StringField(_l("City / Town"), validators=[Optional(), Length(max=100)])
    pincode = StringField(_l("PIN code"), validators=[Optional(), Length(max=10)])
    known_diabetes = BooleanField(_l("I have been previously told I have diabetes (self-reported)"))
    password = PasswordField(
        _l("Password"),
        validators=[DataRequired(), Length(min=8, max=128)],
    )
    confirm_password = PasswordField(
        _l("Confirm password"),
        validators=[DataRequired(), EqualTo("password", message=_l("Passwords must match."))],
    )
    submit = SubmitField(_l("Register as Patient"))


class DoctorRegisterForm(FlaskForm):
    """Doctor registration form (creates a pending account for manual admin approval)."""

    full_name = StringField(_l("Full name"), validators=[DataRequired(), Length(min=2, max=150)])
    email = StringField(_l("Email address"), validators=[DataRequired(), Email(), Length(max=255)])
    phone = StringField(_l("Phone number (optional)"), validators=[Optional(), Length(max=20)])
    registration_number = StringField(
        _l("Medical registration number"),
        validators=[DataRequired(), Length(min=3, max=100)],
    )
    medical_council = StringField(
        _l("State / National medical council"),
        validators=[Optional(), Length(max=150)],
    )
    specialization = SelectField(
        _l("Specialization"),
        choices=[
            ("Ophthalmology", _l("Ophthalmology")),
            ("Diabetology", _l("Diabetology")),
            ("Endocrinology", _l("Endocrinology")),
            ("Internal Medicine", _l("Internal Medicine")),
            ("General Practice", _l("General Practice")),
        ],
        validators=[DataRequired()],
    )
    hospital_or_clinic = StringField(
        _l("Hospital or clinic name"),
        validators=[Optional(), Length(max=200)],
    )
    city = StringField(_l("City"), validators=[Optional(), Length(max=100)])
    state = StringField(_l("State / UT"), validators=[Optional(), Length(max=100)])
    password = PasswordField(
        _l("Password"),
        validators=[DataRequired(), Length(min=8, max=128)],
    )
    confirm_password = PasswordField(
        _l("Confirm password"),
        validators=[DataRequired(), EqualTo("password", message=_l("Passwords must match."))],
    )
    submit = SubmitField(_l("Submit Doctor Registration"))
