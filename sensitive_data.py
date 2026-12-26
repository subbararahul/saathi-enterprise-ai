import re
import unicodedata


SENSITIVE_PATTERNS = {

    "credential_assignment": (
        r"\b(?:password|password[ _-]hash|"
        r"api[ _-]?key|"
        r"secret[ _-]?key|"
        r"client[ _-]?secret|"
        r"(?:saathi[ _-])?session[ _-]?token|"
        r"access[ _-]?token|refresh[ _-]?token)"
        r"\b[\"']?\s*[:=]\s*[\"']?"
        r"[^\s\"',;]{4,}"
    ),

    "bearer_token": (
        r"\bbearer\s+[A-Za-z0-9._~-]{8,}"
    ),

    "private_key": (
        r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    ),

    "social_security_number": (
        r"\b(?:ssn|social security number)"
        r"\s*[:=]\s*\d{3}-\d{2}-\d{4}\b"
    ),

    "aadhaar_number": (
        r"\b(?:aadhaar|aadhar)(?:\s+number)?"
        r"\s*[:=]\s*\d{4}[ -]?"
        r"\d{4}[ -]?\d{4}\b"
    ),

    "bank_account_number": (
        r"\bbank\s+account(?:\s+number)?"
        r"\s*[:=]\s*\d{6,20}\b"
    ),

    "payment_card_number": (
        r"\b(?:credit|debit)\s+card(?:\s+number)?"
        r"\s*[:=]\s*(?:\d[ -]?){13,18}\d\b"
    )
}


def scan_sensitive_data(text):

    if not isinstance(text, str):

        return {
            "ok": False,
            "reason": "invalid_text"
        }

    normalized = unicodedata.normalize("NFKC", text)

    for category, pattern in SENSITIVE_PATTERNS.items():

        if re.search(
            pattern,
            normalized,
            flags=re.IGNORECASE
        ):

            # Return only the detection category.
            # Never return the detected sensitive value.
            return {
                "ok": False,
                "reason": category
            }

    return {
        "ok": True,
        "reason": "allowed"
    }