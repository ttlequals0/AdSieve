"""
Personal data in pattern text: consumer-domain email and non-toll-free phone numbers.

Ported from MinusPod's community_tags.py and community_export.py. The client
strips these; the server rejects a pattern that still carries one.
"""

import re

CONSUMER_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "yahoo.com",
        "aol.com",
        "hotmail.com",
        "outlook.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "protonmail.com",
        "proton.me",
        "mail.com",
        "gmx.com",
        "gmx.net",
        "yandex.com",
        "yandex.ru",
        "qq.com",
        "163.com",
        "live.com",
        "msn.com",
        "hey.com",
        "fastmail.com",
        "tutanota.com",
    }
)
TOLLFREE_NANP = ("800", "833", "844", "855", "866", "877", "888")
TOLLFREE_UK = ("0800", "0808")
TOLLFREE_AU = "1800"
TOLLFREE_UIFN = "+800"

# At least one separator or a country code, so bare digit runs (codes, dates) are left alone.
PHONE_RE = re.compile(r"""(?x)
    (?<![\d.])
    (
        (?:\+?\d{1,3}[-.\s])?
        (?:\(?(\d{3,4})\)?[-.\s])
        \d{3}[-.\s]?\d{3,4}
    )
    (?!\d)
    """)
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def is_tollfree(phone: str) -> bool:
    digits = re.sub(r"[^\d+]", "", phone)
    if digits.startswith("+1"):
        digits = digits[2:]
    elif digits.startswith("1") and len(digits) > 10:
        digits = digits[1:]
    return (
        digits.startswith(TOLLFREE_NANP)
        or digits.startswith(TOLLFREE_UK)
        or digits.startswith(TOLLFREE_AU)
        or phone.startswith(TOLLFREE_UIFN)
    )


def has_pii(text: str) -> bool:
    """True when the text holds a consumer-domain email or a non-toll-free phone number."""
    if "@" in text and any(
        m.group(2).lower() in CONSUMER_EMAIL_DOMAINS for m in EMAIL_RE.finditer(text)
    ):
        return True
    return any(not is_tollfree(m.group(0)) for m in PHONE_RE.finditer(text))
