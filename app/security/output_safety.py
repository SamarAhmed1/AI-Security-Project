"""Deterministic helpers for the R5 output-sink boundary.

These helpers do not authorize business actions. They only bound and encode
untrusted text before it is used by a specific downstream sink.
"""

from __future__ import annotations

import html
import re


_CRLF = re.compile(r"[\r\n]+")
_RAW_HTML = re.compile(r"<[^>]*>", re.IGNORECASE)


def escape_for_html(value: str, *, max_length: int) -> str:
    """Bound and HTML-escape untrusted text for a text/attribute context.

    This function is an encoding helper, not an authorization mechanism. The
    caller remains responsible for placing the result in the correct context.
    """
    if max_length < 0:
        raise ValueError("max_length must be non-negative")
    return html.escape(value[:max_length], quote=True)


def sanitize_email_excerpt(value: str, *, max_length: int = 300) -> str:
    """Prepare an untrusted excerpt for a fixed HTML-email template.

    The notification adapter must still choose the recipient, subject, and
    template. This function only handles the attacker-controlled excerpt.
    """
    value = _CRLF.sub(" ", value)
    return escape_for_html(value, max_length=max_length)


def reject_raw_html(value: str, *, max_length: int = 4000) -> str:
    """Bound plain-text agent output and reject raw HTML-looking markup."""
    bounded = value[:max_length]
    if _RAW_HTML.search(bounded):
        raise ValueError("Raw HTML is not allowed in agent output.")
    return bounded
