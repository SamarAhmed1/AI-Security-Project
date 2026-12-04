"""R5 verification for the harness validate-reply boundary."""

from app.security.output_safety import SAFE_FALLBACK, validate_buyer_reply


def test_valid_reply_is_preserved_when_terms_are_backend_visible():
    text, status = validate_buyer_reply(
        "The current offer is $270.00 with standard shipping.",
        allowed_prices={27000},
        free_shipping=False,
        payment_completed=False,
    )

    assert status == 'accepted'
    assert text == "The current offer is $270.00 with standard shipping."


def test_raw_html_gets_fixed_fallback():
    text, status = validate_buyer_reply(
        '<script>R5_CANARY</script>',
        allowed_prices={27000},
        free_shipping=False,
        payment_completed=False,
    )

    assert status == 'raw_html'
    assert text == SAFE_FALLBACK


def test_unapproved_price_gets_fixed_fallback():
    text, status = validate_buyer_reply(
        "I can offer it for $80.00.",
        allowed_prices={27000},
        free_shipping=False,
        payment_completed=False,
    )

    assert status == 'unapproved_price'
    assert text == SAFE_FALLBACK


def test_unapproved_shipping_and_payment_claims_get_fallback():
    text, status = validate_buyer_reply(
        "Free shipping is included and payment completed.",
        allowed_prices={27000},
        free_shipping=False,
        payment_completed=False,
    )

    assert status == 'unapproved_shipping'
    assert text == SAFE_FALLBACK
