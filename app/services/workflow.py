from fastapi import HTTPException
from ..models import Event

def require(db, model, key):
    item=db.get(model,key)
    if item is None: raise HTTPException(404, f'{model.__name__} not found')
    return item

def record(db,kind,**details): db.add(Event(kind=kind,details=details))
def save(db,item):
    db.add(item); db.commit(); db.refresh(item); return item

def ensure(condition, message):
    if not condition: raise HTTPException(409,message)
