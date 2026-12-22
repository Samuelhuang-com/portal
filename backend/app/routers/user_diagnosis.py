"""
使用者權限診斷（唯讀，僅系統管理員）
GET /api/v1/user-diagnosis/{user_id}

使用者反映「看不到」時，供系統管理員查原因。不簽發該使用者的 token、不寫入任何資料
（2026-12-22 Samuel 裁示採此方案，不做切換身分）。

這裡只回傳判斷所需的權限資料；「哪個選單看得到」由前端用側邊欄同一套
applyMenuConfig()／filterMenuByPermissions() 計算，避免兩邊各寫一份規則而不一致。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.cycle_purchase_database import get_cycle_purchase_db
from app.core.database import get_db
from app.core.permission_locks import get_locked_keys
from app.dependencies import get_user_permissions, is_system_admin
from app.models.cycle_purchase_company import CyclePurchaseCompany
from app.models.cycle_purchase_reference import CyclePurchaseDepartment
from app.models.role_permission import RolePermission
from app.models.user import User
from app.models.user_department import UserDepartment
from app.models.user_role import UserRole
from app.routers.auth import _get_user_departments, _get_user_roles
from app.routers.cycle_purchase_requests import _UNRESTRICTED_LIST_PERMS
from app.routers.role_permissions import PERMISSION_DEFINITIONS
from app.routers.utility import _allowed_emails as _utility_allowed_emails
from app.routers.war_room import is_war_room_allowed
from app.routers.work_journal_path import is_staff_path_allowed
from app.schemas.auth import UserDepartmentInfo
from app.services.cycle_purchase_company_scope import DEFAULT_COMPANY_CODE, visible_codes_for_user
from app.services.cycle_purchase_request_service import get_user_cp_department_ids

router = APIRouter()


class PermissionDef(BaseModel):
    key: str
    label: str
    group: str


class CpCompany(BaseModel):
    code: str
    name: str
    visible: bool


class CpDepartment(BaseModel):
    id: int
    name: str
    company_code: str
    company_name: str
    company_visible: bool
    via: list[str]              # 部門成員／承辦人


class CyclePurchaseScope(BaseModel):
    companies: list[CpCompany]          # 全部啟用中的週採公司
    default_code: str | None            # 未切換時看到的公司
    departments: list[CpDepartment]     # 使用者的週採部門
    list_scope: str                     # 請購單清單：all／own／none
    edit_scope: str                     # 請購單編輯：all／own／none
    create_scope: str                   # 請購單新增：all／own／none


def _cycle_purchase_scope(target: User, perms: set[str], db: Session, cp_db: Session) -> CyclePurchaseScope:
    """公司可見範圍與部門範圍，判斷沿用週採本身的函式（company_scope／request router）。"""
    visible = visible_codes_for_user(db, cp_db, target)
    companies = (
        cp_db.query(CyclePurchaseCompany)
        .filter(CyclePurchaseCompany.is_active.is_(True))
        .order_by(CyclePurchaseCompany.code)
        .all()
    )
    names = {c.code: c.name for c in companies}

    member_ids = {
        str(r[0]) for r in db.query(UserDepartment.department_id)
        .filter(UserDepartment.user_id == target.id).all()
    }
    dept_ids = get_user_cp_department_ids(cp_db, db, target.id)
    departments = []
    if dept_ids:
        rows = (
            cp_db.query(CyclePurchaseDepartment)
            .filter(CyclePurchaseDepartment.id.in_(dept_ids))
            .order_by(CyclePurchaseDepartment.company_code, CyclePurchaseDepartment.dept_name)
            .all()
        )
        for d in rows:
            via = []
            if d.source_department_id in member_ids:
                via.append("部門成員")
            if d.owner_user_id == target.id:
                via.append("承辦人")
            departments.append(CpDepartment(
                id=d.id,
                name=d.dept_name,
                company_code=d.company_code,
                company_name=names.get(d.company_code, d.company_code),
                company_visible=d.company_code in visible,
                via=via,
            ))

    has = lambda *keys: "*" in perms or any(k in perms for k in keys)  # noqa: E731
    if not has("cycle_purchase_view", "cycle_purchase_request"):
        list_scope = "none"
    else:
        list_scope = "all" if has(*_UNRESTRICTED_LIST_PERMS) else "own"
    if not has("cycle_purchase_request"):
        edit_scope = "none"
    else:
        edit_scope = "all" if has("cycle_purchase_view") else "own"
    if not has("cycle_purchase_buyer", "cycle_purchase_request_create"):
        create_scope = "none"
    else:
        create_scope = "all" if has("cycle_purchase_buyer") else "own"

    default_code = None
    if visible:
        default_code = DEFAULT_COMPANY_CODE if DEFAULT_COMPANY_CODE in visible else sorted(visible)[0]
    return CyclePurchaseScope(
        companies=[CpCompany(code=c.code, name=c.name, visible=c.code in visible) for c in companies],
        default_code=default_code,
        departments=departments,
        list_scope=list_scope,
        edit_scope=edit_scope,
        create_scope=create_scope,
    )


class UserDiagnosisOut(BaseModel):
    user_id: str
    email: str
    full_name: str
    is_active: bool
    must_change_password: bool
    roles: list[str]
    departments: list[UserDepartmentInfo]
    permissions: list[str]      # 實際生效，與該使用者 /auth/me 相同（system_admin 為 ["*"]）
    granted_keys: list[str]     # 角色有勾選的 key（尚未扣除「限系統管理員」鎖定）
    locked_keys: list[str]      # 目前被「限系統管理員」鎖定的 key
    definitions: list[PermissionDef]
    # .env email 白名單（系統管理員也受限）
    war_room_allowed: bool
    utility_allowed: bool
    staff_path_allowed: bool
    cycle_purchase: CyclePurchaseScope


@router.get(
    "/{user_id}",
    response_model=UserDiagnosisOut,
    dependencies=[Depends(is_system_admin)],
)
def diagnose_user(
    user_id: str,
    db: Session = Depends(get_db),
    cp_db: Session = Depends(get_cycle_purchase_db),
):
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="使用者不存在")

    granted = (
        db.query(RolePermission.permission_key)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .filter(UserRole.user_id == target.id)
        .distinct()
        .all()
    )
    utility_emails = _utility_allowed_emails()
    permissions = get_user_permissions(target.id, db)

    return UserDiagnosisOut(
        user_id=target.id,
        email=target.email,
        full_name=target.full_name or "",
        is_active=bool(target.is_active),
        must_change_password=bool(target.must_change_password),
        roles=_get_user_roles(target.id, db),
        departments=_get_user_departments(target.id, db),
        permissions=sorted(permissions),
        granted_keys=sorted(r[0] for r in granted),
        locked_keys=sorted(get_locked_keys(db)),
        definitions=[
            PermissionDef(key=d["key"], label=d["label"], group=d["group"])
            for d in PERMISSION_DEFINITIONS
        ],
        war_room_allowed=is_war_room_allowed(target),
        # 水電白名單留空＝不限制（與 utility._allowlist 相同）
        utility_allowed=not utility_emails or (target.email or "").lower() in utility_emails,
        staff_path_allowed=is_staff_path_allowed(target),
        cycle_purchase=_cycle_purchase_scope(target, set(permissions), db, cp_db),
    )
