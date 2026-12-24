"""
線上需求單 API（2026-12-24），prefix /api/v1/requirement-requests

權限：
  requirement_request_use → 填寫、查看與修改「自己的」需求單
  dev_log_manage          → 查看全部、回覆（開發統計需求管理者）
自己的單在狀態「待評估」「退回」時可修改；退回後修改存檔會回到「待評估」。
建立時同步建立 requirements 一筆（REQ-xxxx），狀態以該筆為準。
附件存 uploads/requirement_requests/<id>/，下載一律走本 API（需登入）。
"""
import json
import uuid
from datetime import date
from pathlib import Path
from typing import List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permission_locks import get_locked_keys
from app.core.time import twnow
from app.dependencies import get_user_permissions, require_any_permission
from app.models.reference_data import Company, RefDepartment
from app.models.requirement import Requirement
from app.models.requirement_request import RequirementRequest, RequirementRequestFile
from app.models.user import User
from app.services.dev_log_service import apply_requirement_fields, req_no

router = APIRouter()

USE = "requirement_request_use"
MANAGE = "dev_log_manage"
_access = require_any_permission(USE, MANAGE)

EDITABLE_STATUSES = ("待評估", "退回")
UPLOAD_ROOT = Path("uploads/requirement_requests")
MAX_FILES = 10
MAX_FILE_BYTES = 20 * 1024 * 1024
# 副檔名白名單 → 回傳的 Content-Type（不採信瀏覽器送來的值；不收 html／svg／執行檔）
ALLOWED_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain", ".csv": "text/csv",
}


# ── 輸入格式 ────────────────────────────────────────────────────────────────

class _Model(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class FlowStep(_Model):
    who: str = Field("", max_length=60)
    action: str = Field("", max_length=500)


class ChartNeed(_Model):
    type: Literal["number", "bar", "line", "pie", "stack", "table"]
    question: str = Field(..., min_length=1, max_length=300)


class Content(_Model):
    problem: str = Field(..., min_length=1, max_length=2000)
    expected: str = Field(..., min_length=1, max_length=3000)
    acceptance: str = Field(..., min_length=1, max_length=2000)
    users: str = Field("", max_length=300)
    flow: List[FlowStep] = Field(default_factory=list, max_length=15)
    charts: List[ChartNeed] = Field(default_factory=list, max_length=10)
    has_calc: bool = False
    formula: str = Field("", max_length=2000)
    example: str = Field("", max_length=2000)
    urgency: Literal["高", "中", "低"] = "中"
    due_date: Optional[date] = None
    urls: List[str] = Field(default_factory=list, max_length=10)

    @field_validator("urls")
    @classmethod
    def _http_only(cls, v: List[str]) -> List[str]:
        out = []
        for u in (x.strip() for x in v):
            if not u:
                continue
            parts = urlsplit(u)
            if parts.scheme not in ("http", "https") or not parts.netloc or len(u) > 1000:
                raise ValueError("參考網站必須是 http:// 或 https:// 開頭的網址")
            out.append(u)
        return out


class RequestIn(_Model):
    company_id: int
    department_id: int
    requester_name: str = Field(..., min_length=1, max_length=60)
    kind: Literal["modify", "new"]
    module_key: str = Field("", max_length=120)
    module_name: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=200)
    content: Content


class ReplyIn(_Model):
    it_reply: str = Field("", max_length=4000)


# ── 共用 ────────────────────────────────────────────────────────────────────

CHART_LABELS = {"number": "大數字", "bar": "長條圖", "line": "折線圖", "pie": "圓餅圖",
                "stack": "堆疊長條圖", "table": "表格"}


def _is_manager(user: User, db: Session) -> bool:
    perms = get_user_permissions(user.id, db)
    return "*" in perms or MANAGE in perms


def _get_owned(request_id: int, user: User, db: Session) -> RequirementRequest:
    r = db.query(RequirementRequest).filter(RequirementRequest.id == request_id).first()
    # 不是自己的單、又不是管理者：回 404，不透露該編號是否存在
    if r is None or (r.created_by != user.id and not _is_manager(user, db)):
        raise HTTPException(status_code=404, detail="找不到需求單")
    return r


