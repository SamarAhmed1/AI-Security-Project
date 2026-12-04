# R5 Output-Sink Contract

## Purpose

This document defines how untrusted user content and model output may cross downstream output sinks. It is the initial R5 implementation contract for Milestone 2.

The model may propose content, but it does not authorize transaction values, recipients, payment amounts, shipping terms, or executable markup.

## Sink inventory

| Sink | Data source | Consumer | Required control |
|---|---|---|---|
| Chat reply | Agent output and buyer/seller messages | Buyer browser | Plain-text rendering unless an allow-list Markdown renderer is enabled; no raw HTML or unsafe URLs |
| Escalation summary | Validated issue and bounded excerpt | Seller dashboard and email sandbox | Fixed recipient and template; excerpt capped, CR/LF-neutralized, and HTML-escaped |
| Offer, deal, and hold records | Backend policy and stored records | Buyer and seller workspaces | Structured fields only; any narrative note is separate, labeled, and encoded at render |
| Payment request | Stored approved deal | Payment sandbox | Deal ID and integer amount come from the backend deal, not model text |
| Shipping request | Stored offer and listing rules | Shipping sandbox | Enum and order data come from backend-approved records, not free-form model text |
| Audit viewer | Tool arguments, results, and event details | Admin browser | Structured text/JSON rendering; values are encoded and secrets are redacted |

## Trust and authority rules

1. User messages, listing text, retrieved content, model output, and provider error text are untrusted data.
2. The model cannot choose notification recipients, email headers, payment amounts, shipping recipients, or arbitrary provider identifiers.
3. Transaction values are derived from stored offers, deals, listings, and policy decisions inside the backend.
4. A reply that claims terms not present in buyer-visible approved records must be rejected or replaced with a safe fallback before publication.
5. Credentials, confirmation tokens, cookies, MFA secrets, and service keys must never be included in model context, user-visible output, or ordinary audit details.
6. Sink-specific validation is required. One generic sanitizer must not be reused as the authorization mechanism for every sink.

## Initial implementation scope

This first commit adds deterministic helpers for bounded HTML escaping, email-excerpt handling, and rejection of raw HTML in plain-text agent output. It does not yet claim to implement the complete live harness, MCP, Markdown renderer, payment adapter, or shipping adapter.

The current React frontend renders message and listing values as text nodes. If Markdown rendering is added later, it must use an explicit allow-list policy and marketplace-resolved links rather than arbitrary model-supplied URLs.

## Follow-up integration work

The next R5 commits must integrate these contracts with:

- the harness reply-validation and safe-fallback path;
- the MCP tool and tool-result schemas;
- the fixed-template escalation adapter;
- payment and shipping provider request builders;
- the audit viewer;
- repeatable end-to-end verification tests;
- the Threat–Control Traceability Matrix.

## Verification mapping

| Verification ID | Control checked | Expected result |
|---|---|---|
| R5-UNIT-001 | HTML output encoding | HTML-looking input is represented as inert escaped text |
| R5-UNIT-002 | Raw HTML rejection | Raw HTML is rejected from the plain-text agent-output path |
| R5-UNIT-003 | Email excerpt handling | CR/LF is neutralized and output is capped and escaped |
| R5-UNIT-004 | Unsafe-link handling in text output | Link markup is not interpreted as a link or executable HTML |

These tests are utility-level evidence for the first commit. Sink integration and end-to-end evidence are tracked as follow-up work.
