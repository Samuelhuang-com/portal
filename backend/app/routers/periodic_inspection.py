"""
商場／全棟週期巡檢 API Router（2026-12-25）
Prefix: /api/v1/periodic-inspection/{site}　site = mall（商場）｜full（全棟）

  GET  /{site}/dashboard?month=YYYY-MM         當月應檢統計、母項卡片、月曆格
  GET  /{site}/items?month=YYYY-MM             子項清單
  GET  /{site}/items/{ragic_id}                子項明細（含巡檢記錄）
  GET  /{site}/items/{ragic_id}/db-images      子項附圖
  POST /{site}/sync                            從 Ragic 同步（背景執行）
  GET  /{site}/verify-count、/{site}/verify-diff   與 Ragic 比對（系統管理員）
"""
import calendar
import json
from typing import Any, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.time import twnow
from app.dependencies import get_current_user, get_user_permissions, require_roles
from app.models.periodic_inspection import PeriodicInspItem
from app.models.user import User
from app.services import periodic_inspection_service as svc
from app.services.periodic_inspection_sync import ACCOUNT, SERVER_URL, SITES, stringify, sync_site
from app.services.ragic_adapter import RagicAdapter
from app.services.ragic_verify_utils import build_verify_count_response, build_verify_diff_response

Site = Literal["mall", "full"]

VIEW_PERMISSION = {
    "mall": "mall_periodic_inspection_view",
    "full": "mall_full_building_periodic_inspection_view",
}