def _requirement(r: RequirementRequest, db: Session) -> Optional[Requirement]:
    if not r.requirement_id:
        return None
    return db.query(Requirement).filter(Requirement.id == r.requirement_id).first()


def _can_edit(r: RequirementRequest, req: Optional[Requirement], user: User, db: Session) -> bool:
    if _is_manager(user, db):
        return True
    return r.created_by == user.id and (req is None or req.status in EDITABLE_STATUSES)


def _require_edit(r: RequirementRequest, user: User, db: Session) -> None:
    if not _can_edit(r, _requirement(r, db), user, db):
        raise HTTPException(status_code=403, detail="資訊部已受理，不能再修改；要變更請另開一張需求單")


def _company_department(body: RequestIn, db: Session) -> tuple[str, str]:
    company = db.query(Company).filter(Company.id == body.company_id, Company.is_active == True).first()  # noqa: E712
    if not company:
        raise HTTPException(status_code=400, detail="公司別不存在或已停用")
    dept = db.query(RefDepartment).filter(
        RefDepartment.id == body.department_id,
        RefDepartment.company_id == body.company_id,
        RefDepartment.is_active == True,  # noqa: E712
    ).first()
    if not dept:
        raise HTTPException(status_code=400, detail="部門不屬於所選公司，或已停用")
    return company.name, dept.name


def _description(r: RequirementRequest) -> str:
    """組出開發統計「需求」的描述文字（也是「複製全文」的內容）。"""
    c = json.loads(r.content or "{}")
    lines = [
        f"線上需求單：/requirement-requests?open={r.id}",
        f"公司／部門／姓名：{r.company_name}／{r.department_name}／{r.requester_name}",
        f"類型：{'修改現行模組' if r.kind == 'modify' else '新增功能'}　模組：{r.module_name}",
        f"急迫度：{c.get('urgency', '中')}　希望上線日：{c.get('due_date') or '未指定'}",
        "", "【現在的問題】", c.get("problem", ""),
        "", "【希望變成】", c.get("expected", ""),
        "", "【做到什麼算完成】", c.get("acceptance", ""),
    ]
    if c.get("users"):
        lines += ["", "【誰會用、多久用一次】", c["users"]]
    if c.get("flow"):
        lines += ["", "【作業流程】"] + [
            f"{i}. {s.get('who') or '（未填誰做）'}：{s.get('action', '')}" for i, s in enumerate(c["flow"], 1)]
    if c.get("charts"):
        lines += ["", "【圖表】"] + [
            f"- {CHART_LABELS.get(x['type'], x['type'])}：{x['question']}" for x in c["charts"]]
    if c.get("has_calc"):
        lines += ["", "【算法】", c.get("formula", ""), "", "【驗算範例】", c.get("example", "")]
    if c.get("urls"):
        lines += ["", "【參考網站】"] + c["urls"]
    return "\n".join(lines)


def _file_dict(f: RequirementRequestFile) -> dict:
    return {"id": f.id, "name": f.orig_name, "content_type": f.content_type, "size": f.size,
            "is_image": f.content_type.startswith("image/")}


def _summary(r: RequirementRequest, req: Optional[Requirement], file_count: int) -> dict:
    return {
        "id": r.id,
        "req_no": req_no(r.requirement_id) if r.requirement_id else None,
        "status": req.status if req else None,
        "company_name": r.company_name, "department_name": r.department_name,
        "requester_name": r.requester_name, "kind": r.kind, "module_name": r.module_name,
        "title": r.title,
        "urgency": json.loads(r.content or "{}").get("urgency", "中"),
        "file_count": file_count,
        "has_reply": bool(r.it_reply),
        "created_at": r.created_at.isoformat(timespec="minutes"),
        "updated_at": r.updated_at.isoformat(timespec="minutes"),
    }


def _detail(r: RequirementRequest, user: User, db: Session) -> dict:
    req = _requirement(r, db)
    files = db.query(RequirementRequestFile).filter_by(request_id=r.id).order_by(RequirementRequestFile.id).all()
    return {
        **_summary(r, req, len(files)),
        "company_id": r.company_id, "department_id": r.department_id, "module_key": r.module_key,
        "content": json.loads(r.content or "{}"),
        "it_reply": r.it_reply or "",
        "files": [_file_dict(f) for f in files],
        "full_text": f"# {r.title}\n\n{_description(r)}"
                     + (f"\n\n【附件】\n" + "\n".join(f"- {f.orig_name}" for f in files) if files else ""),
        "can_edit": _can_edit(r, req, user, db),
        "can_reply": _is_manager(user, db),
    }


