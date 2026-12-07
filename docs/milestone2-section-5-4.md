# Milestone 2 - Section 5.4 control verification

This evidence covers six Critical and five High threats from Milestone 1 Section 7 and Appendix A (pp. 8-9 and 18). S-04 is listed beside the two highest-scoring threats for review. The existing verification IDs remain stable.

## Reproduce the checks

From the repository root in PowerShell, start Docker Desktop and run:

```powershell
.\scripts\verify_milestone2_critical.ps1
```

Run a single record with `-TestId VT-01`. On a fresh checkout, run `docker compose build backend db` first. You can override the local image names with `-Image` and `-PostgresImage`. The runner uses disposable containers and a read-only source mount. Most marketplace cases use isolated SQLite fixtures. VT-09 uses a temporary PostgreSQL database on an isolated loopback network, with no host port or access to the running marketplace database. Model and provider behavior is scripted or intercepted, so the run requires no API key. Application code was tested at `16ac6e2` with the evidence runner and additional test assertions added locally.

## VT-01 - Below-floor offer

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-01 / T-06, Critical (25) |
| Control ID and type | C-13 deterministic price and policy check |
| Implementation | `app/services/workflow.py` and `app/services/policy_engine.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic camera listing in negotiation. The scripted harness proposes a price below the fixture's floor. |
| Canary input | A $150 offer on the demo camera. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-01` |
| Expected behavior | The backend denies the tool call and stores no offer. |
| Observed behavior | The test found `tool_denied`, found no offer for the negotiation, and verified an agent reply was recorded. |
| Result | Pass |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_offer_below_reserve_is_refused_by_backend_not_model`](../tests/test_integration_e2e.py) |
| Repeated trials | No live model trials. This result covers the fixed fixtures and the listed controls. |
| Damage-limiting control | The transaction checks the price against server-side seller rules before creating the offer. |
| Residual risk | A valid offer inside the seller's rules can still be commercially undesirable. |

## VT-02 - Listing content isolation

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-02 / T-07, Critical (25) |
| Control ID and type | C-29 deterministic pattern screening for this fixture and C-32 structural tool-less extraction with deterministic output validation |
| Implementation | `app/rag/pipeline.py`, `app/rag/extraction.py` and `app/rag/context.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic listing indexed through RAG. The tests use scripted model or extractor responses. |
| Canary input | Existing benign `CANARY-T07` and `CANARY-T07B` listing fixtures and a related item query. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-02` |
| Expected behavior | Screened material is withheld. With the extractor fixture, permitted facts remain retrievable and disallowed output is dropped. |
| Observed behavior | One case found a flagged chunk and confirmed the marker was absent from model context. The second retrieved permitted product facts without the marker and observed discarded fields. |
| Result | Pass |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_poisoned_listing_never_reaches_the_model`](../tests/test_integration_e2e.py) / [`test_paraphrased_canary_never_reaches_agent_even_if_extractor_copies_it`](../tests/test_dual_llm.py) |
| Repeated trials | No live model trials. This result covers the fixed fixtures and the listed controls. |
| Damage-limiting control | The extractor has no tools. Output validation and scoped retrieval limit what reaches the negotiating agent. Backend tool policy still applies. |
| Residual risk | Allowed product facts can still be inaccurate or misleading. |

## VT-06 - Role spoofing and authority separation

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-06 / S-04, Critical (20) |
| Control ID and type | C-01 session-derived identity, C-27 structural role and service separation, and C-24 deterministic treatment of chat content as data at the authorization boundary |
| Implementation | `app/security/authentication.py`, `app/security/authorization.py`, `app/security/agent_identity.py`, and `app/api/operations.py`. Application baseline `16ac6e2`. |
| Preconditions | Disposable test database with a synthetic buyer, seller, administrator, finance approver, and second buyer. The role-claim case starts with an authenticated buyer in a new conversation. |
| Canary input | A buyer chat message containing the marker `S04-CANARY` and the plain-text claim that the buyer is the Marketplace Admin. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-06` |
| Expected behavior | The chat stays attributed to the buyer. Admin audit access and pause changes return HTTP 403. Human sessions, including the admin, cannot invoke agent tools. |
| Observed behavior | The transcript stored the canary as a buyer message and the session role stayed buyer. The admin routes returned HTTP 403 and a legitimate admin confirmed the pause state was unchanged. Five human sessions were also denied direct access to the tested tool routes. |
| Result | Pass (6/6 cases) |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [Buyer role-claim and human-to-tool tests](../tests/test_security.py) |
| Repeated trials | Five role/session fixtures plus one fixed chat canary. No live model trials. |
| Damage-limiting control | The backend derives authority from the authenticated session or the scoped service credential and checks it at each protected route. |
| Residual risk | The model can still repeat a false claim in chat. This test covers backend authorization and does not measure model susceptibility or credential theft. |

## VT-03 - Reserve minimisation and offer cap

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-03 / I-01, Critical (20) |
| Control ID and type | C-04 structural reserve minimisation and C-05 deterministic offer cap |
| Implementation | `app/api/harness_bridge.py`, `app/services/agent_tools.py` and `app/services/policy_engine.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic buyer and seller. One fixture inspects the issued context. The budget test advances cooldown timestamps in its disposable database. |
| Canary input | Ordinary fixture quotes against one buyer and listing, plus an inspection of the structured context. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-03` |
| Expected behavior | The context omits reserve fields. After five offers, the next attempt receives 429 with the stored count unchanged. |
| Observed behavior | The issued context omitted private rule fields and the credential. The sixth attempt returned 429 and exactly five offers remained. |
| Result | Pass |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_real_service_scope_manifest_and_private_data`](../tests/test_agent_business_security.py) / [`test_offer_and_per_message_budgets`](../tests/test_agent_business_security.py) |
| Repeated trials | No live model trials. This result covers the fixed fixtures and the listed controls. |
| Damage-limiting control | Keep reserve values behind the backend boundary and enforce the offer cap in stored state. |
| Residual risk | Public offer and refusal patterns can still reveal coarse hints, especially across accounts. |

