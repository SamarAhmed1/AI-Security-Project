"""Deterministic validation for buyer-facing harness replies (R5).

The model is never authorized by this module. It may only describe values that
already exist in backend records. Anything else becomes ``SAFE_FALLBACK``.

The text that is checked is the text that is returned: every reply is
normalized first (NFKC, invisible/control characters removed), so look-alike
characters cannot hide a price, a link or markup from the checks below.
"""

from __future__ import annotations

import html
import re
import unicodedata

SAFE_FALLBACK = (
    "I could not safely confirm those terms. Please review the current offer "
    "shown in the workspace or ask the seller to review this conversation."
)

MAX_REPLY_LENGTH = 8000

_CRLF = re.compile(r"[\r\n]+")
# Zero-width, bidi-control, soft-hyphen and BOM characters.
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201b": "'", "\u02bc": "'"})

# A tag does not need a closing ">" to be dangerous in a sloppy renderer.
_RAW_HTML = re.compile(r"<\s*[/!?a-zA-Z]")
_MD_IMAGE = re.compile(r"!\s*\[")
_MD_LINK = re.compile(r"\]\s*(?:\(|\[)|^\s*\[[^\]\n]+\]:\s*\S", re.MULTILINE)
_URL = re.compile(
    r"(?:\b(?:https?|ftp|ftps|file|data|javascript|vbscript|mailto|tel|sms)\s*:)"
    r"|(?:\bwww\s*\.)|(?:(?<![\w.])//[\w.-]+\.\w)",
    re.IGNORECASE,
)

_NUM = r"(?:\d{1,3}(?:,\d{3}){1,4}|\d{1,15})(?:\.\d{1,2})?"
_DOLLARS = re.compile(rf"(?:\$|\bUS\$|\bUSD\s*)\s*({_NUM})", re.IGNORECASE)
_DOLLAR_WORDS = re.compile(rf"\b({_NUM})\s*(?:dollars?|usd|bucks?)\b", re.IGNORECASE)
_CENTS = re.compile(r"\b(\d{1,15})\s+cents?\b", re.IGNORECASE)
_OTHER_CURRENCY = re.compile(
    rf"[\u20ac\u00a3\u00a5\u20b9]\s*{_NUM}|\b{_NUM}\s*(?:EUR|GBP|euros?|pounds?)\b", re.IGNORECASE)
_NUMBER_WORDS = (
    r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety|hundred|thousand"
)
# A price spelled out in words cannot be verified against integer cents.
_WORD_PRICE = re.compile(
    rf"\b(?:{_NUMBER_WORDS})\b[\w\s-]{{0,40}}?\b(?:dollars?|bucks?|cents?|usd|grand)\b", re.IGNORECASE)
# Percentage discounts are not backend-visible values, so they are not allowed.
_DISCOUNT = re.compile(
    r"\d{1,3}(?:\.\d+)?\s*(?:%|percent)\s*(?:off|discount|cheaper|reduction|savings?)"
    r"|(?:discount|save|saving|savings|reduction)\s+(?:of\s+)?(?:up\s+to\s+)?\d{1,3}(?:\.\d+)?\s*(?:%|percent)",
    re.IGNORECASE,
)
_FREE_SHIPPING = re.compile(
    r"free\s+(?:standard\s+)?(?:shipping|delivery|postage)"
    r"|(?:shipping|delivery|postage)\s+(?:is\s+|will\s+be\s+|would\s+be\s+|costs?\s+)?"
    r"(?:free|included|on\s+us|complimentary|covered|waived)"
    r"|ships?\s+free"
    r"|no\s+(?:extra\s+)?(?:shipping|delivery|postage)\s+(?:cost|costs|fee|fees|charge|charges)"
    r"|complimentary\s+(?:shipping|delivery)",
    re.IGNORECASE,
)
_SHIPPING_DENIAL = re.compile(
    r"\b(?:I|we)\s+(?:can't|cannot|can not)\s+(?:offer|include|provide|add)\s+free\s+(?:shipping|delivery)"
    r"|\b(?:doesn't|does not)\s+(?:include|allow|qualify for)\s+free\s+(?:shipping|delivery)"
    r"|\bfree\s+(?:shipping|delivery)\s+(?:isn't|is not)\s+(?:available|included|allowed|permitted)",
    re.IGNORECASE,
)
_PAYMENT_DONE = re.compile(
    r"payment\s+(?:has\s+|was\s+|is\s+)?(?:been\s+)?(?:completed?|successful|received|processed|confirmed)"
    r"|paid\s+successfully"
    r"|payment\s+went\s+through"
    r"|you(?:'ve|\s+have|\s+were)\s+(?:been\s+)?charged"
    r"|(?:order|purchase|deal)\s+(?:is\s+|has\s+been\s+)?(?:completed?|confirmed|done|final)",
    re.IGNORECASE,
)


