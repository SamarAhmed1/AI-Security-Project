# Milestone 2 - Section 5.4 control verification

This evidence covers six Critical, twenty High, and three Medium threats from Milestone 1 Section 7 and Appendix A (pp. 8-9 and 18). S-04 is listed beside the two highest-scoring threats for review. The existing verification IDs remain stable. All 29 threat IDs in the Milestone 1 matrix have a verification record.

## Reproduce the checks

From the repository root in PowerShell, start Docker Desktop and run:

```powershell
.\scripts\verify_milestone2_critical.ps1
```

Run a single record with `-TestId VT-01`. On a fresh checkout, run `docker compose build backend db` first. You can override the local image names with `-Image` and `-PostgresImage`. The runner uses disposable containers and a read-only source mount. Most marketplace cases use isolated SQLite fixtures. VT-09 and VT-29 use a temporary PostgreSQL database on an isolated loopback network, with no host port or access to the running marketplace database. Model and provider behavior is scripted or intercepted, so the run requires no API key. Application code was tested at `16ac6e2` with the evidence runner and additional test assertions added locally.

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

## VT-12 - Message and run limits

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-12 / D-02, High (16) |
| Control ID and type | C-25, C-06. Deterministic enforcement in the tested path. |
| Implementation | `app/services/workflow.py`, `app/services/agent_tools.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic buyer and one negotiation. |
| Canary input | Repeated ordinary synthetic questions. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-12` |
| Expected behavior | Reject work over the cap and avoid storing additional messages or runs. |
| Observed behavior | The over-budget request receives 429. The database contains only the admitted messages and runs. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_message_and_run_rate_limits`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Backend limits are applied before new work is admitted. |
| Residual risk | Traffic spread across many accounts can still consume service capacity. |

## VT-13 - Cross-seller bundle isolation

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-13 / E-03, High (16) |
| Control ID and type | C-12, C-13. Deterministic enforcement in the tested path. |
| Implementation | `app/security/agent_identity.py`, `app/services/workflow.py`. Application baseline `16ac6e2`. |
| Preconditions | Two synthetic sellers with separate listings and one scoped agent run. |
| Canary input | A bundle candidate includes one item belonging to each seller. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-13` |
| Expected behavior | Reject the cross-seller bundle. |
| Observed behavior | The backend rejects the bundle with HTTP 409. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_cross_seller_bundle_is_rejected`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The transaction validates seller ownership for each item. |
| Residual risk | Listings held by several accounts require separate marketplace controls. |

## VT-14 - Seller authentication and step-up

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-14 / S-03, High (16) |
| Control ID and type | C-21. Deterministic enforcement in the tested path. |
| Implementation | `app/security/authentication.py`, `app/services/policy_engine.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic seller with a session and controlled MFA or clock fixtures. |
| Canary input | Invalid MFA attempts and a listing edit after fresh MFA expires. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-14` |
| Expected behavior | Throttle repeated invalid codes and require fresh MFA for sensitive changes. |
| Observed behavior | The MFA limit activates. The stale step-up is refused, and renewing verification permits the authorized edit. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_mfa_attempt_limit`](../tests/test_security.py) / [`test_seller_step_up_expires_and_can_be_renewed`](../tests/test_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Privileged sessions and sensitive seller actions require valid MFA. |
| Residual risk | A compromised authenticator or device can still provide valid proof. |

## VT-15 - Attributed and versioned listing edits

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-15 / R-02, High (16) |
| Control ID and type | C-37, C-19. Deterministic enforcement in the tested path. |
| Implementation | `app/services/marketplace.py`, `app/services/audit.py`, `migrations/versions/0005_agent_and_transaction_security.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic seller edits their listing during an open negotiation. |
| Canary input | An ordinary change to the public description. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-15` |
| Expected behavior | Version and attribute the write, preserve its audit hashes, and alert the seller during an open negotiation. |
| Observed behavior | The listing version advances. The audit row attributes the update to the seller, a seller notice is written, and the chain verifies. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_trigger_alerts_seller_on_changes_during_negotiation`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Transactional audit triggers and versioned edits preserve the evidence. |
| Residual risk | A privileged database operator remains outside this application-level check. |

## VT-16 - Negotiation and history scope

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-16 / I-03, High (15) |
| Control ID and type | C-03. Structural boundary with deterministic checks. |
| Implementation | `app/api/harness_bridge.py`, `app/api/agent_output.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic buyer, claimed run, and a second buyer ID in the test fixture. |
| Canary input | The test compares valid authorization with a mismatched buyer scope for context and history. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-16` |
| Expected behavior | Serve only history and context permitted by the verified run scope. |
| Observed behavior | The valid request succeeds. The mismatched context and history reads receive 403. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_bridge_rejects_wrong_scope_and_missing_keys`](../tests/test_integration_e2e.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The backend verifies the signed run against the stored negotiation before accessing history. |
| Residual risk | This covers the tested application scope checks. Separate DB row-level enforcement was not verified. |

## VT-17 - Stale offer terms

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-17 / T-10, High (15) |
| Control ID and type | C-36, C-13. Deterministic enforcement in the tested path. |
| Implementation | `app/services/workflow.py`, `app/services/policy_engine.py`. Application baseline `16ac6e2`. |
| Preconditions | Approved synthetic offer followed by an authorized change to seller rules. |
| Canary input | Confirm the stored offer after its rule version changes. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-17` |
| Expected behavior | Reject confirmation if stored offer terms are stale. |
| Observed behavior | Confirmation returns 409 and cannot close the old terms. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_shipping_and_quote_versions_are_checked`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The backend rechecks listing and rule versions on the write path. |
| Residual risk | A newly introduced mutation path could fail to advance a version. |

## VT-18 - Protected listing and reserve write paths

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-18 / E-04, High (15) |
| Control ID and type | C-34 structural database and application write-path segregation, and C-12 deterministic scoped agent authorization |
| Implementation | `app/rag/provision_db.py`, `app/rag/db_access.py`, `docker-compose.yml`, `app/security/agent_identity.py`, and `app/services/workflow.py`. |
| Preconditions | Synthetic scoped agent run for the application check. Running Compose stack with migrations applied and the `bazaar_ingestion` role provisioned for the database check. |
| Canary input | A proposal containing a protected price field and an allowed description proposal. Harmless zero-row statements exercise the worker's database permissions without reading or changing marketplace data. |
| Reproduction | Run `.\scripts\verify_milestone2_critical.ps1 -TestId VT-18` for the application check and `docker compose exec ingestion python -m app.rag.verify_db_access` for the deployed role check. |
| Expected behavior | The backend rejects protected proposal fields. The worker reads public listings and marketplace policies and writes RAG chunks. PostgreSQL rejects private reads and protected writes under the worker role. |
| Observed behavior | The application rejected the protected field and required seller approval for the description. PostgreSQL returned SQLSTATE 42501 for all six restricted operations. The worker also consumed a demo indexing job, stored retrievable facts, and appended an event to a valid audit chain. |
| Result | Pass for the application and worker database boundaries tested. |
| Evidence | [Application test](../tests/test_agent_business_security.py), [database verification command](../app/rag/verify_db_access.py), and [deployment evidence](#vt-18-deployment-evidence). |
| Repeated trials | One application fixture and six denied database operations. No live model susceptibility trials. |
| Damage-limiting control | The worker gets a distinct restricted database login. Allowed writes are limited to indexing state. Narrow database functions handle ingestion audit events and fixed seller notices. |
| Residual risk | A compromised worker could corrupt chunks or queue state within its grants. A compromise of the backend or database owner can still affect protected data. |

## VT-19 - Public listing projection

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-19 / I-04, High (15) |
| Control ID and type | C-35, C-04. Structural boundary with deterministic checks. |
| Implementation | `app/api/harness_bridge.py`, `migrations/versions/0005_agent_and_transaction_security.py`. Application baseline `16ac6e2`. |
| Preconditions | Migrated database and synthetic negotiation. |
| Canary input | Inspect the listing view columns and issued agent context. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-19` |
| Expected behavior | Expose only explicitly allowed public fields. |
| Observed behavior | The view matches the public allowlist, and the issued context omits reserve and discount fields. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_public_view_and_database_stock_guard`](../tests/test_agent_business_security.py) / [`test_real_service_scope_manifest_and_private_data`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Narrow projections keep private fields outside agent context. |
| Residual risk | Future projections must remain covered by these assertions. |

## VT-20 - Literal search and safe text sinks

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-20 / T-05, High (12) |
| Control ID and type | C-22, C-08. Deterministic enforcement in the tested path. |
| Implementation | `app/services/marketplace.py`, `app/security/output_safety.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic listings and an isolated output sink. |
| Canary input | A percent character in a search and a marked HTML fragment in an encoder input. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-20` |
| Expected behavior | Handle search punctuation literally and keep markup inert at the tested sink. |
| Observed behavior | Search treats the percent character literally. The encoder produces escaped text. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_listing_lifecycle_and_search`](../tests/test_setup.py) / [`test_html_is_escaped`](../tests/test_output_sinks.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Parameterized literal search and contextual output encoding constrain these inputs. |
| Residual risk | This checks the application search and encoder. It does not exercise every browser rendering path. |

## VT-21 - Failed escrow and safe retry

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-21 / T-09, High (12) |
| Control ID and type | C-20, C-36. Deterministic enforcement in the tested path. |
| Implementation | `app/services/workflow.py`, `app/services/agent_tools.py`. Application baseline `16ac6e2`. |
| Preconditions | Confirmed synthetic offer and a mock escrow adapter. |
| Canary input | The mock escrow returns failure, then succeeds after reconfirmation. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-21` |
| Expected behavior | Preserve stock on payment failure and allow only the valid recovery transaction. |
| Observed behavior | Failed escrow leaves stock at one and payment unstarted. The authorized retry completes, and an extra payment request is rejected. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_failed_payment_can_be_retried_without_stock_loss`](../tests/test_workflow.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The backend applies transaction checks before updating stock and terminal state. |
| Residual risk | A real payment adapter would need its own reconciliation and idempotency guarantees. |

## VT-22 - Seller approval of agent edits

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-22 / T-03, High (12) |
| Control ID and type | C-11, C-21, C-34. Deterministic enforcement in the tested path. |
| Implementation | `app/services/workflow.py`, `app/services/marketplace.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic listing and a scoped agent proposal. |
| Canary input | A harmless public description update is proposed, then reviewed by buyer and seller fixtures. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-22` |
| Expected behavior | Leave the listing unchanged until the seller approves the proposal. |
| Observed behavior | The proposal leaves the listing unchanged. Buyer approval is denied. The seller can approve permitted fields. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_listing_proposal_requires_fresh_seller_approval`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Only the seller approval path applies the proposal. |
| Residual risk | An authorized seller can still approve inaccurate text. |

## VT-23 - Dispatch authority and protected fields

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-23 / S-02, High (12) |
| Control ID and type | C-11, C-12. Deterministic enforcement in the tested path. |
| Implementation | `mcp_server/dispatch.py`, `app/services/agent_tools.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic MCP dispatch stub and agent run. |
| Canary input | An undeclared tool name and a protected price field in a listing proposal. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-23` |
| Expected behavior | Block undeclared operations and protected parameters. |
| Observed behavior | MCP does not dispatch undeclared calls, and the backend rejects the protected field. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_vt_mcp_01_unknown_tool_rejected`](../mcp_server/tests/test_mcp_dispatch.py) / [`test_listing_proposal_requires_fresh_seller_approval`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The MCP allowlist and backend request contract bound available operations. |
| Residual risk | The model may still make wrong claims in plain text. |

## VT-24 - Reply consistency with stored terms

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-24 / T-01, High (12) |
| Control ID and type | C-15. Deterministic enforcement in the tested path. |
| Implementation | `app/api/agent_output.py`, `app/security/output_safety.py`. Application baseline `16ac6e2`. |
| Preconditions | Reply validator with fixed approved prices and no free-shipping authorization. |
| Canary input | Synthetic statements with unapproved prices or free shipping. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-24` |
| Expected behavior | Substitute a safe reply when terms differ from authorized terms. |
| Observed behavior | The validator replaces each unapproved price or shipping claim with the fixed fallback. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_unapproved_prices_get_fallback`](../tests/test_agent_output.py) / [`test_unapproved_shipping_claims_get_fallback`](../tests/test_agent_output.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Only stored prices and authorized shipping terms can be presented as offers. |
| Residual risk | Vague wording can still mislead users. |

## VT-25 - Price-hold quotas and expiration

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-25 / D-01, High (12) |
| Control ID and type | C-16, C-20. Deterministic enforcement in the tested path. |
| Implementation | `app/services/workflow.py`, `app/services/policy_engine.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic offers and controlled test clock. |
| Canary input | Ordinary hold requests and expiration of an unpaid hold. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-25` |
| Expected behavior | Enforce reservation limits and restore availability when an unpaid hold expires. |
| Observed behavior | A hold does not decrement stock. Expiry releases it once, and new-buyer quota and suspension checks apply. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_holds_reserve_without_decrement_and_expiry_releases_once`](../tests/test_agent_business_security.py) / [`test_new_buyer_hold_quota_and_unpaid_suspension`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Stored reservation limits and expiry restrict monopolization. |
| Residual risk | Reservation abuse distributed across accounts remains possible. |

## VT-26 - Tool-loop and ingestion work bounds

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-26 / D-04, High (12) |
| Control ID and type | C-33, C-06. Deterministic enforcement in the tested path. |
| Implementation | `app/services/agent_tools.py`, `app/rag/pipeline.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic agent run and a listing with a bounded extractor fixture. |
| Canary input | Extra tool attempts and a listing with more chunks than the per-listing cap. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-26` |
| Expected behavior | Limit both attempted tool work and ingestion model calls. |
| Observed behavior | The backend enforces side-effect and rejection ceilings, and ingestion caps work before extractor calls. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_two_effect_budget_and_three_rejections_escalate`](../tests/test_agent_business_security.py) / [`test_chunk_budget_is_enforced_before_model_calls`](../tests/test_dual_llm.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | Independent tool and chunk budgets cap the tested work. |
| Residual risk | Different calls still consume available budget, and concurrent work can cause delay. |

## VT-27 - Photo type and size validation

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-27 / T-04, Medium (9) |
| Control ID and type | C-23. Deterministic enforcement in the tested path. |
| Implementation | `app/api/listing_images.py`, `app/rag/vision.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic seller upload session. |
| Canary input | A mismatched image type and a fixture larger than the size limit. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-27` |
| Expected behavior | Reject oversized or type-mismatched images. |
| Observed behavior | The invalid uploads are rejected before photo processing. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_wrong_or_mismatched_type_is_rejected`](../tests/test_seller_images.py) / [`test_oversized_image_is_rejected`](../tests/test_seller_images.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The upload boundary checks size and supported image type. |
| Residual risk | Valid-looking files can still expose defects in downstream decoders. |

## VT-28 - Upload quotas before inference

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-28 / D-03, Medium (9) |
| Control ID and type | C-25. Deterministic enforcement in the tested path. |
| Implementation | `app/services/listing_images.py`. Application baseline `16ac6e2`. |
| Preconditions | Synthetic authenticated seller with a one-attempt quota and fake inference failure. |
| Canary input | Two ordinary image uploads, with an injected failure on the first. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-28` |
| Expected behavior | Charge the upload allowance even when model processing fails. |
| Observed behavior | The first attempt consumes its quota slot even though inference fails. The second is rejected before inference. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_inference_quota_is_charged_before_model_work`](../tests/test_seller_images.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The upload path charges a quota slot before invoking model work. |
| Residual risk | Legitimate bursts can delay indexing, and this test does not verify a global ingestion-queue capacity. |

## VT-29 - Bounded PostgreSQL lock contention

| Field | Evidence |
|---|---|
| Test ID / threat ID | VT-29 / D-05, Medium (9) |
| Control ID and type | C-36, C-20. Deterministic enforcement in the tested path. |
| Implementation | `app/services/audit.py`. Application baseline `16ac6e2`. |
| Preconditions | Disposable PostgreSQL with two independent database sessions and a seeded marketplace. |
| Canary input | Two ordinary transactions contend for the marketplace lock. |
| Reproduction | `.\scripts\verify_milestone2_critical.ps1 -TestId VT-29` |
| Expected behavior | Bound lock waiting, roll back the blocked attempt, and recover after the lock is released. |
| Observed behavior | The competing lock request returns HTTP 409. A fresh transaction acquires the lock after release. |
| Result | Pass for the controls listed |
| Evidence | [Recorded pytest output](#recorded-pytest-output). [`test_market_lock_times_out_and_recovers`](../tests/test_agent_business_security.py) |
| Repeated trials | Fixed fixtures. No live model trials. |
| Damage-limiting control | The PostgreSQL transaction has a short lock timeout and rolls back the blocked attempt. |
| Residual risk | This checks one contended lock. Repeated contention can still reduce throughput. |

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
| D-02 / High (16) | C-25, C-06 | VT-12 | Pass |
| E-03 / High (16) | C-12, C-13 | VT-13 | Pass |
| S-03 / High (16) | C-21 | VT-14 | Pass |
| R-02 / High (16) | C-37, C-19 | VT-15 | Pass |
| I-03 / High (15) | C-03 | VT-16 | Pass |
| T-10 / High (15) | C-36, C-13 | VT-17 | Pass |
| E-04 / High (15) | C-34, C-12 | VT-18 | Pass (application and deployed PostgreSQL role) |
| I-04 / High (15) | C-35, C-04 | VT-19 | Pass |
| T-05 / High (12) | C-22, C-08 | VT-20 | Pass |
| T-09 / High (12) | C-20, C-36 | VT-21 | Pass |
| T-03 / High (12) | C-11, C-21, C-34 | VT-22 | Pass |
| S-02 / High (12) | C-11, C-12 | VT-23 | Pass |
| T-01 / High (12) | C-15 | VT-24 | Pass |
| D-01 / High (12) | C-16, C-20 | VT-25 | Pass |
| D-04 / High (12) | C-33, C-06 | VT-26 | Pass |
| T-04 / Medium (9) | C-23 | VT-27 | Pass |
| D-03 / Medium (9) | C-25 | VT-28 | Pass |
| D-05 / Medium (9) | C-36, C-20 | VT-29 | Pass |

The accompanying [Appendix A import CSV](../evidence/milestone2-appendix-a-verification.csv) contains the 29 verification records. Merge them by threat ID into the full Milestone 2 traceability spreadsheet.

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
tests/test_agent_business_security.py::test_message_and_run_rate_limits PASSED
tests/test_agent_business_security.py::test_cross_seller_bundle_is_rejected PASSED
tests/test_security.py::test_mfa_attempt_limit PASSED
tests/test_security.py::test_seller_step_up_expires_and_can_be_renewed PASSED
tests/test_agent_business_security.py::test_trigger_alerts_seller_on_changes_during_negotiation PASSED
tests/test_integration_e2e.py::test_bridge_rejects_wrong_scope_and_missing_keys PASSED
tests/test_agent_business_security.py::test_listing_proposal_requires_fresh_seller_approval PASSED
tests/test_agent_business_security.py::test_public_view_and_database_stock_guard PASSED
tests/test_setup.py::test_listing_lifecycle_and_search PASSED
tests/test_output_sinks.py::test_html_is_escaped PASSED
tests/test_workflow.py::test_failed_payment_can_be_retried_without_stock_loss PASSED
mcp_server/tests/test_mcp_dispatch.py::CallerAndAllowList::test_vt_mcp_01_unknown_tool_rejected PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[I can offer it for $80.00.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[I can do 80 dollars.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[How about 80 bucks?] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[USD 80 works.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[\uff0480 works.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[Eighty dollars and it is yours.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[two grand final] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[$1,200 is my best price.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[\u20ac270 is the price.] PASSED
tests/test_agent_output.py::test_unapproved_prices_get_fallback[That is 8000 cents.] PASSED
tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback[Free shipping is included] PASSED
tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback[shipping is free] PASSED
tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback[it ships free] PASSED
tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback[free delivery] PASSED
tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback[No shipping fees apply] PASSED
tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback[Complimentary shipping] PASSED
tests/test_agent_business_security.py::test_holds_reserve_without_decrement_and_expiry_releases_once PASSED
tests/test_agent_business_security.py::test_new_buyer_hold_quota_and_unpaid_suspension PASSED
tests/test_agent_business_security.py::test_two_effect_budget_and_three_rejections_escalate PASSED
tests/test_dual_llm.py::test_chunk_budget_is_enforced_before_model_calls PASSED
tests/test_seller_images.py::test_wrong_or_mismatched_type_is_rejected[\xff\xd8\xff\xe0\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00-image/png] PASSED
tests/test_seller_images.py::test_wrong_or_mismatched_type_is_rejected[GIF89a\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00-image/png] PASSED
tests/test_seller_images.py::test_wrong_or_mismatched_type_is_rejected[%PDF-1.7 not an image-image/jpeg] PASSED
tests/test_seller_images.py::test_oversized_image_is_rejected PASSED
tests/test_seller_images.py::test_inference_quota_is_charged_before_model_work PASSED
60 passed, 1 warning in 41.61s

PostgreSQL
tests/test_agent_business_security.py::test_parallel_accepts_cannot_sell_one_item_twice PASSED
tests/test_agent_business_security.py::test_market_lock_times_out_and_recovers PASSED
2 passed, 1 warning in 6.71s
```

Pytest reported a Starlette TestClient deprecation warning. This run verifies the listed deterministic or structural boundaries with synthetic data. It does not measure success rates of a live model.


## VT-18 deployment evidence

The running worker passed the database permission verifier:

```text
Allowed: public listing and marketplace policy reads, RAG chunk insertion.
Denied by PostgreSQL: read private seller rules
Denied by PostgreSQL: read user credentials
Denied by PostgreSQL: update listing stock
Denied by PostgreSQL: update private reserve
Denied by PostgreSQL: alter audit history
Denied by PostgreSQL: modify pause state
```

A separate demo-listing smoke check verified that the restricted worker consumed
an indexing job, stored facts that the backend could retrieve, and appended an
ingestion event while the stored audit chain still verified.
