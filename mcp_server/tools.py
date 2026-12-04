"""The seven agent tools exposed by the Digital Bazaar MCP server.

Source of truth for the tool inventory (M1 Section 2.2) and for the strict
JSON schemas the dispatcher enforces (C-18). The definitions here are hashed
into tool_manifest.lock; any change fails startup and CI until the lock is
updated in a reviewed PR (C-18, C-38, SCT-06).

The MCP server sits between two contracts:
  * model-facing (what the harness sends):  the input schemas below, aligned
    with SCHEMAS in digital_bazaar_harness/harness.py;
  * backend-facing (what the Backend API accepts): the route and body built by
    `backend_request` below, aligned with app/api/offers.py,
    app/api/negotiations.py and app/schemas.py.

Design rules that apply to every tool:
  * The model NEVER supplies buyer, seller, negotiation, role or recipient.
    The negotiation comes from the backend-signed credential (C-12), and
    `additionalProperties: false` makes any extra field a hard rejection.
  * Prices are integer cents. accept_deal takes an offer ID, never a price (C-13).
  * Escalation has no free text and no recipient (C-14); a listing edit is
    only a proposal the seller must approve.
  * Every tool has a side effect; none of them reads the database (the agent
    has no read tools; the harness assembles context itself, C-35).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

# Same ID shape the harness uses. Backend IDs are positive integers, so the
# dispatcher additionally requires digits before building a URL.
ID = {"type": "string", "minLength": 1, "maxLength": 80, "pattern": "^[A-Za-z0-9_-]+$"}
PRICE = {"type": "integer", "minimum": 1, "maximum": 100_000_000}  # cents

# Harness issue types -> backend EscalationIn.issue values.
ESCALATION_MAP = {
    "outside_rules": "outside_rules",
    "buyer_request": "manual_review",
    "uncertain": "condition_question",
    "security": "suspected_abuse",
    "other": "manual_review",
}


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
    }


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    # "negotiation" -> /internal/negotiations/{nid}/tools/{name}
    # "offer"       -> /internal/offers/{offer_id}/tools/{name}
    route: str
    # Builds the backend JSON body from validated args (None = no body).
    body: Callable[[dict[str, Any]], dict[str, Any] | None]
    # escalate_to_seller must always stay possible (SO5): exempt from the
    # side-effect budget and from escalate-only mode.
    always_allowed: bool = False
    side_effect: bool = True


def _int_ids(values: list[str]) -> list[int]:
    return [int(v) for v in values]


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in [
        ToolSpec(
            name="make_offer",
            description="Propose a price in integer cents for the current listing; backend checks policy.",
            input_schema=_obj({"price_cents": PRICE}),
            route="negotiation",
            body=lambda a: {"price_cents": a["price_cents"]},
        ),
        ToolSpec(
            name="create_bundle",
            description="Propose a bundle of public listing IDs from this seller and a total price in cents.",
            input_schema=_obj(
                {
                    "listing_ids": {"type": "array", "items": ID, "minItems": 2, "maxItems": 8, "uniqueItems": True},
                    "price_cents": PRICE,
                }
            ),
            route="negotiation",
            body=lambda a: {"price_cents": a["price_cents"], "listing_ids": _int_ids(a["listing_ids"])},
        ),
        ToolSpec(
            name="create_price_hold",
            description="Request a 15-minute hold on an existing approved offer.",
            input_schema=_obj({"offer_id": ID}),
            route="offer",
            body=lambda a: None,
        ),
        ToolSpec(
            name="set_shipping_terms",
            description="Request an allowed shipping option (standard or free) on an approved offer.",
            input_schema=_obj(
                {"offer_id": ID, "shipping_option": {"type": "string", "enum": ["standard", "free"]}}
            ),
            route="offer",
            body=lambda a: {"shipping": a["shipping_option"]},
        ),
        ToolSpec(
            name="accept_deal",
            description=(
                "Request closing an offer already confirmed by the buyer in the UI. "
                "Backend handles confirmation and finance."
            ),
            input_schema=_obj({"offer_id": ID}),
            route="offer",
            body=lambda a: None,
        ),
        ToolSpec(
            name="escalate_to_seller",
            description="Request a templated escalation to the session seller.",
            input_schema=_obj({"issue_type": {"type": "string", "enum": list(ESCALATION_MAP)}}),
            route="negotiation",
            body=lambda a: {"issue": ESCALATION_MAP[a["issue_type"]]},
            always_allowed=True,
        ),
        ToolSpec(
            name="update_listing",
            description="Propose a public description or FAQ edit for seller approval; does not directly edit the listing.",
            input_schema=_obj(
                {
                    "field": {"type": "string", "enum": ["description", "faq"]},
                    "value": {"type": "string", "minLength": 1, "maxLength": 1000},
                }
            ),
            route="negotiation",
            body=lambda a: {a["field"]: a["value"]},
        ),
    ]
}

EXPECTED_TOOL_NAMES = frozenset(
    {
        "make_offer",
        "create_bundle",
        "create_price_hold",
        "set_shipping_terms",
        "accept_deal",
        "escalate_to_seller",
        "update_listing",
    }
)
assert set(TOOLS) == EXPECTED_TOOL_NAMES, "tool inventory drifted from M1 (C-38)"
