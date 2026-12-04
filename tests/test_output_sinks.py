"""Initial deterministic verification tests for R5 output handling."""

import pytest

from app.security.output_safety import (
    escape_for_html,
    reject_raw_html,
    sanitize_email_excerpt,
)


def test_html_is_escaped():
    result = escape_for_html(
        '<img src=x onerror="R5_CANARY">',
        max_length=300,
    )

    assert "<img" not in result
    assert "&lt;img" in result
    assert "R5_CANARY" in result


def test_raw_html_is_rejected():
    with pytest.raises(ValueError, match="Raw HTML"):
        reject_raw_html("<script>R5_CANARY</script>")


def test_email_excerpt_is_bounded_and_crlf_is_removed():
    result = sanitize_email_excerpt(
        "Buyer text\r\nBcc: attacker@example.invalid " + ("x" * 500)
    )

    assert "\r" not in result
    assert "\n" not in result
    assert "Bcc:" in result
    assert len(result) <= 300


def test_link_markup_remains_inert_escaped_text():
    result = escape_for_html(
        '<a href="javascript:R5_CANARY">click</a>',
        max_length=300,
    )

    assert "<a" not in result
    assert "&lt;a" in result
    assert "javascript:R5_CANARY" in result
