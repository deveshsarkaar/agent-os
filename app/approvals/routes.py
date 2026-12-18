
from fastapi import APIRouter,Depends,Header
from pydantic import BaseModel
from sqlalchemy.orm import Session
from ..db import get_db
from ..models import User
from ..security import current_user,resolve_tenant
from . import service
router=APIRouter(prefix="/api/approvals",tags=["approvals"])
class Req(BaseModel):
    run_id:int
    step:str
    payload:dict={}
class Dec(BaseModel):
    decision:str
    note:str=""
@router.post("")
def create(req:Req,user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    return {"id":service.request(db,resolve_tenant(user,db,x_tenant_id),req.run_id,req.step,req.payload,user.id)}
@router.get("")
def lst(status:str|None=None,user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    return {"approvals":service.list_approvals(db,resolve_tenant(user,db,x_tenant_id),status)}
@router.post("/{approval_id}/decide")
def decide(approval_id:int,req:Dec,user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    return service.decide(db,resolve_tenant(user,db,x_tenant_id),approval_id,req.decision,req.note,user.id)
