from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api.routes import router
from .database import Base, Session, engine
from .seed import seed_demo_data


@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    with Session() as db:
        seed_demo_data(db)
    yield


app = FastAPI(
    title='Digital Bazaar - INSECURE LOCAL DEVELOPMENT ONLY',
    version='0.1.0',
    lifespan=lifespan,
    description=(
        'Local backend foundation using synthetic data. No authentication or '
        'authorization. Agent, ingestion, payments and notifications are mocked. '
        'Start with Listings, then Negotiations. Amounts are integer cents '
        '(27000 means $270). Internal tools simulate future MCP requests.'
    ),
    swagger_ui_parameters={'defaultModelsExpandDepth': -1},
)
app.include_router(router)


@app.get('/health', tags=['Health'])
def health():
    return {'status': 'ok', 'mode': 'insecure-local-development'}
