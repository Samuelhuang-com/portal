"""行動計劃服務：草稿編輯、發布版本、複製歷史版本、儀表板彙總、Excel 匯出。

規則（2026-12-17 Samuel 決定）：
- 每次「儲存」只更新草稿，並寫入逐欄修改紀錄；「發布版本」才產生新版本快照。
- 有未儲存修改時，前端會在發布前提醒（後端不追蹤未存檔狀態）。
- 編輯權限以使用者所屬部門為準；編輯時可切換部門，但必須是使用者所屬之一，並記錄所選部門。
- 複製歷史版本：把該版本整包複製為草稿（再發布即成新版本）。
- 時間軸月份狀態：planned（計畫）／done（完成）／deferred（延後）。
"""
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.time import twnow
from app.models.action_plan import (
    ActionPlanVersion, ActionPlanItem, ActionPlanItemMonth, ActionPlanChangeLog,
)

EDITABLE_FIELDS = (
    "name", "weight", "need_dept", "vendor", "approval_date",
    "owner", "members", "owner_dept", "remark",
)
MONTH_STATES = ("planned", "done", "deferred")


class ActionPlanError(Exception):
    """業務錯誤，router 轉成 HTTP 4xx。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ── 版本取得 ────────────────────────────────────────────────

def get_draft(db: Session, year: int) -> Optional[ActionPlanVersion]:
    return (
        db.query(ActionPlanVersion)
        .filter(ActionPlanVersion.plan_year == year, ActionPlanVersion.status == "draft")
        .first()
    )


def get_or_create_draft(db: Session, year: int, user: str) -> ActionPlanVersion:
    draft = get_draft(db, year)
    if draft is None:
        # 沒有草稿時，以最新發布版本為底建立草稿
        latest = latest_published(db, year)
        draft = ActionPlanVersion(
            plan_year=year, status="draft", based_on_version_id=latest.id if latest else None,
            created_by=user, created_at=twnow(),
        )
        db.add(draft)
        db.flush()
        if latest:
            _clone_items(db, latest, draft)
        db.commit()
    return draft


def latest_published(db: Session, year: int) -> Optional[ActionPlanVersion]:
    return (
        db.query(ActionPlanVersion)
        .filter(ActionPlanVersion.plan_year == year, ActionPlanVersion.status == "published")
        .order_by(ActionPlanVersion.version_no.desc())
        .first()
    )


def list_versions(db: Session, year: int) -> list[ActionPlanVersion]:
    return (
        db.query(ActionPlanVersion)
        .filter(ActionPlanVersion.plan_year == year, ActionPlanVersion.status == "published")
        .order_by(ActionPlanVersion.version_no.desc())
        .all()
    )


def _clone_items(db: Session, src: ActionPlanVersion, dst: ActionPlanVersion) -> None:
    """把 src 的所有項目與月份狀態複製到 dst（dst 必須已 flush）。"""
    for it in src.items:
        new_it = ActionPlanItem(
            version_id=dst.id, item_key=it.item_key, section=it.section, item_no=it.item_no,
            name=it.name, weight=it.weight, need_dept=it.need_dept, vendor=it.vendor,
            approval_date=it.approval_date, owner=it.owner, members=it.members,
            owner_dept=it.owner_dept, remark=it.remark, sort_order=it.sort_order,
        )
        db.add(new_it)
        db.flush()
        for m in it.months:
            db.add(ActionPlanItemMonth(item_id=new_it.id, ym=m.ym, state=m.state))


def _clear_items(db: Session, version: ActionPlanVersion) -> None:
    for it in list(version.items):
        db.delete(it)
    db.flush()


# ── 權限 ────────────────────────────────────────────────

def check_dept_access(user_depts: Iterable[str], dept: str) -> None:
    if dept not in set(user_depts):
        raise ActionPlanError(403, f"您不屬於「{dept}」部門，無法以此部門編輯")


# ── 編輯 ────────────────────────────────────────────────

def _log(db: Session, draft: ActionPlanVersion, item_key: str, field: str,
         old, new, dept: str, user: str) -> None:
    db.add(ActionPlanChangeLog(
        version_id=draft.id, item_key=item_key, field=field,
        old_value=None if old is None else str(old),
        new_value=None if new is None else str(new),
        dept=dept, changed_by=user, changed_at=twnow(),
    ))


def update_item(db: Session, draft: ActionPlanVersion, item: ActionPlanItem,
                changes: dict, dept: str, user: str, user_depts: Iterable[str]) -> ActionPlanItem:
    check_dept_access(user_depts, dept)
    if item.version_id != draft.id:
        raise ActionPlanError(400, "只能編輯草稿版本的項目")
    for field, new in changes.items():
        if field not in EDITABLE_FIELDS:
            raise ActionPlanError(400, f"欄位不可編輯：{field}")
        old = getattr(item, field)
        if (old or None) != (new or None):
            setattr(item, field, new)
            _log(db, draft, item.item_key, field, old, new, dept, user)
    db.commit()
    db.refresh(item)
    return item


def _apply_month(db: Session, draft: ActionPlanVersion, item: ActionPlanItem, ym: str,
                 state: Optional[str], dept: str, user: str) -> bool:
    """套用單一月份狀態；回傳是否有變更（不 commit）。"""
    _validate_ym(ym)
    if state is not None and state not in MONTH_STATES:
        raise ActionPlanError(400, f"狀態只能是 planned／done／deferred，收到：{state}")
    row = next((m for m in item.months if m.ym == ym), None)
    old = row.state if row else None
    if old == state:
        return False
    if state is None:
        if row:
            db.delete(row)
            item.months.remove(row)
    elif row:
        row.state = state
    else:
        new_row = ActionPlanItemMonth(item_id=item.id, ym=ym, state=state)
        db.add(new_row)
        item.months.append(new_row)
    _log(db, draft, item.item_key, f"month:{ym}", old, state, dept, user)
    return True


def set_month_state(db: Session, draft: ActionPlanVersion, item: ActionPlanItem, ym: str,
                    state: Optional[str], dept: str, user: str, user_depts: Iterable[str]) -> None:
    check_dept_access(user_depts, dept)
    if _apply_month(db, draft, item, ym, state, dept, user):
        db.commit()


def set_month_states_bulk(db: Session, draft: ActionPlanVersion, item: ActionPlanItem, yms: list[str],
                          state: Optional[str], dept: str, user: str, user_depts: Iterable[str]) -> int:
    """一次套用多個月份（區間選取用）；回傳實際變更的月數。"""
    check_dept_access(user_depts, dept)
    if not yms:
        raise ActionPlanError(400, "沒有選取任何月份")
    changed = 0
    for ym in sorted(set(yms)):
        if _apply_month(db, draft, item, ym, state, dept, user):
            changed += 1
    db.commit()
    return changed


def _validate_ym(ym: str) -> None:
    try:
        datetime.strptime(ym, "%Y-%m")
    except ValueError:
        raise ActionPlanError(400, f"月份格式需為 YYYY-MM：{ym}")


# ── 發布 / 複製 ───────────────────────────────────────────

def publish(db: Session, year: int, user: str, note: Optional[str]) -> ActionPlanVersion:
    draft = get_draft(db, year)
    if draft is None:
        raise ActionPlanError(400, "沒有可發布的草稿")
    if not draft.items:
        raise ActionPlanError(400, "草稿沒有任何項目，無法發布")
    last = (
        db.query(ActionPlanVersion.version_no)
        .filter(ActionPlanVersion.plan_year == year, ActionPlanVersion.status == "published")
        .order_by(ActionPlanVersion.version_no.desc())
        .first()
    )
    next_no = (last[0] if last and last[0] else 0) + 1
    draft.status = "published"
    draft.version_no = next_no
    draft.note = note
    draft.published_by = user
    draft.published_at = twnow()
    db.flush()
    # 發布後保留一份新草稿，以便繼續編輯
    new_draft = ActionPlanVersion(
        plan_year=year, status="draft", based_on_version_id=draft.id,
        created_by=user, created_at=twnow(),
    )
    db.add(new_draft)
    db.flush()
    _clone_items(db, draft, new_draft)
    db.commit()
    return draft


def copy_version_to_draft(db: Session, year: int, src_id: int, user: str) -> ActionPlanVersion:
    src = db.get(ActionPlanVersion, src_id)
    if src is None or src.plan_year != year or src.status != "published":
        raise ActionPlanError(404, "找不到該歷史版本")
    draft = get_or_create_draft(db, year, user)
    _clear_items(db, draft)
    _clone_items(db, src, draft)
    draft.based_on_version_id = src.id
    db.add(ActionPlanChangeLog(
        version_id=draft.id, item_key="*", field="copy_from_version",
        old_value=None, new_value=str(src.version_no), dept=None,
        changed_by=user, changed_at=twnow(),
    ))
    db.commit()
    return draft


# ── 儀表板 ───────────────────────────────────────────────

def dashboard(db: Session, version: ActionPlanVersion) -> dict:
    """依 YYYY-MM 彙總計畫／完成／延後月數，並算完成率與各區段統計。

    完成率 = 完成 ÷ （計畫＋完成＋延後）。
    """
    keys = ("planned", "done", "deferred")
    buckets: dict[str, dict] = {}
    by_section: dict[str, dict] = {}
    for it in version.items:
        sec = by_section.setdefault(it.section, {"section": it.section, "planned": 0, "done": 0, "deferred": 0, "items": 0})
        sec["items"] += 1
        for m in it.months:
            if m.state not in keys:
                continue
            b = buckets.setdefault(m.ym, {"ym": m.ym, "planned": 0, "done": 0, "deferred": 0})
            b[m.state] += 1
            sec[m.state] += 1
    rows = []
    cum_total = cum_done = 0
    for ym in sorted(buckets):
        b = buckets[ym]
        total = b["planned"] + b["done"] + b["deferred"]
        cum_total += total
        cum_done += b["done"]
        b["total"] = total
        b["rate"] = round(b["done"] / total * 100, 1) if total else 0.0
        b["cum_rate"] = round(cum_done / cum_total * 100, 1) if cum_total else 0.0
        rows.append(b)
    totals = {k: sum(r[k] for r in rows) for k in keys}
    grand = sum(totals.values())
    for sec in by_section.values():
        t = sec["planned"] + sec["done"] + sec["deferred"]
        sec["total"] = t
        sec["rate"] = round(sec["done"] / t * 100, 1) if t else 0.0
    return {
        "version_id": version.id,
        "version_no": version.version_no,
        "item_count": len(version.items),
        "totals": {**totals, "total": grand, "rate": round(totals["done"] / grand * 100, 1) if grand else 0.0},
        "by_month": rows,
        "by_section": list(by_section.values()),
    }


# ── 匯出 ────────────────────────────────────────────────

def export_rows(version: ActionPlanVersion) -> tuple[list[str], list[list]]:
    """回傳 (月份欄位清單, 列資料)，供 Excel 匯出使用。"""
    months = sorted({m.ym for it in version.items for m in it.months})
    header = [
        "項次", "資訊2027年度專案項目", "佔比", "需求部門", "協發廠商", "需求簽呈核准日",
        "專案負責人", "專案成員", "負責部門", "備註",
    ] + months
    rows = []
    for it in sorted(version.items, key=lambda x: x.sort_order):
        state_by_ym = {m.ym: m.state for m in it.months}
        rows.append([
            it.item_no, it.name, it.weight, it.need_dept, it.vendor, it.approval_date,
            it.owner, it.members, it.owner_dept, it.remark,
        ] + [_month_label(state_by_ym.get(ym)) for ym in months])
    return header, rows


def _month_label(state: Optional[str]) -> str:
    return {"planned": "計畫", "done": "完成", "deferred": "延後"}.get(state or "", "")
