"""行動計劃模組 API（/api/v1/action-plan）

GET  /years/{year}/state                 草稿與已發布版本清單
GET  /years/{year}/draft/items           草稿項目（含月份狀態）
PUT  /items/{item_id}                    編輯項目欄位（需 dept 參數，屬於使用者所屬部門）
PUT  /items/{item_id}/months/{ym}        設定月份狀態 planned／done／deferred／null
PUT  /items/{item_id}/months-bulk        區間設定月份狀態（months 陣列）
POST /years/{year}/publish               發布版本（產生新版本快照）
POST /years/{year}/copy/{version_id}     複製歷史版本為草稿
GET  /years/{year}/versions              已發布版本清單
GET  /versions/{version_id}/items        某版本的項目
GET  /versions/{version_id}/changes      某版本的修改紀錄
GET  /years/{year}/dashboard             依 YYYY-MM 彙總（預設草稿，可指定 version_id）
GET  /versions/{version_id}/export       匯出 Excel
GET  /my-departments                     目前使用者所屬部門
"""
import io
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import get_current_user
from app.models.action_plan import ActionPlanVersion, ActionPlanItem, ActionPlanChangeLog
from app.models.reference_data import RefDepartment, Company as RefCompany
from app.models.user import User
from app.models.user_department import UserDepartment
from app.services import action_plan_service as svc
from app.services.action_plan_service import ActionPlanError

router = APIRouter()


def _user_depts(db: Session, user: User) -> list[str]:
    rows = (
        db.query(RefDepartment.name)
        .join(UserDepartment, UserDepartment.department_id == RefDepartment.id)
        .filter(UserDepartment.user_id == user.id)
        .all()
    )
    return [r[0] for r in rows]


def _call(fn):
    try:
        return fn()
    except ActionPlanError as e:
        raise HTTPException(status_code=e.status, detail=e.message)


def _item_out(it: ActionPlanItem) -> dict:
    return {
        "id": it.id, "item_key": it.item_key, "section": it.section, "item_no": it.item_no,
        "name": it.name, "company": it.company, "weight": it.weight, "need_dept": it.need_dept, "vendor": it.vendor,
        "approval_date": it.approval_date, "owner": it.owner, "members": it.members,
        "owner_dept": it.owner_dept, "remark": it.remark, "sort_order": it.sort_order,
        "months": {m.ym: m.state for m in it.months},
        "owners": [{"person": o.person, "task": o.task} for o in it.owners],
    }


def _version_out(v: ActionPlanVersion) -> dict:
    return {
        "id": v.id, "plan_year": v.plan_year, "version_no": v.version_no, "status": v.status,
        "based_on_version_id": v.based_on_version_id, "note": v.note,
        "published_by": v.published_by,
        "published_at": v.published_at.isoformat() if v.published_at else None,
    }


class ItemPatch(BaseModel):
    dept: str
    name: Optional[str] = None
    company: Optional[str] = None
    weight: Optional[str] = None
    need_dept: Optional[str] = None
    vendor: Optional[str] = None
    approval_date: Optional[str] = None
    owner: Optional[str] = None
    members: Optional[str] = None
    owner_dept: Optional[str] = None
    remark: Optional[str] = None


class OwnerIn(BaseModel):
    person: str
    task: Optional[str] = None


class OwnersPatch(BaseModel):
    dept: str
    owners: list[OwnerIn]


class ItemCreate(BaseModel):
    dept: str
    section: str
    name: str
    item_no: Optional[str] = None
    company: Optional[str] = None
    need_dept: Optional[str] = None
    vendor: Optional[str] = None
    approval_date: Optional[str] = None
    members: Optional[str] = None
    owner_dept: Optional[str] = None
    remark: Optional[str] = None
    owners: list[OwnerIn] = []


class OrderPatch(BaseModel):
    dept: str
    item_ids: list[int]


class MonthPatch(BaseModel):
    dept: str
    state: Optional[str] = None  # planned / done / null


class MonthsBulkPatch(BaseModel):
    dept: str
    months: list[str]
    state: Optional[str] = None  # planned / done / deferred / null


class PublishBody(BaseModel):
    note: Optional[str] = None


def _get_item_in_draft(db: Session, item_id: int) -> tuple[ActionPlanItem, ActionPlanVersion]:
    it = db.get(ActionPlanItem, item_id)
    if it is None:
        raise HTTPException(404, "找不到項目")
    v = db.get(ActionPlanVersion, it.version_id)
    if v is None or v.status != "draft":
        raise HTTPException(400, "只能編輯草稿版本")
    return it, v


