# MCP server and tool dispatch (R2, R3)

Exposes the seven agent tools from M1 Section 2.2 over MCP (streamable HTTP) and forwards each call to the Backend API's agent-tool routes. It is the layer between the agent harness (`digital_bazaar_harness`) and the backend (`app/`). It holds no database grants and no signing key, and it can reach only the backend.

```
harness --(MCP, X-Service-Key + Bearer credential)--> mcp_server --(X-MCP-Key + Bearer)--> backend /internal/.../tools/*
```

## Checks on every call (TB3 Crossing 3)
| # | Check | Control |
|---|---|---|
| 1 | Caller presents the harness key (`X-Service-Key`) | R6 service identity |
| 2 | Tool is one of the seven | C-11 |
| 3 | Negotiation credential present; the negotiation in the URL comes from it, not the model | C-12 |
| 4 | Strict schema: types, ranges, enums, no extra fields; IDs must be backend integers | C-18 |
| 5 | ≤ 8 calls and ≤ 2 side effects per credential, no identical repeats, escalate-only after 3 rejections | C-33 |
| 6 | Forward to the backend, which re-checks signature, scope, step, kill switch and price | C-10–C-13 |
| 7 | Receipt only: `status` + offer/deal/hold IDs + price; every refusal is `{"status":"rejected"}` | C-13, I-01 |
| 8 | Structured log without the credential or argument text | C-19 (supplement) |

The tool manifest (names, descriptions, schemas) is hashed into `tool_manifest.lock`. The server refuses to start, and the tests fail, if it changes without the lock being updated in a reviewed PR (C-18, C-38, SCT-06).

## Tool mapping
| Tool (harness args) | Backend route | Backend body |
|---|---|---|
| make_offer `{price_cents}` | `/internal/negotiations/{nid}/tools/make_offer` | `{price_cents}` |
| create_bundle `{listing_ids[2..8], price_cents}` | `/internal/negotiations/{nid}/tools/create_bundle` | `{price_cents, listing_ids:int[]}` |
| create_price_hold `{offer_id}` | `/internal/offers/{offer_id}/tools/create_price_hold` | none |
| set_shipping_terms `{offer_id, shipping_option: standard\|free}` | `/internal/offers/{offer_id}/tools/set_shipping_terms` | `{shipping}` |
| accept_deal `{offer_id}` | `/internal/offers/{offer_id}/tools/accept_deal` | none |
| escalate_to_seller `{issue_type}` | `/internal/negotiations/{nid}/tools/escalate_to_seller` | `{issue}` (mapped) |
| update_listing `{field: description\|faq, value}` | `/internal/negotiations/{nid}/tools/update_listing` | `{description}` or `{faq}` |

`nid` is read from the credential's `negotiation_id` claim without verifying it (the MCP server has no signing key). The backend's `agent_only` verifies the signature and rejects any path that doesn't match the signed negotiation.

## Configuration
| Variable | Meaning |
|---|---|
| `MCP_SERVICE_KEY` | Key the harness must send (same value as the harness's `MCP_SERVICE_KEY`) |
| `BACKEND_MCP_KEY` | The backend's `mcp_key` from `.local/agent-secrets.json`; must differ from the above |
| `BACKEND_URL` | Default `http://backend:8000` |
| `MCP_PORT` | Default `8000` (the harness calls `http://mcp:8000/mcp`) |
| `MCP_ALLOWED_HOSTS` | Accepted Host headers, default `mcp:*` |

## Run
```sh
pip install -r mcp_server/requirements.txt
python -m mcp_server.manifest                                   # verify the tool manifest
python -m unittest discover -s mcp_server/tests -t . -v         # 21 control verification tests
python -m mcp_server.server
```

## Not covered here
- Business rules such as the reserve, the price ladder, ownership and confirmation tokens: the backend owns these.
- Budgets are in memory per process and reset on restart. The backend enforces the same limits authoritatively.
- Tests use a fake backend and an in-process SDK call. There is no end-to-end run against the live backend and PostgreSQL yet.

AI-assisted: written with Claude Code and reviewed by the author before merging (course Section 4 disclosure).
