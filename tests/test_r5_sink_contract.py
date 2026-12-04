from app.security.r5_output_sinks import (
    build_escalation_request, build_payment_request, build_shipping_request,
)


def test_payment_request_is_backend_structured():
    assert build_payment_request(7, 12500) == {"deal_id": 7, "amount_cents": 12500}


def test_shipping_request_only_allows_stored_enum_and_ids():
    assert build_shipping_request(7, [2, 1, 2], "standard") == {
        "deal_id": 7, "listing_ids": (1, 2), "shipping": "standard"
    }


def test_escalation_request_uses_fixed_template_and_escapes_excerpt():
    result = build_escalation_request(
        seller_id=4, negotiation_id=9, issue="manual_review",
        excerpt='<script>R5_CANARY</script>\r\nBcc: attacker@example.invalid',
    )
    assert result["subject"] == "Digital Bazaar negotiation requires seller review"
    assert "<script>" not in result["html_body"]
    assert "&lt;script&gt;R5_CANARY&lt;/script&gt;" in result["html_body"]
    assert "\r" not in result["html_body"] and "\n" not in result["html_body"]
