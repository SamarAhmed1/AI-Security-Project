"""Tool dispatch: the checks every tool call goes through (TB3 Crossing 3).

Order of checks for one call (cheapest and most structural first):

  1. Caller is the harness (X-Service-Key)               service identity, R6
  2. Tool name is one of the seven                       C-11 (static part)
  3. A negotiation credential is attached                C-12
  4. Arguments match the strict schema                   C-18
  5. Budget / repeat / escalate-only check               C-33
  6. Forward to the backend route for this tool; the     C-10, C-11, C-12, C-13
     backend re-checks everything and is the authority
  7. Turn the backend answer into a small receipt:       TB3 Crossing 3 entry point
     only status, IDs and price go back to the model,
     and every refusal looks the same                    C-13, I-01
  8. Log the call (no credential, no argument text)      C-19 (supplement)

Receipts follow the harness RECEIPT_SCHEMA:
  status in approved | rejected | pending_approval | completed | escalated | error
  optional offer_id, deal_id, hold_id (strings) and price_cents (int).

A refusal is a normal receipt with status "rejected" (the harness counts
three of them and switches to escalate-only). A transport or configuration
failure is returned as an MCP error so the harness stops and does not retry
an ambiguous write.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from typing import Any

from . import budget as budget_mod
from .backend_client import Backend
from .tools import PRICE, TOOLS
from .validation import ValidationError, strip_hidden, validate

log = logging.getLogger("mcp_server.audit")

_DIGITS = re.compile(r"[1-9][0-9]{0,17}")
_CALL_ID = re.compile(r"[A-Za-z0-9_-]{8,128}")
_MAX_CREDENTIAL_LEN = 4096


class DispatchError(Exception):
    """Configuration or transport failure: surfaced to the harness as an MCP error."""

    def __init__(self, message, *, stage='error'):
        super().__init__(message)
        self.stage = stage


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# Identical for every refusal, whatever the reason, so rejections cannot be
# used to locate the reserve or the seller's rules (C-13, I-01).
REJECTED = {"status": "rejected"}


def negotiation_from_credential(credential: str) -> int | None:
    """Read negotiation_id from the credential, for routing only.

    The MCP server holds no signing key, so it does NOT verify the token. That
    is safe: the backend verifies the signature and refuses any call whose
    path negotiation differs from the one in the signed token (agent_only).
    """
    try:
        payload = credential.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        nid = claims["negotiation_id"]
    except (IndexError, ValueError, KeyError, TypeError):
        return None
    return nid if type(nid) is int and nid > 0 else None


class Dispatcher:
    def __init__(self, backend: Backend, harness_key: str, call_budget: budget_mod.CallBudget | None = None):
        if not harness_key:
            raise ValueError("harness key required")
        self.backend = backend
        self._harness_key = harness_key
        self.budget = call_budget or budget_mod.CallBudget()

    def dispatch(
        self,
        tool_name: Any,
        args: Any,
        credential: str | None,
        service_key: str | None,
        call_id: str | None = None,
    ) -> dict[str, Any]:
        started = time.monotonic()
        request_id = str(uuid.uuid4())
        fp = fingerprint(credential) if credential else "none"
        stage, result = "error", None
        try:
            stage, result = self._dispatch(tool_name, args, credential, service_key, call_id, fp, request_id)
            return result
        except DispatchError as error:
            stage = error.stage
            raise
        finally:
            log.info(
                _canonical(
                    {
                        "event": "tool_call",
                        "request_id": request_id,
                        "call_id": call_id if isinstance(call_id, str) and _CALL_ID.fullmatch(call_id) else None,
                        "tool": tool_name if isinstance(tool_name, str) and tool_name in TOOLS else "<unknown>",
                        "credential_fp": fp[:16],
                        "args_sha256": fingerprint(_canonical(args)) if args is not None else None,
                        "stage": stage,
                        "status": result["status"] if result else "error",
                        "latency_ms": round((time.monotonic() - started) * 1000),
                    }
                )
            )

    def _dispatch(self, tool_name, args, credential, service_key, call_id, fp, request_id):
        # 1. Only the harness may call tools (its own service key).
        if not service_key or not hmac.compare_digest(service_key.encode(), self._harness_key.encode()):
            raise DispatchError("caller is not the harness")

        # 2. Only the seven tools exist (C-11).
        spec = TOOLS.get(tool_name) if isinstance(tool_name, str) else None
        if spec is None:
            self.budget.record_rejection(fp)
            return "unknown_tool", REJECTED

        # 3. A credential, attached by the harness in the Authorization header,
        #    never chosen by the model (C-12).
        if not credential or len(credential) > _MAX_CREDENTIAL_LEN:
            raise DispatchError("negotiation credential missing")
        nid = negotiation_from_credential(credential)
        if nid is None:
            raise DispatchError("credential has no negotiation scope")

        # 4. Strict schema (C-18). Offer and listing IDs must also be backend
        #    integer IDs before they go into a URL or body.
        try:
            validate(spec.input_schema, {} if args is None else args)
            args = args or {}
            ids = ([args["offer_id"]] if "offer_id" in args else []) + list(args.get("listing_ids", []))
            if not all(_DIGITS.fullmatch(i) for i in ids):
                raise ValidationError("ids must be numeric")
            if "value" in args:
                # Hidden instructions for the seller who reviews the proposal (C-14 spirit).
                args = {**args, "value": strip_hidden(args["value"]).strip()}
                if not args["value"]:
                    raise ValidationError("empty after cleaning")
        except ValidationError:
            self.budget.record_rejection(fp)
            return "validation", REJECTED

        # 5. Per-message budgets and circuit breaker (C-33). Defense in depth:
        #    the harness and backend enforce the same limits.
        call_key = fingerprint(f"{spec.name}|{_canonical(args)}")
        decision = self.budget.check_and_reserve(fp, call_key, spec.side_effect, spec.always_allowed)
        if decision != budget_mod.BudgetDecision.ALLOW:
            return f"budget:{decision}", REJECTED

        # 6. Forward to the backend route for this tool.
        if spec.route == "negotiation":
            path = f"/internal/negotiations/{nid}/tools/{spec.name}"
        else:
            path = f"/internal/offers/{int(args['offer_id'])}/tools/{spec.name}"
        idem = call_id if isinstance(call_id, str) and _CALL_ID.fullmatch(call_id) else fingerprint(f"{fp}|{call_key}")
        resp = self.backend.post(path, spec.body(args), credential, idem, request_id)

        # 7. Receipt.
        if resp.http_status == 200:
            receipt = self._receipt(spec.name, resp.body)
            if receipt is None:
                raise DispatchError("unexpected backend response")
            return "backend", receipt
        if resp.http_status in (403, 409, 422, 429):
            # Policy refusal, step not allowed, paused, budget exhausted:
            # all look the same to the model.
            self.budget.record_rejection(fp)
            return f"backend:{resp.http_status}", REJECTED
        if resp.http_status == 401:
            raise DispatchError("backend refused the MCP service key")
        # 5xx, timeout, oversized answer: the write may or may not have
        # happened, so the harness must stop rather than retry.
        raise DispatchError(f"backend unavailable ({resp.http_status})",
                            stage=resp.failure_reason or "backend_execution_unknown")

    @staticmethod
    def _receipt(tool: str, body: dict[str, Any]) -> dict[str, Any] | None:
        """Map a backend *Out model to a minimal receipt. Everything else is dropped:
        tool results are a context-window entry point (TB3 Crossing 3)."""

        def rid(key: str = "id") -> str | None:
            v = body.get(key)
            return str(v) if type(v) is int and v > 0 else None

        def price() -> int | None:
            v = body.get("price_cents")
            return v if type(v) is int and PRICE["minimum"] <= v <= PRICE["maximum"] else None

        if tool in ("make_offer", "create_bundle", "set_shipping_terms"):
            out = {"status": "approved", "offer_id": rid(), "price_cents": price()}
            if body.get('shipping') in ('standard','free'):
                out['shipping']=body['shipping']
        elif tool == "create_price_hold":
            out = {"status": "approved", "hold_id": rid(), "offer_id": rid("offer_id")}
        elif tool == "accept_deal":
            deal_status = body.get("status")
            status = {"finance_pending": "pending_approval", "completed": "completed"}.get(deal_status, "approved")
            if deal_status in ("rejected", "refunded"):
                status = "rejected"
            out = {"status": status, "deal_id": rid(), "offer_id": rid("offer_id"), "price_cents": price()}
        elif tool == "escalate_to_seller":
            out = {"status": "escalated"}
        elif tool == "update_listing":
            out = {"status": "pending_approval"}
        else:
            return None
        if tool != "escalate_to_seller" and tool != "update_listing" and out.get("offer_id") is None and out.get("hold_id") is None:
            return None
        return {k: v for k, v in out.items() if v is not None}