def require_site_view(site: Site, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    perms = get_user_permissions(user.id, db)
    if "*" not in perms and VIEW_PERMISSION[site] not in perms:
        raise HTTPException(status_code=403, detail=f"權限不足（需要 {VIEW_PERMISSION[site]}）")


router = APIRouter(dependencies=[Depends(require_site_view)])

MonthQuery = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM，不填為當月")


def _month(month: Optional[str]) -> str:
    return (month or twnow().strftime("%Y-%m")).replace("-", "/")


def _get_item(db: Session, site: str, ragic_id: str) -> PeriodicInspItem:
    item = db.get(PeriodicInspItem, ragic_id)
    if item is None or item.site != site:
        raise HTTPException(status_code=404, detail=f"找不到項目：{ragic_id}")
    return item


@router.get("/{site}/dashboard", summary="週期巡檢 Dashboard（依當月應檢項目統計）")
def get_dashboard(site: Site, month: Optional[str] = MonthQuery, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = _month(month)
    items = svc.load_items(db, site, m)
    worklogs = svc.load_worklogs(db, [i.ragic_id for i in items])
    groups = svc.groups_of(db, site)
    by_group: dict[str, list[PeriodicInspItem]] = {g["key"]: [] for g in groups}
    for it in items:
        by_group[svc.group_key(it.floor, it.parent_item)].append(it)
    cards = []
    for g in groups:
        its = by_group[g["key"]]
        cards.append({
            **g, **svc.calc_kpi(its),
            "frequencies": list(dict.fromkeys(i.frequency for i in its if i.frequency)),
            "latest_date": max((svc.normalize_date(i.end_time) for i in its), default=""),
        })
    year, mon = map(int, m.split("/"))
    return {
        "site":      site,
        "month":     m.replace("/", "-"),
        "months":    [x.replace("/", "-") for x in svc.available_months(db, site)],
        "ragic_url": f"https://{SERVER_URL}/{ACCOUNT}/{SITES[site]['master_path']}",
        "kpi":       svc.calc_kpi(items),
        "groups":    cards,
        "calendar":  {"max_day": calendar.monthrange(year, mon)[1],
                      "rows": svc.calendar_rows(groups, items, worklogs, m)},
    }


@router.get("/{site}/items", summary="週期巡檢子項清單")
def list_items(site: Site, month: Optional[str] = MonthQuery, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    items = svc.load_items(db, site, _month(month))
    worklogs = svc.load_worklogs(db, [i.ragic_id for i in items])
    return [svc.item_out(i, worklogs[i.ragic_id]) for i in items]


@router.get("/{site}/items/{ragic_id}", summary="週期巡檢子項明細")
def get_item(site: Site, ragic_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    it = _get_item(db, site, ragic_id)
    logs = svc.load_worklogs(db, [it.ragic_id])[it.ragic_id]
    out = svc.item_out(it, logs)
    out["detail"] = {
        "樓層":           it.floor,
        "項目(主)":       it.parent_item,
        "項目(子)":       it.child_item,
        "頻率":           it.frequency,
        "執行月份":       it.exec_months_raw,
        "排程月份":       it.period_month,
        "排定日期":       it.scheduled_date,
        "結束日期":       it.schedule_end_date,
        "排定人員":       it.scheduler_name,
        "預估耗時":       f"{it.estimated_minutes} 分鐘" if it.estimated_minutes else "",
        "運轉狀況(結果)": it.result_raw,
        "度數":           it.temperature,
        "濕數":           it.humidity,
        "維修工時":       "" if it.work_hours is None else f"{it.work_hours:g}",
        "備註":           it.note,
    }
    out["worklogs"] = [{
        "ragic_id": w.ragic_id, "record_note": w.record_note, "start_time": w.start_time,
        "end_time": w.end_time, "staff_name": w.staff_name, "minutes": svc.worklog_minutes(w),
    } for w in logs]
    return out


@router.get("/{site}/items/{ragic_id}/db-images", summary="週期巡檢子項附圖（來自同步資料）")
def get_item_images(site: Site, ragic_id: str, db: Session = Depends(get_db)) -> list[dict[str, str]]:
    it = _get_item(db, site, ragic_id)
    return [img for w in svc.load_worklogs(db, [it.ragic_id])[it.ragic_id] for img in json.loads(w.images_json or "[]")]


@router.post("/{site}/sync", summary="從 Ragic 同步週期巡檢（背景執行）",
             dependencies=[Depends(require_roles("system_admin", "module_manager"))])
async def sync(site: Site, background_tasks: BackgroundTasks) -> dict[str, str]:
    background_tasks.add_task(sync_site, site)
    return {"status": "ok", "message": f"{SITES[site]['label']}同步已在背景啟動"}


# ── 與 Ragic 比對（排除排程範本，與同步規則一致）─────────────────────────────

async def _ragic_url_map(site: str) -> dict[str, str]:
    path = SITES[site]["item_path"]
    try:
        rows = await RagicAdapter(sheet_path=path, server_url=SERVER_URL, account=ACCOUNT).fetch_all()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ragic 連線失敗：{exc}")
    return {f"{site}_{i}": f"https://{SERVER_URL}/{ACCOUNT}/{path}/{i}"
            for i, r in rows.items() if "範本" not in stringify(r.get("編號"))}


@router.get("/{site}/verify-count", summary="與 Ragic 數量比對（管理員）",
            dependencies=[Depends(require_roles("system_admin"))])
async def verify_count(site: Site, db: Session = Depends(get_db)):
    ragic = await _ragic_url_map(site)
    rows = db.query(PeriodicInspItem.synced_at).filter(PeriodicInspItem.site == site).all()
    last = max((r[0] for r in rows if r[0]), default=None)
    return build_verify_count_response(SITES[site]["label"], len(rows), len(ragic), last)


@router.get("/{site}/verify-diff", summary="與 Ragic 明細差集比對（管理員）",
            dependencies=[Depends(require_roles("system_admin"))])
async def verify_diff(site: Site, db: Session = Depends(get_db)):
    ragic = await _ragic_url_map(site)
    ids = {r[0] for r in db.query(PeriodicInspItem.ragic_id).filter(PeriodicInspItem.site == site)}
    return build_verify_diff_response(ragic, ids)
