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

from app.core.database import get_db
from app.core.permission_locks import get_locked_keys
from app.dependencies import get_user_permissions, is_system_admin
from app.models.role_permission import RolePermission
from app.models.user import User
from app.models.user_role import UserRole
from app.routers.auth import _get_user_departments, _get_user_roles
from app.routers.role_permissions import PERMISSION_DEFINITIONS
from app.routers.utility import _allowed_emails as _utility_allowed_emails
from app.routers.war_room import is_war_room_allowed
from app.routers.work_journal_path import is_staff_path_allowed
from app.schemas.auth import UserDepartmentInfo

router = APIRouter()


class PermissionDef(BaseModel):
    key: str
    label: str
    group: str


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


@router.get(
    "/{user_id}",
    response_model=UserDiagnosisOut,
    dependencies=[Depends(is_system_admin)],
)
def diagnose_user(user_id: str, db: Session = Depends(get_db)):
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

    return UserDiagnosisOut(
        user_id=target.id,
        email=target.email,
        full_name=target.full_name or "",
        is_active=bool(target.is_active),
        must_change_password=bool(target.must_change_password),
        roles=_get_user_roles(target.id, db),
        departments=_get_user_departments(target.id, db),
        permissions=sorted(get_user_permissions(target.id, db)),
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
    )