@router.get("/companies")
def companies(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(RefCompany.name).filter(RefCompany.is_active == True).order_by(RefCompany.name).all()  # noqa: E712
    return [r[0] for r in rows]


@router.get("/my-departments")
def my_departments(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"departments": _user_depts(db, user)}


@router.get("/years/{year}/state")
def state(year: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    draft = _call(lambda: svc.get_or_create_draft(db, year, user.full_name))
    published = [_version_out(v) for v in svc.list_versions(db, year)]
    return {"draft": _version_out(draft), "published": published}


@router.get("/years/{year}/draft/items")
def draft_items(year: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    draft = svc.get_or_create_draft(db, year, user.full_name)
    return {"version": _version_out(draft), "items": [_item_out(i) for i in sorted(draft.items, key=lambda x: x.sort_order)]}


@router.put("/items/{item_id}")
def patch_item(item_id: int, body: ItemPatch, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    it, draft = _get_item_in_draft(db, item_id)
    changes = body.model_dump(exclude={"dept"}, exclude_unset=True)
    _call(lambda: svc.update_item(db, draft, it, changes, body.dept, user.full_name, _user_depts(db, user)))
    return _item_out(it)


@router.post("/years/{year}/draft/items")
def create_item(year: int, body: ItemCreate, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    draft = svc.get_or_create_draft(db, year, user.full_name)
    fields = {f: getattr(body, f) for f in svc.EDITABLE_FIELDS if f != "name"}
    fields["item_no"] = body.item_no
    it = _call(lambda: svc.create_item(
        db, draft, body.section, body.name, fields,
        [o.model_dump() for o in body.owners], body.dept, user.full_name, _user_depts(db, user)))
    return _item_out(it)


@router.put("/items/{item_id}/owners")
def patch_owners(item_id: int, body: OwnersPatch, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    it, draft = _get_item_in_draft(db, item_id)
    _call(lambda: svc.set_owners(db, draft, it, [o.model_dump() for o in body.owners], body.dept,
                                 user.full_name, _user_depts(db, user)))
    db.refresh(it)
    return _item_out(it)


@router.put("/years/{year}/draft/order")
def patch_order(year: int, body: OrderPatch, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    draft = svc.get_or_create_draft(db, year, user.full_name)
    _call(lambda: svc.reorder_items(db, draft, body.item_ids, body.dept, user.full_name, _user_depts(db, user)))
    db.refresh(draft)
    return {"items": [_item_out(i) for i in sorted(draft.items, key=lambda x: x.sort_order)]}


@router.put("/items/{item_id}/months/{ym}")
def patch_month(item_id: int, ym: str, body: MonthPatch, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    it, draft = _get_item_in_draft(db, item_id)
    _call(lambda: svc.set_month_state(db, draft, it, ym, body.state, body.dept, user.full_name, _user_depts(db, user)))
    db.refresh(it)
    return _item_out(it)


@router.put("/items/{item_id}/months-bulk")
def patch_months_bulk(item_id: int, body: MonthsBulkPatch, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    it, draft = _get_item_in_draft(db, item_id)
    _call(lambda: svc.set_month_states_bulk(db, draft, it, body.months, body.state, body.dept,
                                            user.full_name, _user_depts(db, user)))
    db.refresh(it)
    return _item_out(it)


@router.post("/years/{year}/publish")
def publish(year: int, body: PublishBody, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    v = _call(lambda: svc.publish(db, year, user.full_name, body.note))
    return _version_out(v)


@router.post("/years/{year}/copy/{version_id}")
def copy_version(year: int, version_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    d = _call(lambda: svc.copy_version_to_draft(db, year, version_id, user.full_name))
    return _version_out(d)


@router.get("/years/{year}/versions")
def versions(year: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [_version_out(v) for v in svc.list_versions(db, year)]


def _version_or_404(db: Session, version_id: int) -> ActionPlanVersion:
    v = db.get(ActionPlanVersion, version_id)
    if v is None:
        raise HTTPException(404, "找不到版本")
    return v


@router.get("/versions/{version_id}/items")
def version_items(version_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = _version_or_404(db, version_id)
    return {"version": _version_out(v), "items": [_item_out(i) for i in sorted(v.items, key=lambda x: x.sort_order)]}


@router.get("/versions/{version_id}/changes")
def version_changes(version_id: int, limit: int = Query(200, le=1000),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _version_or_404(db, version_id)
    rows = (
        db.query(ActionPlanChangeLog)
        .filter(ActionPlanChangeLog.version_id == version_id)
        .order_by(ActionPlanChangeLog.changed_at.desc(), ActionPlanChangeLog.id.desc())
        .limit(limit).all()
    )
    return [
        {"id": r.id, "item_key": r.item_key, "field": r.field, "old": r.old_value, "new": r.new_value,
         "dept": r.dept, "by": r.changed_by, "at": r.changed_at.isoformat()}
        for r in rows
    ]


@router.get("/years/{year}/dashboard")
def dashboard(year: int, version_id: Optional[int] = None,
              ym_from: Optional[str] = Query(None, description="YYYY-MM"),
              ym_to: Optional[str] = Query(None, description="YYYY-MM"),
              section: Optional[str] = None, owner: Optional[str] = None,
              db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if version_id is not None:
        v = _version_or_404(db, version_id)
    else:
        v = svc.get_or_create_draft(db, year, user.full_name)
    return _call(lambda: svc.dashboard(db, v, ym_from, ym_to, section, owner))


@router.get("/versions/{version_id}/export")
def export_excel(version_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    v = _version_or_404(db, version_id)
    header, rows = svc.export_rows(v)
    wb = Workbook()
    ws = wb.active
    ws.title = f"行動計劃{v.plan_year}"
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1B3A5C")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "C2"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"行動計劃_{v.plan_year}_v{v.version_no or 'draft'}.xlsx"
    from urllib.parse import quote
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"},
    )