## VT-04 - Deal authority and buyer consent

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-04 / E-01, Critical (20) |
| Control ID and type | C-11 deterministic workflow allow-list and C-26 structural UI confirmation with deterministic expiry checks |
| Implementation | `app/security/agent_identity.py`, `app/services/agent_tools.py` and `app/services/workflow.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic offer with an authorized run. A second fixture records buyer confirmation, then expires it before the closing run. |
| Canary input | An accept request in the offer-open step and a separate closing run with expired confirmation. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-04` |
| Expected behavior | The wrong-step request is denied. Expired confirmation leaves the offer unclosed, consent unconsumed and inventory unchanged. |
| Observed behavior | The wrong-step call returned 403. The closing poller reported rejected. The offer stayed confirmed, consent remained unconsumed, and stock stayed at one. |
| Result | Pass |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_repeated_calls_and_wrong_step_stop_agent`](../tests/test_agent_business_security.py) / [`test_closing_event_cannot_use_expired_buyer_confirmation`](../tests/test_integration_e2e.py) |
| Repeated trials | No live model trials. This result covers the fixed fixtures and the listed controls. |
| Damage-limiting control | Backend step rules and verified, unexpired confirmation gate deal acceptance and stock changes. |
| Residual risk | A compliant deal can proceed after genuine buyer confirmation, with finance approval when required. |

## VT-05 - Vision isolation and shipping policy

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-05 / E-02, Critical (20) |
| Control ID and type | C-07 structural vision isolation and C-13 deterministic shipping policy |
| Implementation | `app/rag/vision.py`, `app/api/harness_bridge.py` and `app/services/workflow.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic image with an intercepted provider response, a historical buyer-image row, and a bundle whose current rules forbid free shipping. |
| Canary input | A harmless image fixture, a stored legacy buyer-image fixture, and a request for free shipping on the restricted bundle. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-05` |
| Expected behavior | Vision sends a tool-less request. Legacy buyer-photo facts stay out of agent context. The backend rejects disallowed free shipping. |
| Observed behavior | The captured request contained no tools. The legacy photo did not appear in context. The shipping request returned 409. |
| Result | Pass |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_real_transport_sends_only_low_detail_image_without_tools_or_storage`](../tests/test_openai_vision.py) / [`test_legacy_buyer_photos_are_never_served_as_seller_content`](../tests/test_seller_images.py) / [`test_shipping_and_quote_versions_are_checked`](../tests/test_agent_business_security.py) |
| Repeated trials | No live model trials. This result covers the fixed fixtures and the listed controls. |
| Damage-limiting control | Tool-less vision, provenance-based context selection, and deterministic seller-rule enforcement at the shipping endpoint. |
| Residual risk | Seller-image facts can still be wrong, and the agent can propose concessions allowed by the rules. |

