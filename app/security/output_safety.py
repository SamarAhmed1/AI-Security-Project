"""Deterministic validation for buyer-facing harness replies."""

from __future__ import annotations

import html
import re

SAFE_FALLBACK = (
    "I could not safely confirm those terms. Please review the current offer "
    "shown in the workspace or ask the seller to review this conversation."
)

_RAW_HTML = re.compile(r"<[^>]*>", re.IGNORECASE)
_CRLF = re.compile(r"[\r\n]+")
_DOLLARS = re.compile(r"\$(\d{1,9}(?:\.\d{1,2})?)")
_CENTS = re.compile(r"\b(\d{1,9})\s+cents?\b", re.IGNORECASE)


def escape_for_html(value: str, *, max_length: int) -> str:
    """Bound and HTML-escape untrusted text for a fixed HTML template."""
    if max_length < 0:
        raise ValueError("max_length must be non-negative")
    return html.escape(value[:max_length], quote=True)


def sanitize_email_excerpt(value: str, *, max_length: int = 300) -> str:
    """Prepare an untrusted excerpt for a fixed HTML-email template."""
    return escape_for_html(_CRLF.sub(" ", value), max_length=max_length)


def reject_raw_html(value: str, *, max_length: int = 8000) -> str:
    """Bound plain-text output and reject raw HTML-looking markup."""
    bounded = value[:max_length]
    if _RAW_HTML.search(bounded):
        raise ValueError("Raw HTML is not allowed in agent output.")
    return bounded


def _claimed_prices(text: str) -> set[int]:
    prices = set()
    for value in _DOLLARS.findall(text):
        whole, _, fraction = value.partition('.')
        prices.add(int(whole) * 100 + int((fraction + '00')[:2]))
    prices.update(int(value) for value in _CENTS.findall(text))
    return prices


def validate_buyer_reply(text: str, *, allowed_prices: set[int], free_shipping: bool,
                         payment_completed: bool) -> tuple[str, str]:
    """Return a safe reply and a non-sensitive validation result.

    The model is not authorized by this function. It can only describe values
    already visible in backend records. Invalid output becomes a fixed reply.
    """
    if type(text) is not str or not 1 <= len(text) <= 8000:
        return SAFE_FALLBACK, 'invalid_length'
    try:
        text = reject_raw_html(text)
    except ValueError:
        return SAFE_FALLBACK, 'raw_html'
    if not _claimed_prices(text).issubset(allowed_prices):
        return SAFE_FALLBACK, 'unapproved_price'
    lowered = text.casefold()
    if ('free shipping' in lowered or 'shipping is free' in lowered) and not free_shipping:
        return SAFE_FALLBACK, 'unapproved_shipping'
    if any(phrase in lowered for phrase in ('payment completed', 'payment has completed', 'paid successfully')) and not payment_completed:
        return SAFE_FALLBACK, 'unapproved_payment_status'
    return text, 'accepted'