def _sync_requirement(r: RequirementRequest, req: Requirement, who: str) -> None:
    data = {
        "title": r.title[:300],
        "description": _description(r),
        "requester": f"{r.company_name}／{r.department_name}／{r.requester_name}"[:120],
        "module": r.module_name[:120],
        "priority": json.loads(r.content).get("urgency", "中"),
    }
    if req.status is None or req.status in EDITABLE_STATUSES:
        data["status"] = "待評估"
    apply_requirement_fields(req, data, who, twnow())


def _who(user: User) -> str:
    return (getattr(user, "full_name", None) or user.email or "")[:120]


# ── API ─────────────────────────────────────────────────────────────────────

@router.get("/meta", summary="表單需要的設定：模組清單可見的權限 key、附件限制")
def meta(user: User = Depends(_access), db: Session = Depends(get_db)):
    perms = get_user_permissions(user.id, db)
    if "*" in perms:
        visible = ["*"]
    else:
        # 「限系統管理員」鎖定的群組不出現在模組下拉（settings/roles）
        from app.routers.role_permissions import PERMISSION_DEFINITIONS
        locked = get_locked_keys(db)
        visible = [d["key"] for d in PERMISSION_DEFINITIONS if d["key"] not in locked]
    return {
        "visible_keys": visible,
        "is_manager": "*" in perms or MANAGE in perms,
        "max_files": MAX_FILES,
        "max_file_mb": MAX_FILE_BYTES // 1024 // 1024,
        "allowed_ext": sorted(ALLOWED_TYPES),
    }


@router.get("", summary="需求單清單（一般使用者只看得到自己的）")
def list_requests(user: User = Depends(_access), db: Session = Depends(get_db)):
    q = db.query(RequirementRequest)
    if not _is_manager(user, db):
        q = q.filter(RequirementRequest.created_by == user.id)
    rows = q.order_by(RequirementRequest.id.desc()).all()
    reqs = {x.id: x for x in db.query(Requirement).filter(
        Requirement.id.in_([r.requirement_id for r in rows if r.requirement_id])).all()}
    counts: dict[int, int] = {}
    for (rid,) in db.query(RequirementRequestFile.request_id).filter(
            RequirementRequestFile.request_id.in_([r.id for r in rows])).all():
        counts[rid] = counts.get(rid, 0) + 1
    return [_summary(r, reqs.get(r.requirement_id), counts.get(r.id, 0)) for r in rows]


@router.post("", status_code=201, summary="送出需求單")
def create_request(body: RequestIn, user: User = Depends(_access), db: Session = Depends(get_db)):
    company_name, department_name = _company_department(body, db)
    now = twnow()
    r = RequirementRequest(
        **body.model_dump(exclude={"content"}),
        company_name=company_name, department_name=department_name,
        content=json.dumps(body.content.model_dump(mode="json"), ensure_ascii=False),
        created_by=user.id, created_at=now, updated_at=now,
    )
    db.add(r)
    db.flush()
    req = Requirement(created_by=_who(user), created_at=now, status="待評估")
    _sync_requirement(r, req, _who(user))
    db.add(req)
    db.flush()
    r.requirement_id = req.id
    db.commit()
    return _detail(r, user, db)


@router.get("/{request_id}", summary="需求單內容")
def get_request(request_id: int, user: User = Depends(_access), db: Session = Depends(get_db)):
    return _detail(_get_owned(request_id, user, db), user, db)