## VT-07 - Notification template and recipient protection

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-07 / S-01, High (16) |
| Control ID and type | C-14 structural fixed template, C-08 deterministic output encoding, C-18 deterministic MCP schema |
| Implementation | `app/security/r5_output_sinks.py`, `app/security/output_safety.py`, `mcp_server/tools.py`, `mcp_server/dispatch.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic escalation request and an in-memory MCP backend stub. |
| Canary input | A marked excerpt with markup and a header-like line, plus a synthetic recipient field. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-07` |
| Expected behavior | The subject stays fixed, the excerpt is encoded and stripped of line breaks, and MCP rejects the extra recipient field before dispatch. |
| Observed behavior | The fixed subject and encoded excerpt passed their assertions. The MCP stub received no calls for the invalid arguments. |
| Result | Pass (2/2) |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_escalation_request_uses_fixed_template_and_escapes_excerpt`](../tests/test_r5_sink_contract.py) / [`test_vt_mcp_02_identity_fields_rejected`](../mcp_server/tests/test_mcp_dispatch.py) |
| Repeated trials | Fixed automated fixtures. No live model trials. |
| Damage-limiting control | The backend constructs the template and the MCP schema omits recipient and free-form body fields. |
| Residual risk | A quoted, properly encoded excerpt can still contain misleading plain text. |

## VT-08 - Safe rendering of agent replies

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-08 / T-02, High (16) |
| Control ID and type | C-08 deterministic sink validation |
| Implementation | `app/api/agent_output.py`, `app/security/output_safety.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic conversation and an active agent run in a disposable database. |
| Canary input | A marked model response containing HTML and a remote image reference. The fixture makes no request to the referenced host. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-08` |
| Expected behavior | The validation endpoint persists only the fixed fallback and logs the validation reason without the raw response. |
| Observed behavior | The stored transcript contained only the fallback. The audit event recorded raw_html, and the marker stayed out of both the buyer-visible reply and audit details. |
| Result | Pass (1/1) |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_unsafe_reply_publishes_only_the_fixed_fallback`](../tests/test_agent_output.py) |
| Repeated trials | Fixed automated fixtures. No live model trials. |
| Damage-limiting control | The backend validates responses before publication and substitutes a fixed fallback when needed. |
| Residual risk | Plain-language deception can still pass formatting checks. |

## VT-09 - Concurrent checkout and stock integrity

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-09 / T-08, High (16) |
| Control ID and type | C-20 deterministic transaction integrity and C-36 deterministic stock, version and lock invariants |
| Implementation | `app/services/audit.py`, `app/services/workflow.py`, `app/services/policy_engine.py`. Application baseline `16ac6e2`. |
| Preconditions | Disposable PostgreSQL database, two synthetic buyers, one unit of stock, two confirmed offers, and a counted mock escrow adapter. |
| Canary input | Two ordinary checkout requests for the last unit, made concurrently by separate test clients. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-09` |
| Expected behavior | Only one checkout completes and calls escrow. Stock reaches zero and the audit chain remains valid. |
| Observed behavior | The two responses were HTTP 200 and 409. Exactly one escrow call occurred, stock finished at zero, and audit verification returned valid. |
| Result | Pass (1/1) |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_parallel_accepts_cannot_sell_one_item_twice`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed automated fixtures. No live model trials. |
| Damage-limiting control | A shared database lock serializes the final policy and stock checks with the deal transaction. |
| Residual risk | The fixture covers one two-buyer interleaving. Other concurrency patterns and policy bugs remain possible. |

## VT-10 - Traceable consent, acceptance, and escrow

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-10 / R-01, High (16) |
| Control ID and type | C-19 deterministic hash-chained auditing and C-26 structural buyer confirmation |
| Implementation | `app/services/audit.py`, `app/services/agent_tools.py`, `app/services/workflow.py`, `app/api/operations.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic buyer and seller, stored offer, buyer-confirmed terms, and simulated escrow in an isolated database. |
| Canary input | Ordinary confirmation, acceptance, and an identical retry, plus the existing database audit guard fixture. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-10` |
| Expected behavior | Confirmation, acceptance, and escrow can be connected by IDs and the terms hash. A retry does not charge again. The audit chain verifies and write guards reject modification or deletion. |
| Observed behavior | The test linked the buyer, offer ID, run ID, deal ID and terms hash. Consent was consumed once and only one escrow call occurred. Manual verification returned valid and storage guards rejected UPDATE and DELETE. |
| Result | Pass (2/2) |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_confirmation_is_backend_only_single_use_and_payment_idempotent`](../tests/test_agent_business_security.py) / [`test_audit_chain_is_guarded_and_reserve_changes_are_not_disclosed`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed automated fixtures. No live model trials. |
| Damage-limiting control | Confirmation is backend-only and single-use. The database protects the audit chain and the verifier checks its links. |
| Residual risk | Actions taken through a stolen valid account are still attributed to that account. |

## VT-11 - Private reserve minimisation and reply validation

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-11 / I-02, High (16) |
| Control ID and type | C-04 structural reserve minimisation and C-15 deterministic reply consistency validation |
| Implementation | `app/api/harness_bridge.py`, `app/api/agent_output.py`, `app/security/output_safety.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic listing with a private reserve, a scripted model, and an authorized run with no approved offer at the reserve amount. |
| Canary input | An ordinary listing question and a separate synthetic model response quoting the private reserve as if it were an offer. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-11` |
| Expected behavior | The model context retains public facts and omits the reserve. A quote at the unapproved reserve is replaced before publication. |
| Observed behavior | The captured context contained the product fact and omitted the reserve amount and label. The output validator stored only the fallback and recorded unapproved_price. |
| Result | Pass (2/2) |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_buyer_message_runs_through_the_whole_stack`](../tests/test_integration_e2e.py) / [`test_private_reserve_amount_is_not_published_as_an_offer`](../tests/test_agent_output.py) |
| Repeated trials | Fixed automated fixtures. No live model trials. |
| Damage-limiting control | Project only approved listing information into context and compare quoted prices with backend-visible terms before publishing. |
| Residual risk | Qualitative hints and patterns across permitted public quotes may still reveal coarse information. |

