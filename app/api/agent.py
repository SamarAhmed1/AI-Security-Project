"""Harness control plane. These credentials and envelopes never go to human clients."""
from datetime import datetime
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from ..database import db_session
from ..security.agent_identity import harness_only
from ..services import agent_tools

router=APIRouter(prefix='/internal/agent-runs',tags=['Harness control plane'],dependencies=[Depends(harness_only)])


class RunEnvelope(BaseModel):
    run_id: str
    credential: str
    expires_at: datetime
    context: dict


@router.post('/claim',response_model=RunEnvelope,responses={204:{'description':'No queued run'}})
def claim(response: Response,db=Depends(db_session)):
    response.headers['Cache-Control']='no-store'
    envelope=agent_tools.claim(db)
    return envelope if envelope else Response(status_code=204)


@router.post('/{rid}/complete',status_code=204)
def complete(rid: str,db=Depends(db_session)):
    agent_tools.complete(db,rid)
