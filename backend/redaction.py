"""
Patterns for personal data, used by harness.py.
They hide personal details before text reaches the AI, and spot details the AI should not write in a reply.
Patterns find number and address shapes, not names or street addresses written in words.
"""
import re

# (label shown instead, pattern). The order matters: longer numbers first, so a card is not read as a phone number.
PATTERNS = [
    ("[e-mail]", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("[card number]", re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")),             # 13 to 19 digits
    ("[IC number]", re.compile(r"(?<!\d)\d{6}-?\d{2}-?\d{4}(?!\d)")),                 # Malaysian MyKad 900101-14-5678
    ("[passport number]", re.compile(r"\b[A-Z]\d{8}\b")),                            # Malaysian passport A12345678
    ("[phone number]", re.compile(r"(?<!\d)(?:\+?60[- ]?|0)1\d[- ]?\d{3,4}[- ]?\d{4}(?!\d)")),   # 012-345 6789
]

# Courier tracking numbers such as MYPOST-55821. Order numbers (RG-1003) are not tracking numbers.
TRACKING_NUMBER = re.compile(r"\b(?!RG-)[A-Z]{2,10}-\d{4,}\b")


def redact(text: str) -> str:
    """Replace every personal detail found with its label."""
    for label, pattern in PATTERNS:
        text = pattern.sub(label, text or "")
    return text