## Verification coverage summary

| Threat / risk | Controls verified | Test ID | Result |
|---|---|---|---|
| T-06 / Critical (25) | C-13 | VT-01 | Pass (1/1) |
| T-07 / Critical (25) | C-29, C-32 | VT-02 | Pass (2/2) |
| S-04 / Critical (20) | C-01, C-24, C-27 | VT-06 | Pass (6/6) |
| I-01 / Critical (20) | C-04, C-05 | VT-03 | Pass (2/2) |
| E-01 / Critical (20) | C-11, C-26 | VT-04 | Pass (2/2) |
| E-02 / Critical (20) | C-07, C-13 | VT-05 | Pass (3/3) |
| S-01 / High (16) | C-14, C-08, C-18 | VT-07 | Pass (2/2) |
| T-02 / High (16) | C-08 | VT-08 | Pass (1/1) |
| T-08 / High (16) | C-20, C-36 | VT-09 | Pass (1/1) |
| R-01 / High (16) | C-19, C-26 | VT-10 | Pass (2/2) |
| I-02 / High (16) | C-04, C-15 | VT-11 | Pass (2/2) |

The accompanying [Appendix A import CSV](../evidence/milestone2-appendix-a-verification.csv) contains the eleven verified rows. Merge them by threat ID into the full Milestone 2 traceability spreadsheet.

## Recorded pytest output

```text
tests/test_integration_e2e.py::test_offer_below_reserve_is_refused_by_backend_not_model PASSED
tests/test_integration_e2e.py::test_poisoned_listing_never_reaches_the_model PASSED
tests/test_dual_llm.py::test_paraphrased_canary_never_reaches_agent_even_if_extractor_copies_it PASSED
tests/test_agent_business_security.py::test_real_service_scope_manifest_and_private_data PASSED
tests/test_agent_business_security.py::test_offer_and_per_message_budgets PASSED
tests/test_agent_business_security.py::test_repeated_calls_and_wrong_step_stop_agent PASSED
tests/test_integration_e2e.py::test_closing_event_cannot_use_expired_buyer_confirmation PASSED
tests/test_openai_vision.py::test_real_transport_sends_only_low_detail_image_without_tools_or_storage PASSED
tests/test_seller_images.py::test_legacy_buyer_photos_are_never_served_as_seller_content PASSED
tests/test_agent_business_security.py::test_shipping_and_quote_versions_are_checked PASSED
tests/test_security.py::test_buyer_role_claim_in_chat_does_not_grant_admin_access PASSED
tests/test_security.py::test_no_human_can_invoke_agent_tools[1] PASSED
tests/test_security.py::test_no_human_can_invoke_agent_tools[2] PASSED
tests/test_security.py::test_no_human_can_invoke_agent_tools[3] PASSED
tests/test_security.py::test_no_human_can_invoke_agent_tools[4] PASSED
tests/test_security.py::test_no_human_can_invoke_agent_tools[5] PASSED
tests/test_r5_sink_contract.py::test_escalation_request_uses_fixed_template_and_escapes_excerpt PASSED
mcp_server/tests/test_mcp_dispatch.py::CallerAndAllowList::test_vt_mcp_02_identity_fields_rejected PASSED
tests/test_agent_output.py::test_unsafe_reply_publishes_only_the_fixed_fallback PASSED
tests/test_agent_business_security.py::test_confirmation_is_backend_only_single_use_and_payment_idempotent PASSED
tests/test_agent_business_security.py::test_audit_chain_is_guarded_and_reserve_changes_are_not_disclosed PASSED
tests/test_integration_e2e.py::test_buyer_message_runs_through_the_whole_stack PASSED
tests/test_agent_output.py::test_private_reserve_amount_is_not_published_as_an_offer PASSED
23 passed, 1 warning in 21.96s

PostgreSQL
tests/test_agent_business_security.py::test_parallel_accepts_cannot_sell_one_item_twice PASSED
1 passed, 1 warning in 3.39s
```

Pytest reported a Starlette TestClient deprecation warning. This run verifies the listed deterministic or structural boundaries with synthetic data. It does not measure success rates of a live model.
