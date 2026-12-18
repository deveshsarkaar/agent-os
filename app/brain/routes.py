
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import store
router=APIRouter(prefix="/api/brain",tags=["brain"])
class DocIn(BaseModel):
    kind:str
    title:str
    body:str
    source:str|None=None
def _tenant(user,db,header): return resolve_tenant(user,db,header)
@router.post("/documents")
def create(req:DocIn,user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    return {"id":store.upsert_document(db,_tenant(user,db,x_tenant_id),req.kind,req.title,req.body,req.source)}
@router.get("/search")
def do_search(q:str="",user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    return {"results":store.search(db,_tenant(user,db,x_tenant_id),q)}
@router.delete("/documents/{document_id}")
def delete(document_id:str,user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    if not store.delete_document(db,_tenant(user,db,x_tenant_id),document_id):
        raise HTTPException(404,"not found")
    return {"deleted":True}
