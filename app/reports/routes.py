
from fastapi import APIRouter,Depends,Header,Query
from sqlalchemy.orm import Session
from ..db import get_db
from ..models import User
from ..security import current_user,resolve_tenant
from .daily import build,whatsapp_text
from .summary import build_summary
router=APIRouter(prefix="/api/reports",tags=["reports"])
@router.get("/daily")
def daily(day:str,user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    r=build(db,resolve_tenant(user,db,x_tenant_id),day)
    return {**r,"whatsapp_text":whatsapp_text(r)}

@router.get("/summary")
def summary(days:int=Query(default=7,ge=1,le=90),user:User=Depends(current_user),db:Session=Depends(get_db),x_tenant_id:str=Header(default="")):
    return build_summary(db,resolve_tenant(user,db,x_tenant_id),days)
