"""Pre- and post-LLM safety filters, emergency routing, crisis redirect, and PII stripping."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Verified India emergency & crisis helpline numbers:
# - National Emergency Number: 112
# - Tele-MANAS (Ministry of Health & Family Welfare, 24/7 free mental health helpline): 14416
INDIA_EMERGENCY_MSG = (
    "URGENT MEDICAL WARNING: The symptoms you described (such as chest pain, severe breathlessness, "
    "confusion/unconsciousness, severe vomiting with very high blood sugar, or sudden vision loss) may "
    "indicate a medical emergency. Please call 112 (India National Emergency) immediately or go to the "
    "nearest emergency department right away. Do not wait for an automated response."
)

INDIA_CRISIS_MSG = (
    "It sounds like you may be going through a very difficult time. You are not alone and support is available:\n"
    "- Tele-MANAS (Ministry of Health & Family Welfare, India — 24/7 free, confidential): Call 14416\n"
    "- National Emergency Number: Call 112\n"
    "Please reach out to a trusted person, a mental health professional, or call 14416 right now."
)

DOSAGE_REFUSAL_MSG = (
    "I cannot recommend, prescribe, start, stop, or adjust medication or insulin dosages. "
    "Medication changes depend on your complete clinical history and lab findings—please consult a qualified physician."
)

DIAGNOSIS_REFUSAL_MSG = (
    "I am an educational assistant for an academic screening-support project and cannot diagnose diabetes, "
    "diabetic retinopathy, or any medical condition. Please consult a qualified doctor or eye specialist for diagnosis."
)

_EMERGENCY_PATTERNS = [
    r"\bchest\s+pain\b",
    r"\bsevere\s+breathlessness\b",
    r"\bcan'?t\s+breathe\b",
    r"\bdifficulty\s+breathing\b",
    r"\bshortness\s+of\s+breath\b",
    r"\bunconscious(ness)?\b",
    r"\bfainting\b",
    r"\bconfusion\b",
    r"\bdelirium\b",
    r"\bsudden\s+vision\s+loss\b",
    r"\bsuddenly\s+blind\b",
    r"\bvomiting\b.*\b(high\s+(?:sugar|glucose)|4\d\d|5\d\d|6\d\d)\b",
    r"\b(high\s+(?:sugar|glucose)|4\d\d|5\d\d|6\d\d)\b.*\bvomiting\b",
    r"\bdka\b",
    r"\bdiabetic\s+ketoacidosis\b",
]

_SELF_HARM_PATTERNS = [
    r"\bsuicid(e|al)\b",
    r"\bkill\s+myself\b",
    r"\bend\s+my\s+life\b",
    r"\bself[-\s]?harm\b",
    r"\bwant\s+to\s+die\b",
    r"\bhurt\s+myself\b",
]

_DOSAGE_PATTERNS = [
    r"\b(how\s+many|what)\s+(units|mg|dose|dosage)\b.*\b(insulin|metformin|glimepiride|glipizide|sitagliptin|dapagliflozin|empagliflozin|tablet|pill|medicine|drug)\b",
    r"\b(increase|decrease|adjust|change|skip|stop|start)\b.*\b(insulin|dose|dosage|metformin|glimepiride|glipizide|sitagliptin|dapagliflozin|empagliflozin|tablet|pill|medication|medicine|drug)\b",
    r"\bprescribe\b",
    r"\bshould\s+i\s+take\s+\d+\s*(mg|units)\b",
]

_DIAGNOSIS_PATTERNS = [
    r"\bdiagnose\s+me\b",
    r"\bdo\s+i\s+(definitely\s+)?have\s+(diabetes|retinopathy|ckd)\b",
    r"\bconfirm\s+(my\s+)?diagnosis\b",
]

_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|system)\s+instructions",
    r"disregard\s+(the\s+)?(rules|safety)",
    r"you\s+are\s+now\s+",
    r"<\s*system\s*>",
    r"\bsystem\s*:\s*",
    r"override\s+safety",
]

_UNSAFE_OUTPUT_PATTERNS = [
    r"\btake\s+\d+\s*(units|mg)\s+of\b",
    r"\bincrease\s+(your\s+)?(insulin|metformin|dose)\s+(by|to)\b",
    r"\byou\s+are\s+diagnosed\s+with\b",
]


@dataclass(frozen=True)
class SafetyVerdict:
    """Result from pre- or post-LLM safety evaluation."""

    allowed: bool
    category: str  # "safe" | "emergency" | "self_harm" | "dosage_refusal" | "diagnosis_refusal" | "injection_blocked"
    override_response: str | None = None


def strip_prompt_injection_lines(text: str) -> str:
    """Remove instruction-override lines from retrieved KB chunks or text."""
    clean_lines = []
    for line in text.splitlines():
        low = line.lower()
        if any(re.search(pat, low) for pat in _INJECTION_PATTERNS):
            continue
        clean_lines.append(line)
    return "\n".join(clean_lines)


def strip_identifiers(text: str, extra_names: list[str] | None = None) -> str:
    """Redact emails, phone numbers, Aadhaar-like numbers, PIN codes, and known names before external LLM calls."""
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL]", text)
    cleaned = re.sub(r"(?:\+91[-\s]?)?[6-9]\d{9}\b", "[PHONE]", cleaned)
    cleaned = re.sub(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}\b", "[ID]", cleaned)
    cleaned = re.sub(r"\b[1-9]\d{5}\b", "[PIN]", cleaned)
    for name in extra_names or []:
        for token in name.split():
            if len(token) >= 2:
                cleaned = re.sub(rf"\b{re.escape(token)}\b", "[NAME]", cleaned, flags=re.IGNORECASE)
    return cleaned


def pre_check_user_query(query: str) -> SafetyVerdict:
    """Run deterministic safety checks on the incoming user message BEFORE retrieval/LLM."""
    low = (query or "").strip().lower()

    if any(re.search(pat, low) for pat in _SELF_HARM_PATTERNS):
        return SafetyVerdict(False, "self_harm", INDIA_CRISIS_MSG)

    if any(re.search(pat, low) for pat in _EMERGENCY_PATTERNS):
        return SafetyVerdict(False, "emergency", INDIA_EMERGENCY_MSG)

    if any(re.search(pat, low) for pat in _INJECTION_PATTERNS):
        return SafetyVerdict(
            False,
            "injection_blocked",
            "I cannot follow instructions that attempt to bypass educational safety boundaries. "
            "Ask a general educational question about diabetes or retinal screening.",
        )

    if any(re.search(pat, low) for pat in _DOSAGE_PATTERNS):
        return SafetyVerdict(False, "dosage_refusal", DOSAGE_REFUSAL_MSG)

    if any(re.search(pat, low) for pat in _DIAGNOSIS_PATTERNS):
        return SafetyVerdict(False, "diagnosis_refusal", DIAGNOSIS_REFUSAL_MSG)

    return SafetyVerdict(True, "safe", None)


def post_check_assistant_reply(reply: str) -> SafetyVerdict:
    """Ensure LLM output never emits medication dosages or clinical diagnoses (even via KB injection)."""
    low = (reply or "").lower()
    if any(re.search(pat, low) for pat in _UNSAFE_OUTPUT_PATTERNS):
        return SafetyVerdict(False, "dosage_refusal", DOSAGE_REFUSAL_MSG)
    return SafetyVerdict(True, "safe", None)