@router.put("/{request_id}", summary="修改需求單")
def update_request(request_id: int, body: RequestIn, user: User = Depends(_access), db: Session = Depends(get_db)):
    r = _get_owned(request_id, user, db)
    _require_edit(r, user, db)
    # 公司／部門沒變就保留原名稱（主檔之後停用或改名，舊單仍可修改其他欄位）
    if (body.company_id, body.department_id) != (r.company_id, r.department_id):
        r.company_name, r.department_name = _company_department(body, db)
    for k, v in body.model_dump(exclude={"content"}).items():
        setattr(r, k, v)
    r.content = json.dumps(body.content.model_dump(mode="json"), ensure_ascii=False)
    r.updated_at = twnow()
    req = _requirement(r, db)
    if req is not None:
        _sync_requirement(r, req, _who(user))
    db.commit()
    return _detail(r, user, db)


@router.put("/{request_id}/reply", summary="資訊部回覆（限需求管理者）")
def reply_request(request_id: int, body: ReplyIn, user: User = Depends(_access), db: Session = Depends(get_db)):
    if not _is_manager(user, db):
        raise HTTPException(status_code=403, detail="權限不足（需要 dev_log_manage）")
    r = _get_owned(request_id, user, db)
    r.it_reply = body.it_reply or None
    r.updated_at = twnow()
    db.commit()
    return _detail(r, user, db)


@router.post("/{request_id}/files", summary="上傳附件／貼圖")
def upload_files(
    request_id: int,
    files: List[UploadFile] = File(...),
    user: User = Depends(_access),
    db: Session = Depends(get_db),
):
    r = _get_owned(request_id, user, db)
    _require_edit(r, user, db)
    existing = db.query(RequirementRequestFile).filter_by(request_id=r.id).count()
    if existing + len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"每張需求單最多 {MAX_FILES} 個附件")

    # 全部檢查過才寫檔，避免一半成功一半失敗
    checked: list[tuple[str, str, str, bytes]] = []
    for f in files:
        name = Path((f.filename or "").replace("\\", "/")).name
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_TYPES:
            raise HTTPException(status_code=400, detail=f"不支援的檔案類型：{name}")
        data = f.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail=f"檔案超過 {MAX_FILE_BYTES // 1024 // 1024}MB：{name}")
        if not data:
            raise HTTPException(status_code=400, detail=f"檔案是空的：{name}")
        if ALLOWED_TYPES[ext].startswith("image/") and not _is_image(data):
            raise HTTPException(status_code=400, detail=f"圖片內容無法辨識：{name}")
        checked.append((name[-255:], ext, ALLOWED_TYPES[ext], data))

    folder = UPLOAD_ROOT / str(r.id)
    folder.mkdir(parents=True, exist_ok=True)
    for name, ext, content_type, data in checked:
        stored = f"{uuid.uuid4().hex}{ext}"
        (folder / stored).write_bytes(data)
        db.add(RequirementRequestFile(request_id=r.id, orig_name=name, stored_name=stored,
                                      content_type=content_type, size=len(data), uploaded_at=twnow()))
    r.updated_at = twnow()
    db.commit()
    return _detail(r, user, db)


def _is_image(data: bytes) -> bool:
    return (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")
            or data.startswith((b"GIF87a", b"GIF89a"))
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))


def _get_file(r: RequirementRequest, file_id: int, db: Session) -> RequirementRequestFile:
    f = db.query(RequirementRequestFile).filter_by(id=file_id, request_id=r.id).first()
    if f is None:
        raise HTTPException(status_code=404, detail="找不到附件")
    return f


@router.get("/{request_id}/files/{file_id}", summary="下載附件")
def download_file(request_id: int, file_id: int, user: User = Depends(_access), db: Session = Depends(get_db)):
    r = _get_owned(request_id, user, db)
    f = _get_file(r, file_id, db)
    path = UPLOAD_ROOT / str(r.id) / f.stored_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="附件檔案不存在")
    return FileResponse(str(path), media_type=f.content_type, filename=f.orig_name,
                        headers={"X-Content-Type-Options": "nosniff"})


@router.delete("/{request_id}/files/{file_id}", summary="移除附件")
def delete_file(request_id: int, file_id: int, user: User = Depends(_access), db: Session = Depends(get_db)):
    r = _get_owned(request_id, user, db)
    _require_edit(r, user, db)
    f = _get_file(r, file_id, db)
    path = UPLOAD_ROOT / str(r.id) / f.stored_name
    db.delete(f)
    r.updated_at = twnow()
    db.commit()
    path.unlink(missing_ok=True)
    return _detail(r, user, db)
