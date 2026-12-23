"""
集團決策 Dashboard（exec-work-dashboard）—「排班執行表」TAB 的 API（2026-12-22 新增，Samuel 裁示）

★ 共用聲明：與戰情 KPI（routers/war_room.py）使用同一份服務 services/war_room_work_table.py
  與同一份 5 分鐘快取（get_work_table_cached）。行為相同；兩邊改一處即同步。
  唯一差別是權限：本路由沿用集團決策 Dashboard 的 exec_work_dashboard_view，
  不做戰情 KPI 的 WAR_ROOM_ALLOWED_EMAILS 白名單。

  GET /api/v1/exec-work-dashboard/work-table?month=&refresh=
  GET /api/v1/exec-work-dashboard/work-table/cell?source=&date=&ids=
  GET /api/v1/exec-work-dashboard/work-table/export?month=
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.time import twnow
from app.dependencies import get_current_user, is_system_admin, require_permission
from app.models.user import User
from app.routers.war_room import _parse_date, _wo_month   # 與戰情 KPI 同一套月份／日期解析
from app.services.tab_config import TabConfigBody, load_tab_config, save_tab_config

# 沿用集團決策 Dashboard 的頁面權限（與 routers/work_journal_path.py 的 PERM 相同）
PERM = "exec_work_dashboard_view"

router = APIRouter(dependencies=[Depends(get_current_user)])

# ── 頁簽設定（2026-12-22）：與戰情 KPI 同一套共用服務（services/tab_config.py），以模組 key 區分 ──
EXEC_TAB_CONFIG_KEY = "exec_work_dashboard.tab_config"
EXEC_TAB_KEYS = ("overview", "journal", "staff-path", "work-table", "methodology")
EXEC_TAB_DEFAULT_HIDDEN: tuple[str, ...] = ()
# 功能開關（預設關閉）：month_amount＝工務卡片的「當月金額」區塊（2026-12-23，Samuel）
EXEC_OPTION_KEYS = ("month_amount",)


@router.get("/tab-config", summary="集團決策 Dashboard — 頁簽名稱／顯示／順序設定",
            dependencies=[Depends(require_permission(PERM))])
def get_exec_tab_config(db: Session = Depends(get_db)):
    return load_tab_config(db, EXEC_TAB_CONFIG_KEY, EXEC_TAB_KEYS, EXEC_TAB_DEFAULT_HIDDEN, EXEC_OPTION_KEYS)


@router.put("/tab-config", summary="集團決策 Dashboard — 儲存頁簽設定（僅系統管理員）",
            dependencies=[Depends(require_permission(PERM)), Depends(is_system_admin)])
def put_exec_tab_config(
    body: TabConfigBody,
    user: User = Depends(require_permission(PERM)),
    db: Session = Depends(get_db),
):
    who = getattr(user, "email", "") or "user"
    return save_tab_config(db, EXEC_TAB_CONFIG_KEY, body, EXEC_TAB_KEYS, who, EXEC_OPTION_KEYS)


@router.get("/work-table", summary="集團決策 Dashboard — 排班執行表（班表＋子項×日，一個月）",
            dependencies=[Depends(require_permission(PERM))])
def get_work_table(
    month: Optional[str] = Query(None, description="YYYY-MM，預設本月"),
    refresh: bool = Query(False, description="true＝不用快取、重新計算"),
    db: Session = Depends(get_db),
):
    from app.services.war_room_work_table import get_work_table_cached
    y, m = _wo_month(month)
    return get_work_table_cached(db, y, m, twnow().date(), twnow().strftime("%Y-%m-%d %H:%M"), refresh)


@router.get("/work-table/cell", summary="集團決策 Dashboard — 排班執行表：日期格明細（供 Drawer）",
            dependencies=[Depends(require_permission(PERM))])
def get_work_table_cell(
    source: str = Query(..., description="工作日誌來源 key"),
    date: str = Query(..., description="YYYY-MM-DD"),
    ids: str = Query(..., description="Ragic 記錄 ID，逗號分隔"),
    db: Session = Depends(get_db),
):
    from app.services.war_room_work_table import CELL_SOURCES, cell_journal_rows
    if source not in CELL_SOURCES:
        raise HTTPException(status_code=422, detail="source 不支援")
    return {"rows": cell_journal_rows(db, source, _parse_date(date), [i.strip() for i in ids.split(",")][:50])}


@router.get("/work-table/export", summary="集團決策 Dashboard — 排班執行表匯出 Excel",
            dependencies=[Depends(require_permission(PERM))])
def export_work_table(
    month: Optional[str] = Query(None, description="YYYY-MM，預設本月"),
    venue: str = Query("全部", description="場域篩選：全部／飯店／商場（商場含全棟）"),
    groups: str = Query("", description="模組 group key，逗號分隔；空＝全部"),
    q: str = Query("", description="關鍵字（人員姓名或項目文字）"),
    db: Session = Depends(get_db),
):
    from urllib.parse import quote
    from app.services.war_room_work_table import build_filtered_work_table_xlsx, get_work_table_cached
    y, m = _wo_month(month)
    data = get_work_table_cached(db, y, m, twnow().date(), twnow().strftime("%Y-%m-%d %H:%M"), False)
    content, fname = build_filtered_work_table_xlsx(data, venue, groups.split(","), q)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=work_table_{data['month']}.xlsx; filename*=UTF-8''{quote(fname)}"},
    )
