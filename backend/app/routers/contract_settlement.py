"""
合約月結 Router（prefix 同合約：/api/v1/contract）

  GET    /{contract_id}/settlements/{period}          讀取（未儲存時依合約項目帶出）
  POST   /{contract_id}/settlements/{period}/preview  試算，不寫入
  PUT    /{contract_id}/settlements/{period}          儲存
  POST   /{contract_id}/settlements/{period}/claims   儲存並產生請款
  DELETE /{contract_id}/settlements/{period}/claims   撤銷請款
"""
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import ContractManagementException
from app.dependencies import get_current_user, get_user_permissions
from app.models.user import User
from app.services import contract_settlement as service

router = APIRouter()

PERIOD = Path(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class LineInput(BaseModel):
    item_id: int
    included: bool = True
    quantity: Optional[float] = Field(None, ge=0)
    amount_tax_excluded: Optional[float] = None


class SettlementInput(BaseModel):
    lines: List[LineInput] = []


class ClaimInput(SettlementInput):
    claim_date: date


def _run(db: Session, user: User, permission: str, fn):
    permissions = get_user_permissions(user.id, db)
    if "*" not in permissions and permission not in permissions:
        raise HTTPException(status_code=403, detail="權限不足")
    try:
        return fn()
    except ContractManagementException as e:
        db.rollback()
        raise HTTPException(status_code=e.status_code, detail={"message": e.message, "error_code": e.error_code})


def _inputs(payload: SettlementInput) -> dict:
    return {l.item_id: l.dict(exclude={"item_id"}) for l in payload.lines}


def _name(user: User) -> str:
    return getattr(user, "full_name", None) or getattr(user, "email", "") or ""


@router.get("/{contract_id}/settlements/{period}", summary="讀取月結")
def read_settlement(contract_id: str, period: str = PERIOD,
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _run(db, current_user, "contract_view",
                lambda: service.get_settlement(db, contract_id, period))


@router.post("/{contract_id}/settlements/{period}/preview", summary="月結試算")
def preview_settlement(contract_id: str, payload: SettlementInput, period: str = PERIOD,
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _run(db, current_user, "contract_view",
                lambda: service.preview(db, contract_id, period, _inputs(payload)))


@router.put("/{contract_id}/settlements/{period}", summary="儲存月結")
def save_settlement(contract_id: str, payload: SettlementInput, period: str = PERIOD,
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _run(db, current_user, "contract_create_edit",
                lambda: service.save(db, contract_id, period, _inputs(payload), _name(current_user)))


@router.post("/{contract_id}/settlements/{period}/claims", summary="月結產生請款")
def create_settlement_claims(contract_id: str, payload: ClaimInput, period: str = PERIOD,
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _run(db, current_user, "contract_create_edit",
                lambda: service.create_claims(db, contract_id, period, _inputs(payload),
                                              payload.claim_date.isoformat(), _name(current_user)))


@router.delete("/{contract_id}/settlements/{period}/claims", summary="撤銷月結請款")
def revoke_settlement_claims(contract_id: str, period: str = PERIOD,
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _run(db, current_user, "contract_create_edit",
                lambda: service.revoke_claims(db, contract_id, period))