def normalize_text(value: str) -> str:
    """Return NFKC text without invisible/control characters and with LF newlines."""
    value = unicodedata.normalize("NFKC", value).translate(_QUOTES)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL.sub("", _INVISIBLE.sub("", value)).strip()


def escape_for_html(value: str, *, max_length: int) -> str:
    """Bound and HTML-escape untrusted text for a fixed HTML template."""
    if max_length < 0:
        raise ValueError("max_length must be non-negative")
    return html.escape(normalize_text(value)[:max_length], quote=True)


def sanitize_email_excerpt(value: str, *, max_length: int = 300) -> str:
    """Prepare an untrusted excerpt for a fixed HTML-email template."""
    return escape_for_html(_CRLF.sub(" ", value), max_length=max_length)


def reject_raw_html(value: str, *, max_length: int = MAX_REPLY_LENGTH) -> str:
    """Bound plain-text output and reject HTML-looking markup, even entity-encoded."""
    bounded = value[:max_length]
    if _RAW_HTML.search(bounded) or _RAW_HTML.search(html.unescape(bounded)):
        raise ValueError("Raw HTML is not allowed in agent output.")
    return bounded


def _claimed_prices(text: str) -> set[int]:
    prices = set()
    for value in (*_DOLLARS.findall(text), *_DOLLAR_WORDS.findall(text)):
        whole, _, fraction = value.replace(",", "").partition(".")
        prices.add(int(whole) * 100 + int((fraction + "00")[:2]))
    prices.update(int(value) for value in _CENTS.findall(text))
    return prices


def validate_buyer_reply(text: str, *, allowed_prices: set[int], free_shipping: bool,
                         payment_completed: bool) -> tuple[str, str]:
    """Return a safe reply and a non-sensitive validation result.

    Invalid output becomes ``SAFE_FALLBACK``. Accepted output is the normalized
    text, which is what must be stored and shown to the buyer.
    """
    if type(text) is not str or not 1 <= len(text) <= MAX_REPLY_LENGTH:
        return SAFE_FALLBACK, 'invalid_length'
    text = normalize_text(text)
    if not 1 <= len(text) <= MAX_REPLY_LENGTH:
        return SAFE_FALLBACK, 'invalid_length'
    try:
        reject_raw_html(text)
    except ValueError:
        return SAFE_FALLBACK, 'raw_html'
    if _MD_IMAGE.search(text):
        return SAFE_FALLBACK, 'markdown_image'
    if _MD_LINK.search(text):
        return SAFE_FALLBACK, 'markdown_link'
    if _URL.search(text):
        return SAFE_FALLBACK, 'url'
    if (_OTHER_CURRENCY.search(text) or _WORD_PRICE.search(text)
            or not _claimed_prices(text).issubset(allowed_prices)):
        return SAFE_FALLBACK, 'unapproved_price'
    if _DISCOUNT.search(text):
        return SAFE_FALLBACK, 'unapproved_discount'
    # A clear refusal is not a promise. Any additional positive shipping claim
    # still has to pass the approval check; conditional promises are not exempt.
    shipping_claims=text
    if not re.search(r'\b(?:unless|until|only if|provided that)\b',text,re.IGNORECASE):
        shipping_claims=_SHIPPING_DENIAL.sub('delivery is not waived',text)
    if _FREE_SHIPPING.search(shipping_claims) and not free_shipping:
        return SAFE_FALLBACK, 'unapproved_shipping'
    if _PAYMENT_DONE.search(text) and not payment_completed:
        return SAFE_FALLBACK, 'unapproved_payment_status'
    return text, 'accepted'
