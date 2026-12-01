from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api.routes import router
from .database import Session, engine, upgrade_database
from .seed import seed_demo_data
from .security.authentication import provision_demo_accounts
from .api.auth import router as auth_router


@asynccontextmanager
async def lifespan(app):
    upgrade_database(engine)
    with Session() as db:
        seed_demo_data(db)
        provision_demo_accounts(db)
    yield


app = FastAPI(
    title='Digital Bazaar - INSECURE LOCAL DEVELOPMENT ONLY',
    version='0.3.1',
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
        'Human sessions cannot invoke internal tools. They stay unavailable until phase 4 agent credentials.'
    ),
    swagger_ui_parameters={'defaultModelsExpandDepth': -1},
)
app.include_router(router)
app.include_router(auth_router, prefix='/api/v1')


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Validation responses must not echo submitted passwords, OTPs or other input.
    errors = [{key: item[key] for key in ('loc', 'msg', 'type') if key in item}
              for item in exc.errors()]
    return JSONResponse(status_code=422, content={'detail': errors})


@app.get('/health', tags=['Health'])
def health():
    return {'status': 'ok', 'mode': 'insecure-local-development'}
