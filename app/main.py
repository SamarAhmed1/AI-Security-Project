import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api.routes import router
from .database import Session, engine, upgrade_database
from .seed import seed_demo_data
from .security.authentication import provision_demo_accounts
from .api.auth import router as auth_router
from .security.agent_identity import TOOLS_BY_STATE, service_secrets
from .services.audit import record as audit_record
from .services.audit import lock_market, tool_call_id
from .integrations import ports
from .rag.runtime import configure_from_env as configure_rag_from_env
import hashlib


@asynccontextmanager
async def lifespan(app):
    upgrade_database(engine)
    service_secrets()
    with Session() as db:
        seed_demo_data(db)
        provision_demo_accounts(db)
    configure_rag_from_env(Session)  # RAG_ENABLED=1 swaps MockIngestion for the real pipeline
    if os.getenv('AGENT_MODE') == 'harness':  # buyer messages queue runs for the real harness
        ports.agent = ports.QueuedAgent()
    yield


app = FastAPI(
    title='Digital Bazaar - INSECURE LOCAL DEVELOPMENT ONLY',
    version='0.6.0',
    lifespan=lifespan,
    description=(
        'Local synthetic-data backend with cookie sessions and human role/ownership checks. '
        'Buyers use password login. Sellers, admins and finance must enroll/verify TOTP MFA. '
        'Seller listing/rule writes require fresh MFA (five minutes) via /auth/mfa/step-up. '
        'Use Authorize to set X-CSRF-Token from the current session for write requests. '
        'Agent, ingestion, payments and notifications are mocked. '
        'Start with Listings, then Negotiations. Amounts are integer cents '
        '(27000 means $270). Internal tools simulate future MCP requests.'
        ' List endpoints use limit (1-100) and offset, ordered by ascending ID.'
        ' Buyer/seller collections are restricted to the signed-in owner. '
        'Internal tools require both MCP service identity and a signed scoped agent credential. '
        'Marketplace writes require an Idempotency-Key. Buyer and finance approval precede agent execution.'
    ),
    swagger_ui_parameters={'defaultModelsExpandDepth': -1},
)
app.include_router(router)
app.include_router(auth_router, prefix='/api/v1')


TOOL_NAMES = {tool for tools in TOOLS_BY_STATE.values() for tool in tools}
log = logging.getLogger(__name__)


def audit_tool_failure(request, raw, status):
    actor = getattr(request.state, 'audit_actor', {'kind': 'unverified_caller'})
    tool = request.url.path.rsplit('/tools/',1)[-1].split('/')[0]
    failed = status >= 500
    reason = getattr(request.state, 'tool_denial_reason', None) or {
        413: 'payload_too_large', 422: 'invalid_request',
        401: 'authentication_required', 403: 'authorization_denied',
    }.get(status, 'unexpected_backend_failure' if failed else 'request_rejected')
    details = {
        'tool': tool if tool in TOOL_NAMES else 'unknown', 'call_id': tool_call_id(request),
        'decision': 'failed' if failed else 'denied', 'reason': reason,
        'alert': failed or reason == 'scope_mismatch',
    }
    try:
        with Session.begin() as db:
            db.info['actor'] = actor
            if actor.get('kind') == 'agent':
                from .models import AgentRun, Negotiation
                from .services.agent_tools import reject_run
                lock_market(db)
                run = db.get(AgentRun, actor['run_id'])
                if run:
                    negotiation = db.get(Negotiation, run.negotiation_id)
                    details.update(run_id=run.id, negotiation_id=run.negotiation_id,
                                   step=negotiation.state, message_id=run.message_id,
                                   credential_hash=run.credential_hash, buyer_id=negotiation.buyer_id,
                                   seller_id=negotiation.seller_id, listing_id=negotiation.listing_id)
                    if not failed:
                        run.calls += 1
                        if run.calls > 8:
                            run.status = 'revoked'
                        reject_run(db, run, negotiation)
            audit_record(db, 'tool_failed' if failed else 'tool_denied',
                         argument_hash=hashlib.sha256(raw).hexdigest(), status=status, **details)
    except Exception:
        log.error('Tool audit persistence failed: tool=%s call_id=%s status=%s reason=%s',
                  details['tool'], details['call_id'], status, reason)


@app.middleware('http')
async def audit_tool_failures(request: Request, call_next):
    is_tool = '/internal/' in request.url.path and '/tools/' in request.url.path
    if not is_tool:
        return await call_next(request)
    raw = await request.body()
    try:
        if len(raw) > 16384:
            response = JSONResponse(status_code=413, content={'detail': 'Tool payload too large'})
        else:
            response = await call_next(request)
    except Exception:
        if not getattr(request.state, 'audit_logged', False):
            audit_tool_failure(request, raw, 500)
        raise
    if response.status_code >= 400 and not getattr(request.state, 'audit_logged', False):
        audit_tool_failure(request, raw, response.status_code)
    return response

@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Validation responses must not echo submitted passwords, OTPs or other input.
    errors = [{key: item[key] for key in ('loc', 'msg', 'type') if key in item}
              for item in exc.errors()]
    return JSONResponse(status_code=422, content={'detail': errors})


@app.get('/health', tags=['Health'])
def health():
    return {'status': 'ok', 'mode': 'insecure-local-development'}
