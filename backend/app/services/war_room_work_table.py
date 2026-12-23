"""
戰情 KPI —「排班執行表」TAB（2026-12-21 新增，Samuel 裁示）

中文名稱：排班執行表　英文名稱：Work Table（war-room / work-table）

★ 共用聲明（2026-12-22 Samuel 裁示）：本服務同時供「戰情 KPI」與「集團決策 Dashboard」使用，
  兩邊的排班執行表 TAB 必須同步。改這裡的計算、快取或 Excel，兩邊會同時生效，請一起測試。
  - 戰情 KPI：backend/app/routers/war_room.py  GET /war-room/work-table、/work-table/cell、/work-table/export
  - 集團決策 Dashboard：backend/app/routers/exec_work_table.py  GET /exec-work-dashboard/work-table、…/cell、…/export
  - 兩邊共用同一份 5 分鐘快取（get_work_table_cached）。
前端：frontend/src/pages/WarRoom/WorkTableTab.tsx（同一元件，由 apiBase 決定呼叫哪組 API；
      集團決策 Dashboard 的 ExecWorkDashboard/index.tsx 以 apiBase="exec-work-dashboard" 引用）
對應 Excel：Samuel 提供的「商場工作.xlsx」（A 場域、B 模組、C/D 項目(母)/母項、E/F 項目(子)/子項、
           G 班表人員、H 起為當月 1 日～月底）

版面（一個月）：
  上半部＝班表：人員×日。人員取飯店班表（schedule）＋商場班表（mall_schedule），
         同名者合併成一列、飯／商並存；另列出「有執行紀錄但不在班表」的人員。
  下半部＝子項×日：每格顯示「排：排定人員／執：執行人員」，狀態分 已完成／未完成／逾期。

子項定義（Samuel 2026-12-21 同意的建議）：
  - 三個週期保養（飯店／商場／全棟）：保養日誌的每一個子項目（項目(母)＋項次）
  - IHG 客房保養：房號（母項＝樓層）
  - 每日巡檢／整棟巡檢：巡檢表（樓層）
  - 現場報修、上級交辦、緊急事件：每一張案件

排定人員（主管排班人員）：
  - 週期保養：Ragic periodic-maintenance/36（飯店）／35（商場）／33（全棟）主管排定 Sheet 的「排定人員」，
    Portal 已同步在 pm_plan_item.scheduler_name（不重抓 Ragic）。
    對應方式：保養日誌編號＋項目(母)＋排定日期 → 找不到時用執行端子項的 scheduler_name
    → 再找不到用同一母項的排定人員。
  - 上級交辦／緊急事件：other_tasks.supervisor（交辦主管）
  - 其餘（報修、IHG、每日巡檢、整棟巡檢）沒有排定欄位 → 留空，只顯示執行人員（Samuel 裁示）

執行人員與日期歸戶：與工作日誌同一套（routers/work_journal.py 的 _fetch_*），
  週期保養直接查保養日誌子項（排定日期當天），才能把沒有執行人員、沒有排定日期的子項也列出來。

狀態：
  done    已完成（週期保養 is_completed、報修／交辦 完成狀況＝已完成、商場／飯店巡檢有登錄即算完成；
          整棟巡檢：子項已填寫即完成，場次內所有子項都已填寫才算場次完成）
  abnormal 異常（只有整棟巡檢子項：結果為「異常」）
  overdue 逾期（只有週期保養：排定日期早於今天且未完成）
  open    未完成（整棟巡檢子項：未填寫或待處理）
"""
from __future__ import annotations

import calendar
import io
import re
import time
from collections import defaultdict
from datetime import date as _date
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from app.core.excel_utils import xlsx_safe
from app.models.hotel_daily_inspection import HotelDIBatch, HotelDIItem
from app.models.mall_facility_inspection import MallFIBatch, MallFIItem
from app.models.b1b4_inspection import B1B4InspectionBatch, B1B4InspectionItem
from app.models.b1f_inspection import B1FInspectionBatch, B1FInspectionItem
from app.models.b2f_inspection import B2FInspectionBatch, B2FInspectionItem
from app.models.b4f_inspection import B4FInspectionBatch, B4FInspectionItem
from app.models.rf_inspection import RFInspectionBatch, RFInspectionItem
from app.models.full_building_maintenance import FullBldgPMBatch, FullBldgPMItem, FullBldgPMItemWorklog
from app.models.mall_periodic_maintenance import MallPeriodicMaintenanceBatch, MallPeriodicMaintenanceItem, MallPMItemWorklog
from app.models.mall_schedule import (
    MallSchedule, MallScheduleDetail, MallShiftType, VENUE_FLAG as MALL_FLAG,
)
from app.models.periodic_maintenance import PeriodicMaintenanceBatch, PeriodicMaintenanceItem, PeriodicMaintenanceItemWorklog
from app.models.pm_plan import PmPlanItem
from app.models.schedule import Schedule, ScheduleDetail, ShiftType, VENUE_FLAG as HOTEL_FLAG
from app.routers import work_journal as wj
from app.services.hotel_daily_inspection_sheet import item_status as hotel_item_status
from app.services.hotel_daily_inspection_sources import TAB_LABELS as HDI_TAB_LABELS, TABS as HDI_TABS
from app.services.inspection_field_rules import is_equipment_field
from app.services.mall_daily_inspection_sheet import item_status as mall_item_status

# ── 共用快取（戰情 KPI 與集團決策 Dashboard 共用同一份）──────────────────────────
WT_CACHE_TTL = 300   # 秒；整月逐日掃描較慢，5 分鐘內重複開啟直接用快取（「重新整理」帶 refresh=True）
_wt_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def get_work_table_cached(db: Session, y: int, m: int, today: _date, now_str: str,
                          refresh: bool = False) -> dict[str, Any]:
    """整月排班執行表（含快取）。now_str＝資料時間字串（由呼叫端以台北時間組）。"""
    key = f"{y:04d}-{m:02d}:{today.isoformat()}"
    now_ts = time.monotonic()
    hit = _wt_cache.get(key)
    if hit and not refresh and now_ts - hit[0] < WT_CACHE_TTL:
        return hit[1]
    payload = compute_work_table(db, y, m, today)
    payload["generated_at"] = now_str
    _wt_cache[key] = (now_ts, payload)
    return payload

WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]
UNASSIGNED = "未指定"

# 模組分組（順序＝畫面與 Excel 的列順序；商場在前，與 Samuel 的 Excel 一致）
GROUPS: list[dict[str, str]] = [
    {"key": "mall_pm",      "venue": "商場", "label": "商場週期保養"},
    {"key": "full_bldg_pm", "venue": "全棟", "label": "全棟例行維護"},   # 場域硬性規定：全棟（2026-12-22）
    {"key": "mall_fi",      "venue": "商場", "label": "每日巡檢"},
    {"key": "full_bi",      "venue": "全棟", "label": "整棟巡檢"},   # 場域：全棟（同全棟例行維護，2026-12-22）
    {"key": "luqun",        "venue": "商場", "label": "現場報修"},
    {"key": "mall_assign",  "venue": "商場", "label": "上級交辦"},
    {"key": "mall_urgent",  "venue": "商場", "label": "緊急事件"},
    {"key": "hotel_pm",     "venue": "飯店", "label": "飯店週期保養"},
    {"key": "ihg",          "venue": "飯店", "label": "IHG客房保養"},
    {"key": "hotel_di",     "venue": "飯店", "label": "每日巡檢"},
    {"key": "dazhi",        "venue": "飯店", "label": "現場報修（飯店工務部）"},
    {"key": "hotel_assign", "venue": "飯店", "label": "上級交辦"},
    {"key": "hotel_urgent", "venue": "飯店", "label": "緊急事件"},
]
_GROUP_BY_KEY = {g["key"]: g for g in GROUPS}

# 分組 → 工作日誌五大類（前端「模組」欄前的圖示）
GROUP_CATEGORY = {
    "mall_pm": "例行維護", "full_bldg_pm": "例行維護", "hotel_pm": "例行維護", "ihg": "例行維護",
    "mall_fi": "每日巡檢", "full_bi": "每日巡檢", "hotel_di": "每日巡檢",
    "luqun": "現場報修", "dazhi": "現場報修",
    "mall_assign": "上級交辦", "hotel_assign": "上級交辦",
    "mall_urgent": "緊急事件", "hotel_urgent": "緊急事件",
}
_GROUP_ORDER = {g["key"]: i for i, g in enumerate(GROUPS)}

# 小計口徑：巡檢以「次」計（每天每張巡檢表＝一次），其餘以列（子項／案件）計
_COUNT_BY_CELL: set[str] = set()   # 巡檢模組（整棟、商場每日、飯店每日）改以「場次」計，見 _tab_summary
# 有「排定人員」可比對的模組（週期保養＝Ragic 排定人員、交辦／緊急＝交辦主管）；其餘預排數顯示「—」
# 完成率公式說明（Excel 模組小計最下方、前端卡片「?」共用文字）
RATE_FORMULA_NOTES = [
    "完成率＝已完成件數 ÷ 預排數（整月，以最新狀態為準）。IHG 無排定人員，不計入。（例行維護卡）",
    "完成率＝實際巡檢項目 ÷（項目數量 × 天數）。項目數量＝頁籤數（1F ~ 4F配電室算 1 個）；天數＝本月 1 日至今天（過去月份整月），每天都算。（每日巡檢卡）",
    "完成率＝已完成件數 ÷ 案件數（整月，以最新狀態為準）。（現場報修、上級交辦／緊急卡）",
]
# 完成率基準：planned＝已完成件數÷預排數；days＝已完成天數÷期間日期（巡檢）；items＝已完成÷工項
_PLAN_RATE_KEYS = {"mall_pm", "full_bldg_pm", "hotel_pm"}
_HAS_PLAN = {"mall_pm", "full_bldg_pm", "hotel_pm", "mall_assign", "mall_urgent", "hotel_assign", "hotel_urgent"}
_UNIT = {"mall_fi": "次", "full_bi": "次", "hotel_di": "次",
         "mall_pm": "項", "full_bldg_pm": "項", "hotel_pm": "項", "ihg": "間"}

STATUS_LABEL = {"done": "已完成", "open": "未完成", "overdue": "逾期"}

# 週期保養：(批次 model, 子項 model, 主管排定 Sheet 編號)
_PM_SOURCES: dict[str, tuple[Any, Any, int]] = {
    "mall_pm":      (MallPeriodicMaintenanceBatch, MallPeriodicMaintenanceItem, 35),
    "full_bldg_pm": (FullBldgPMBatch, FullBldgPMItem, 33),
    "hotel_pm":     (PeriodicMaintenanceBatch, PeriodicMaintenanceItem, 36),
}

# 週期保養的維修記錄子表（執行人員為空時改由子表維修人員決定，與工作日誌一致）
_PM_WORKLOG: dict[str, Any] = {
    "mall_pm": MallPMItemWorklog, "full_bldg_pm": FullBldgPMItemWorklog, "hotel_pm": PeriodicMaintenanceItemWorklog,
}

# 沿用工作日誌的單日 fetcher（日期歸戶、人員拆分、完成狀況與工作日誌一致）
_JOURNAL_FETCHERS: list[Callable[[Session, int, int, int], list[dict]]] = [
    wj._fetch_luqun,
    wj._fetch_dazhi, wj._fetch_ihg, wj._fetch_other_tasks,
]

# ── 巡檢模組共用：TAB → 項目（母）、設備巡檢明細 → 子項、場次計數（2026-12-22）────────────
# 整棟巡檢（full_bi）與商場每日巡檢（mall_fi）共用 _tab_item_rows；兩者只差資料來源與狀態判定。
# TAB 順序與各模組 TAB 一致；彙總 TAB 只產生畫面列，不計入場次小計（避免與子 TAB 重複計算）。
_FULL_BI_TABS: list[tuple[str, tuple[str, ...], bool]] = [
    ("RF冷卻水塔、上水塔",                  ("rf_5",),                                False),
    ("B4F 整棟彙總",                        ("b4f_9", "b4f_10", "b4f_11", "b4f_12"),  True),
    ("B4F 冰水主機、冰水泵、冷卻水泵",       ("b4f_9",),                               False),
    ("B4F 連續壁",                          ("b4f_10",),                              False),
    ("B4F 汙廢水",                          ("b4f_11",),                              False),
    ("B4F 下水塔",                          ("b4f_12",),                              False),
    ("B2F油脂截流槽",                       ("b2f_7",),                               False),
    ("B1F發電機、高壓機房、電信、瓦斯設備",   ("b1f_6",),                               False),
    ("B1-B4F抽排風設備",                    ("b1b4_8",),                              False),
]
_FULL_BI_MODELS: dict[str, tuple[Any, Any]] = {
    "rf_5": (RFInspectionBatch, RFInspectionItem),
    "b4f_9": (B4FInspectionBatch, B4FInspectionItem),
    "b4f_10": (B4FInspectionBatch, B4FInspectionItem),
    "b4f_11": (B4FInspectionBatch, B4FInspectionItem),
    "b4f_12": (B4FInspectionBatch, B4FInspectionItem),
    "b2f_7": (B2FInspectionBatch, B2FInspectionItem),
    "b1f_6": (B1FInspectionBatch, B1FInspectionItem),
    "b1b4_8": (B1B4InspectionBatch, B1B4InspectionItem),
}
# 商場每日巡檢：TAB 順序與 /mall-facility-inspection 模組一致（sheet_key＝MallFIBatch.sheet_key）
_MALL_FI_TABS: list[tuple[str, tuple[str, ...], bool]] = [
    ("1F ~ 4F配電室",   ("1-4f",),  False),
    ("4F空調箱",        ("4f",),    False),
    ("3F靜電機",        ("3f",),    False),
    ("1F-3F空調箱",     ("1f-3f",), False),
    ("1F水洗機",        ("1f",),    False),
    ("B1F~B4F 巡檢",    ("b1f-b4f",), False),
]


def _bi_state(result_status: Optional[str]) -> str:
    """巡檢子項結果 → 格子狀態：異常＝abnormal；未填／待處理＝open；正常、量測值＝done。"""
    if result_status == "abnormal":
        return "abnormal"
    if result_status in (None, "", "unchecked", "pending"):
        return "open"
    return "done"


# ── 整棟巡檢的資料來源 ──
def _fb_batches(db: Session, sk: str, ym: str) -> dict[str, Any]:
    BatchM, _ = _FULL_BI_MODELS[sk]
    return {b.ragic_id: b for b in db.query(BatchM).filter(BatchM.inspection_date.like(f"{ym}%")).all()
            if b.inspection_date and b.ragic_id.startswith(f"{sk}_")}   # 場次歸屬沿用 dashboard（ID 前綴）


def _fb_items(db: Session, sk: str, batch_ids: list[str]) -> list[Any]:
    _, ItemM = _FULL_BI_MODELS[sk]
    return db.query(ItemM).filter(ItemM.batch_ragic_id.in_(batch_ids)).all()


def _fb_classify(sk: str, it: Any) -> Optional[tuple[str, str]]:
    if not is_equipment_field(it.item_name, it.result_raw):
        return None
    text = (it.result_raw or "").strip() if it.result_status == "measure" else ""
    return _bi_state(it.result_status), text


# ── 商場每日巡檢的資料來源（與 /mall-facility-inspection dashboard 同口徑）──
def _mf_batches(db: Session, sk: str, ym: str) -> dict[str, Any]:
    return {b.ragic_id: b for b in db.query(MallFIBatch).filter(
        MallFIBatch.sheet_key == sk, MallFIBatch.inspection_date.like(f"{ym}%")).all() if b.inspection_date}


def _mf_items(db: Session, sk: str, batch_ids: list[str]) -> list[Any]:
    return db.query(MallFIItem).filter(MallFIItem.batch_ragic_id.in_(batch_ids)).all()


def _note_classifier(status_fn: Callable[..., str]) -> Callable[[str, Any], Optional[tuple[str, str]]]:
    """附註／文字欄不算設備項目（與 dashboard KPI 一致）；量測值視為已填並顯示數值。"""
    def classify(sk: str, it: Any) -> Optional[tuple[str, str]]:
        st = status_fn(sk, it.item_name, it.result_raw, bool(it.is_note))
        if st == "note":
            return None
        text = (it.result_raw or "").strip() if st == "measure" else ""
        return _bi_state(st), text
    return classify


_mf_classify = _note_classifier(mall_item_status)


# ── 飯店每日巡檢的資料來源（與 /hotel-daily-inspection dashboard 同口徑）──
_HOTEL_DI_TABS: list[tuple[str, tuple[str, ...], bool]] = [(HDI_TAB_LABELS[t], (t,), False) for t in HDI_TABS]


def _hd_batches(db: Session, sk: str, ym: str) -> dict[str, Any]:
    return {b.ragic_id: b for b in db.query(HotelDIBatch).filter(
        HotelDIBatch.sheet_key == sk, HotelDIBatch.inspection_date.like(f"{ym}%")).all() if b.inspection_date}


def _hd_items(db: Session, sk: str, batch_ids: list[str]) -> list[Any]:
    return db.query(HotelDIItem).filter(HotelDIItem.batch_ragic_id.in_(batch_ids)).all()


_hd_classify = _note_classifier(hotel_item_status)


def _tab_item_rows(db: Session, y: int, m: int, group: str, tabs: list[tuple[str, tuple[str, ...], bool]],
                   fetch_batches: Callable[..., dict[str, Any]], fetch_items: Callable[..., list[Any]],
                   classify: Callable[[str, Any], Optional[tuple[str, str]]], interval: int,
                   ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[int, dict[str, Any]]]:
    """巡檢模組整月共用：回傳 (子項列, 場次列)。

    場次＝一筆 batch（同日多場分開計，與 dashboard month_count 同口徑）；場次列供小計計數。
    子項＝設備巡檢明細；格子＝當日場次的該項結果（正常／量測＝綠、異常＝紅、未填＝黃）。
    """
    ym = f"{y:04d}/{m:02d}"
    rows: dict[str, dict[str, Any]] = {}
    seq_min: dict[str, int] = {}
    tab_of: dict[str, int] = {}
    sessions: list[dict[str, Any]] = []
    tab_days: dict[int, set[int]] = {}   # TAB 序號 → 有場次的日期（同日多場只算 1 天）
    for ti, (label, sheet_keys, is_summary) in enumerate(tabs, 1):
        for sk in sheet_keys:
            batches = fetch_batches(db, sk, ym)
            if not batches:
                continue
            sess = {bid: {"summary": is_summary, "done": True, "abnormal": False,
                          "day": int(b.inspection_date.split("/")[-1])} for bid, b in batches.items()}
            tab_days.setdefault(ti, set()).update(s["day"] for s in sess.values())
            for it in fetch_items(db, sk, list(batches)):
                b = batches.get(it.batch_ragic_id)
                if b is None:
                    continue
                cls = classify(sk, it)
                if cls is None:
                    continue
                st, text = cls
                s = sess[b.ragic_id]
                if st == "open":
                    s["done"] = False
                elif st == "abnormal":
                    s["abnormal"] = True
                key = f"{group}:{ti}:{it.item_name}"
                row = rows.get(key)
                if row is None:
                    row = rows[key] = _new_row(group, f"{ti}:{it.item_name}",
                                               parent_no=str(ti), parent_name=label, child_name=it.item_name)
                    seq_min[key] = it.seq_no or 0
                    tab_of[key] = ti
                else:
                    seq_min[key] = min(seq_min[key], it.seq_no or 0)
                _add_cell(row, s["day"], [], _names(b.inspector_name), st, b.ragic_id, text)
            sessions.extend(sess.values())
    # 子項編號：母號＝TAB 序號，子號依設備明細順序（seq_no）
    k_in_tab: dict[int, int] = defaultdict(int)
    for key in sorted(rows, key=lambda k: (tab_of[k], seq_min[k], k)):
        row = rows[key]
        k_in_tab[tab_of[key]] += 1
        row["child_no"] = f"{tab_of[key]}.{k_in_tab[tab_of[key]]}"
        days_ = tab_days.get(tab_of[key], set())
        row["tab_interval"] = interval                                         # 區間天數（應巡）
        row["tab_exec_days"] = len(days_)                                      # 實際執行天數
        row["tab_missing_days"] = [d for d in range(1, interval + 1) if d not in days_]   # 區間內無場次的日期
        row["_sort"] = (_GROUP_ORDER[group], tab_of[key], k_in_tab[tab_of[key]])
    tab_stats = {ti: {"days": tab_days.get(ti, set()), "summary": sm} for ti, (_, _, sm) in enumerate(tabs, 1)}
    return list(rows.values()), sessions, tab_stats


def _full_bi_rows(db: Session, y: int, m: int, interval: int):
    return _tab_item_rows(db, y, m, "full_bi", _FULL_BI_TABS, _fb_batches, _fb_items, _fb_classify, interval)


def _mall_fi_rows(db: Session, y: int, m: int, interval: int):
    return _tab_item_rows(db, y, m, "mall_fi", _MALL_FI_TABS, _mf_batches, _mf_items, _mf_classify, interval)


def _hotel_di_rows(db: Session, y: int, m: int, interval: int):
    return _tab_item_rows(db, y, m, "hotel_di", _HOTEL_DI_TABS, _hd_batches, _hd_items, _hd_classify, interval)


def _interval_days(y: int, m: int, today: _date) -> int:
    """區間天數（應巡）：當月＝1 日到今天（含今天）；過去月份＝整月；未來月份＝0。每天都算應巡，不排除週末假日。"""
    if (y, m) == (today.year, today.month):
        return today.day
    if (y, m) < (today.year, today.month):
        return calendar.monthrange(y, m)[1]
    return 0


def members_idx(tabs: list[tuple[str, tuple[str, ...], bool]]) -> list[int]:
    """非彙總頁籤的序號（1 起算，與 tab_stats 的鍵相同）。"""
    return [ti for ti, (_, _, sm) in enumerate(tabs, 1) if not sm]


def _tab_summary(tabs: list[tuple[str, tuple[str, ...], bool]], sessions: list[dict[str, Any]],
                 tab_stats: dict[int, dict[str, Any]], interval: int, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """巡檢模組小計（口徑：實際巡檢項目 ÷（項目數量 × 天數））。

    項目數量＝本月有巡檢場次的頁籤（TAB）數（1F ~ 4F配電室算 1 個；含整棟彙總）；天數＝區間天數（每天都算）；
    應巡＝項目數量 × 天數；實際巡檢項目＝區間內各 TAB 有巡檢場次的「TAB×日」數（同一 TAB 同一天多場次算 1）；
    場次＝實際場次數；異常＝場次內有異常子項的場次數。彙總 TAB 不計。
    """
    # 項目數量＝有巡檢場次的頁籤數（含「B4F 整棟彙總」；本月沒有場次的頁籤不計入分母）
    active = [ti for ti in tab_stats if tab_stats[ti]["days"]]
    active_nos = {str(ti) for ti in active}
    mem_rows = [r for r in rows if str(r.get("parent_no", "")) in active_nos]
    sub_items = len(mem_rows)
    tab_count = len(active)
    expected = tab_count * interval
    checked = sum(len({d for d in tab_stats[ti]["days"] if d <= interval}) for ti in active)
    cnt = [s for s in sessions if not s["summary"]]
    abnormal = sum(1 for s in cnt if s["abnormal"])
    return {
        "items": expected, "done": checked, "open": expected - checked, "overdue": 0, "abnormal": abnormal,
        "sessions": len(cnt), "sub_items": sub_items, "tab_count": tab_count, "days": interval, "checked": checked,
        "tab_days": [{"name": tabs[ti - 1][0], "days": sorted(d for d in tab_stats[ti]["days"] if d <= interval)}
                     for ti in range(1, len(tabs) + 1)],
        "rate": round(checked / expected * 100, 1) if expected else 0.0,
        "rate_basis": "days",
    }



_MMDD_RE = re.compile(r"(?:(\d{4})[/-])?(\d{1,2})[/-](\d{1,2})$")


# ── 小工具 ───────────────────────────────────────────────────────────────────
def _names(raw: Optional[str]) -> list[str]:
    """人員欄位拆多人（空白、、 , ; / ／），去掉空值與「未指定」。"""
    s = re.sub(r"[、,;/／]+", " ", (raw or "").strip())
    return [p for p in (x.strip() for x in s.split()) if p and p != UNASSIGNED]


def _natural_key(s: Optional[str]) -> tuple:
    parts = re.split(r"(\d+)", s or "")
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts if p != "")


def _sched_day(raw: Optional[str], y: int, m: int) -> Optional[int]:
    """排定日期（'MM/DD' 或 'YYYY/MM/DD'）→ 本月第幾天；不在本月回 None。"""
    mt = _MMDD_RE.search((raw or "").strip())
    if not mt:
        return None
    yy, mm, dd = mt.group(1), int(mt.group(2)), int(mt.group(3))
    if (yy and int(yy) != y) or mm != m:
        return None
    if not 1 <= dd <= calendar.monthrange(y, m)[1]:
        return None
    return dd


def _new_row(group: str, key: str, **kw: Any) -> dict[str, Any]:
    g = _GROUP_BY_KEY[group]
    row = {
        "key": f"{group}:{key}",
        "group": group,
        "venue": g["venue"],
        "module": g["label"],
        "category": GROUP_CATEGORY.get(group, ""),
        "source": group,
        "parent_no": "",
        "parent_name": "",
        "child_no": "",
        "child_name": "",
        "ragic_url": "",
        "unscheduled": False,
        "cells": {},
    }
    row.update(kw)
    return row


def _add_cell(row: dict[str, Any], day: int, planned: list[str], executors: list[str], status: str,
              ragic_id: str = "", text: str = "") -> None:
    cell = row["cells"].get(day)
    if cell is None:
        cell = row["cells"][day] = {"planned": [], "executors": [], "status": status, "ids": [], "text": []}
    if text and text not in cell["text"]:
        cell["text"].append(text)   # 量測／數值型結果（如室內溫度 21）顯示在格內
    if ragic_id and ragic_id not in cell["ids"]:
        cell["ids"].append(ragic_id)   # 點格子開 Drawer：用工作日誌當日資料找這幾筆
    for p in planned:
        if p not in cell["planned"]:
            cell["planned"].append(p)
    for p in executors:
        if p not in cell["executors"]:
            cell["executors"].append(p)
    # 同一格多筆：任一筆未完成就不算完成；逾期優先
    rank = {"abnormal": 3, "overdue": 2, "open": 1, "done": 0}
    if rank.get(status, 1) > rank.get(cell["status"], 1):
        cell["status"] = status


# ── 班表（飯店＋商場，同名合併）────────────────────────────────────────────────
def _roster(db: Session, y: int, m: int) -> dict[str, dict[str, Any]]:
    first = _date(y, m, 1)
    last = _date(y, m, calendar.monthrange(y, m)[1])
    people: dict[str, dict[str, Any]] = {}
    for sched_model, det_model, shift_model, flag in (
        (Schedule, ScheduleDetail, ShiftType, HOTEL_FLAG),
        (MallSchedule, MallScheduleDetail, MallShiftType, MALL_FLAG),
    ):
        shifts = {s.code: s for s in db.query(shift_model).filter(shift_model.is_deleted == False).all()}  # noqa: E712
        details = (
            db.query(det_model)
            .join(sched_model, det_model.schedule_id == sched_model.id)
            .filter(
                sched_model.is_deleted == False,  # noqa: E712
                det_model.is_deleted == False,    # noqa: E712
                det_model.work_date >= first,
                det_model.work_date <= last,
            )
            .all()
        )
        for d in details:
            name = (d.staff_name or "").strip()
            if not name:
                continue
            st = shifts.get(d.shift_code)
            working = (st.work_minutes > 0) if st is not None else (d.work_minutes or 0) > 0
            minutes = (d.work_minutes or (st.work_minutes if st is not None else 0)) if working else 0
            p = people.setdefault(name, {"name": name, "venues": [], "in_roster": True, "cells": {}})
            if flag not in p["venues"]:
                p["venues"].append(flag)
            day = d.work_date.day
            entries = p["cells"].setdefault(day, {"shifts": [], "exec": 0})["shifts"]
            same = next((e for e in entries if e["venue"] == flag), None)
            if same is not None:
                if same["working"]:
                    continue
                entries.remove(same)
            entries.append({
                "venue": flag,
                "code": d.shift_code or "",
                "name": (st.name if st is not None else "") or "",
                "color": (st.color if st is not None else "") or "#6b7280",
                "start": d.start_time or (st.start_time if st is not None else "") or "",
                "end": d.end_time or (st.end_time if st is not None else "") or "",
                "working": working,
                "minutes": minutes,
            })
    for p in people.values():
        for cell in p["cells"].values():
            cell["shifts"].sort(key=lambda e: 0 if e["venue"] == HOTEL_FLAG else 1)
    return people


# ── 週期保養（直接查保養日誌子項）─────────────────────────────────────────────
def _pm_rows(db: Session, group: str, y: int, m: int, today: _date,
             skipped: Optional[dict[str, int]] = None) -> list[dict[str, Any]]:
    batch_model, item_model, sheet_no = _PM_SOURCES[group]
    batches = db.query(batch_model).filter(batch_model.period_month == f"{y}/{m:02d}").all()
    if not batches:
        return []
    bmap = {b.ragic_id: b for b in batches}
    items = db.query(item_model).filter(item_model.batch_ragic_id.in_(list(bmap.keys()))).all()
    wl_model = _PM_WORKLOG[group]
    wls_by_item: dict[str, list] = defaultdict(list)
    if items:
        for w in db.query(wl_model).filter(wl_model.item_ragic_id.in_([it.ragic_id for it in items])).all():
            wls_by_item[w.item_ragic_id].append(w)

    def batch_nos(b: Any) -> list[str]:
        out = []
        for v in (getattr(b, "journal_no", ""), getattr(b, "journal_no_raw", "")):
            v = (v or "").strip()
            if v and v not in out:
                out.append(v)
        return out

    all_nos = sorted({n for b in batches for n in batch_nos(b)})
    plans = (
        db.query(PmPlanItem)
        .filter(PmPlanItem.source_sheet == sheet_no, PmPlanItem.batch_no.in_(all_nos))
        .all()
        if all_nos else []
    )
    parent_names: dict[tuple[str, str], str] = {}
    by_date: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    by_parent: dict[tuple[str, str], list[str]] = defaultdict(list)
    for p in plans:
        bn = (p.batch_no or "").strip()
        pno = (p.parent_no or "").strip()
        if pno and (p.parent_name or "").strip():
            parent_names.setdefault((bn, pno), p.parent_name.strip())
        for n in _names(p.scheduler_name):
            if p.scheduled_date and n not in by_date[(bn, pno, p.scheduled_date)]:
                by_date[(bn, pno, p.scheduled_date)].append(n)
            if n not in by_parent[(bn, pno)]:
                by_parent[(bn, pno)].append(n)

    path = wj._SOURCE_PATH.get(group, "")
    rows = []
    for it in items:
        b = bmap.get(it.batch_ragic_id)
        nos = batch_nos(b) if b is not None else []
        pno = (it.parent_no or "").strip()
        day = _sched_day(it.scheduled_date, y, m)
        iso = _date(y, m, day).isoformat() if day else ""
        if day is None and (it.scheduled_date or "").strip():
            # 排定日期不在本月（如 01/01、02/01 的次期占位）＝本月不需執行，不列出、只計數
            if skipped is not None:
                skipped[group] = skipped.get(group, 0) + 1
            continue

        planned: list[str] = []
        for bn in nos:
            planned = by_date.get((bn, pno, iso), []) if iso else []
            if planned:
                break
        if not planned:
            planned = _names(getattr(it, "scheduler_name", ""))
        if not planned:
            for bn in nos:
                planned = by_parent.get((bn, pno), [])
                if planned:
                    break

        pname = (getattr(it, "parent_name", None) or "").strip()
        if not pname:
            pname = next((parent_names[(bn, pno)] for bn in nos if (bn, pno) in parent_names), "")
        child = " ".join(filter(None, [(it.task_name or "").strip(), (getattr(it, "location", "") or "").strip()]))

        row = _new_row(
            group, it.ragic_id,
            parent_no=pno,
            parent_name=pname,
            # 子項編號用各模組自己的「項目(子)」（如 5.1）；舊資料沒有才退回項次
            child_no=(getattr(it, "child_no", None) or "").strip() or (str(it.seq_no) if it.seq_no else ""),
            child_name=child or "(無說明)",
            ragic_url=wj._ragic_url(path, it.ragic_id) if path else "",
            journal_no=nos[0] if nos else "",
            unscheduled=day is None,
        )
        row["_sort"] = (nos[0] if nos else "", _natural_key(pno), _natural_key(row["child_no"]), it.seq_no or 0)
        if day:
            if it.is_completed:
                status = "done"
            elif _date(y, m, day) < today:
                status = "overdue"
            else:
                status = "open"
            _add_cell(row, day, planned,
                      wj._pm_exec_names(it.executor_name, wls_by_item.get(it.ragic_id, [])), status, it.ragic_id)
        else:
            row["planned_only"] = planned   # 沒有排定日期：排定人員只放在列上
        rows.append(row)
    rows.sort(key=lambda r: r["_sort"])
    return rows


# ── 工作日誌來源（報修、巡檢、IHG、交辦／緊急）─────────────────────────────────
def _journal_target(r: dict[str, Any]) -> Optional[tuple[str, str, dict[str, Any]]]:
    """單日工作日誌一行 → (分組 key, 列 key, 列欄位)。不收的來源回 None。"""
    src = r.get("source")
    det = r.get("detail") or {}
    rid = r.get("ragic_id") or r.get("task") or ""
    if src in ("dazhi", "luqun"):
        return src, rid, {
            "parent_no": "",
            "parent_name": det.get("報修類型", "") or "",
            "child_no": det.get("報修編號", "") or "",
            "child_name": " ".join(filter(None, [det.get("發生樓層", ""), det.get("標題", "")])) or r.get("task", ""),
            "ragic_url": r.get("ragic_url", ""),
        }
    if src == "hotel_di":
        name = det.get("巡檢表名稱") or r.get("task", "")
        return src, name, {"child_name": name}
    if src == "ihg":
        room = det.get("房號", "") or r.get("task", "")
        return "ihg", room, {
            "parent_no": det.get("樓層", "") or "",
            "parent_name": "",
            "child_no": room,
            "child_name": f"客房 {room}" + (f"（{det.get('保養類型')}）" if det.get("保養類型") else ""),
        }
    if src == "other_tasks":
        venue = "hotel" if (r.get("venue") or det.get("歸屬") or "") == "飯店" else "mall"
        kind = "urgent" if r.get("category") == "緊急事件" else "assign"
        return f"{venue}_{kind}", rid, {
            "parent_name": det.get("屬性", "") or "",
            "child_name": r.get("task", "") or "(無說明)",
            "ragic_url": r.get("ragic_url", ""),
        }
    return None


def _journal_status(r: dict[str, Any]) -> str:
    src = r.get("source")
    det = r.get("detail") or {}
    if src == "hotel_di":
        return "done"
    if src == "ihg":
        return "done" if (det.get("完成日期") or "完成" in (det.get("狀態") or "")) else "open"
    return "done" if det.get("完成狀況") == "已完成" else "open"


def _journal_rows(db: Session, y: int, m: int) -> list[dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    first_day: dict[str, int] = {}
    for day in range(1, calendar.monthrange(y, m)[1] + 1):
        for fetch in _JOURNAL_FETCHERS:
            for r in fetch(db, y, m, day):
                tgt = _journal_target(r)
                if tgt is None:
                    continue
                group, key, fields = tgt
                row_key = f"{group}:{key}"
                row = rows.get(row_key)
                if row is None:
                    row = rows[row_key] = _new_row(group, key, **fields)
                    row["source"] = r.get("source") or group
                    first_day[row_key] = day
                planned = _names((r.get("detail") or {}).get("交辦主管")) if group.endswith(("_assign", "_urgent")) else []
                person = r.get("person") or ""
                executors = [person] if person and person != UNASSIGNED else []
                _add_cell(row, day, planned, executors, _journal_status(r), r.get("ragic_id") or "")
    out = list(rows.values())
    for row in out:
        # 第一個元素一律是分組順序，不同分組的排序鍵型別才不會互相比較
        g = _GROUP_ORDER[row["group"]]
        if row["group"] == "ihg":
            row["_sort"] = (g, _natural_key(row["parent_no"]), _natural_key(row["child_no"]))
        elif row["group"] == "hotel_di":
            row["_sort"] = (g, _natural_key(row["child_name"]))
        else:
            row["_sort"] = (g, first_day[row["key"]], _natural_key(row["child_no"] or row["child_name"]))
    out.sort(key=lambda r: r["_sort"])
    return out


# ── 模組小計（整月）──────────────────────────────────────────────────────────
def _row_status(row: dict[str, Any]) -> str:
    """一列的整月狀態：取最後一天那格（案件以最新狀態為準；週期保養各格相同）。"""
    if not row["cells"]:
        return "open"
    return row["cells"][max(row["cells"])]["status"]


def _rate(key: str, done: int, items: int, planned: Optional[int]) -> tuple[float, str]:
    """完成率與基準：例行維護（PM 群組）＝已完成件數÷預排數（不截在 100%）；其餘＝已完成÷工項。巡檢模組由 _tab_summary 另行覆寫為 days。"""
    if key in _PLAN_RATE_KEYS:
        return (round(done / planned * 100, 1) if planned else 0.0), "planned"
    return (round(done / items * 100, 1) if items else 0.0), "items"


def _group_summary(g: dict[str, str], g_rows: list[dict[str, Any]], not_this_month: int,
                   work_min: int) -> dict[str, Any]:
    key = g["key"]
    if key in _COUNT_BY_CELL:
        statuses = [c["status"] for r in g_rows for c in r["cells"].values()]
    else:
        statuses = [_row_status(r) for r in g_rows]
    items = len(statuses)
    done = statuses.count("done")
    overdue = statuses.count("overdue")
    planned: Optional[int] = None
    mismatch: Optional[int] = None
    if key in _HAS_PLAN:
        planned = mismatch = 0
        for r in g_rows:
            plan = set(r.get("planned_only") or [])
            execs: set[str] = set()
            for c in r["cells"].values():
                plan.update(c["planned"])
                execs.update(c["executors"])
            if plan:
                planned += 1
                if execs and not (plan & execs):
                    mismatch += 1   # 排定的人一個都沒有實際執行
    return {
        **g,
        "category": GROUP_CATEGORY.get(key, ""),
        "unit": _UNIT.get(key, "件"),
        "rows": len(g_rows),
        "items": items,
        "done": done,
        "open": items - done - overdue,
        "overdue": overdue,
        "abnormal": 0,   # 只有巡檢模組（整棟、商場每日）有異常（見 _tab_summary）
        "planned": planned,
        "mismatch": mismatch,
        "unscheduled": sum(1 for r in g_rows if r.get("unscheduled")),
        "rate": _rate(key, done, items, planned)[0],
        "rate_basis": _rate(key, done, items, planned)[1],
        "work_min": work_min,
        "not_this_month": not_this_month,
    }


# ── 組合 ─────────────────────────────────────────────────────────────────────
def compute_work_table(db: Session, y: int, m: int, today: _date) -> dict[str, Any]:
    ndays = calendar.monthrange(y, m)[1]
    days = []
    for d in range(1, ndays + 1):
        wd = _date(y, m, d).weekday()
        days.append({"day": d, "weekday": WEEKDAYS[wd], "is_weekend": wd >= 5,
                     "is_today": _date(y, m, d) == today})

    rows: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}
    for g in ("mall_pm", "full_bldg_pm", "hotel_pm"):
        rows += _pm_rows(db, g, y, m, today, skipped)
    cdb = wj._QueryCacheSession(db)   # 整月逐日掃描共用：各表只查一次
    rows += _journal_rows(cdb, y, m)
    interval = _interval_days(y, m, today)
    fb_rows, fb_sessions, fb_stats = _full_bi_rows(cdb, y, m, interval)
    mf_rows, mf_sessions, mf_stats = _mall_fi_rows(cdb, y, m, interval)
    hd_rows, hd_sessions, hd_stats = _hotel_di_rows(cdb, y, m, interval)
    rows += fb_rows + mf_rows + hd_rows
    rows.sort(key=lambda r: (_GROUP_ORDER[r["group"]], r.pop("_sort", ())))

    # 每人每天的工時（分鐘）：取工作日誌（_build_daily）各列 work_min 加總，只計具名人員
    daily_min: dict[tuple[str, int], int] = defaultdict(int)
    group_min: dict[str, int] = defaultdict(int)   # 各模組整月工時（同一份工作日誌）
    for d in range(1, ndays + 1):
        for pdata in wj._build_daily(cdb, y, m, d, person_scope="named")["persons"]:
            for r in pdata["rows"]:
                mins = r.get("work_min") or 0
                daily_min[(pdata["person"], d)] += mins
                if r.get("source") in _PM_SOURCES:
                    group_min[r["source"]] += mins
                elif r.get("source") in ("full_bi", "mall_fi", "hotel_di"):
                    group_min[r["source"]] += mins
                else:
                    tgt = _journal_target(r)
                    if tgt is not None:
                        group_min[tgt[0]] += mins

    # 班表＋每人每天的執行件數；有執行紀錄但不在班表的人另列
    people = _roster(db, y, m)
    for row in rows:
        venue_flag = HOTEL_FLAG if row["venue"] == "飯店" else MALL_FLAG
        for day, cell in row["cells"].items():
            for name in cell["executors"]:
                p = people.get(name)
                if p is None:
                    p = people[name] = {"name": name, "venues": [], "in_roster": False, "cells": {}}
                if not p["in_roster"] and venue_flag not in p["venues"]:
                    p["venues"].append(venue_flag)
                p["cells"].setdefault(day, {"shifts": [], "exec": 0})["exec"] += 1
    for (name, day), mins in daily_min.items():
        p = people.get(name)
        if p is None:
            p = people[name] = {"name": name, "venues": [], "in_roster": False, "cells": {}}
        p["cells"].setdefault(day, {"shifts": [], "exec": 0})["work_min"] = mins

    roster = []
    for p in people.values():
        for c in p["cells"].values():
            c.setdefault("work_min", 0)
        work_days = sum(1 for c in p["cells"].values() if any(s["working"] for s in c["shifts"]))
        work_min = sum(s["minutes"] for c in p["cells"].values() for s in c["shifts"])
        exec_total = sum(c["exec"] for c in p["cells"].values())
        # 總工時＝工作日誌分鐘加總；平均＝總工時÷出勤天數，出勤 0 天（不在班表）改除以有工時的天數
        journal_min = sum(c.get("work_min", 0) for c in p["cells"].values())
        journal_days = sum(1 for c in p["cells"].values() if c.get("work_min", 0) > 0)
        avg_den = work_days or journal_days
        avg_min = round(journal_min / avg_den) if avg_den else 0
        venues = sorted(p["venues"], key=lambda v: 0 if v == HOTEL_FLAG else 1)
        roster.append({
            "name": p["name"],
            "venues": venues,
            "in_roster": p["in_roster"],
            "cells": {str(d): c for d, c in sorted(p["cells"].items())},
            "work_days": work_days,
            "work_minutes": work_min,
            "exec_total": exec_total,
            "journal_minutes": journal_min,
            "journal_days": journal_days,
            "avg_minutes": avg_min,
        })
    # 排序：在班表者在前；飯店→飯商→商場；再依姓名
    vorder = {(HOTEL_FLAG,): 0, (HOTEL_FLAG, MALL_FLAG): 1, (MALL_FLAG,): 2}
    roster.sort(key=lambda p: (not p["in_roster"], vorder.get(tuple(p["venues"]), 3), p["name"]))

    groups = [_group_summary(g, [r for r in rows if r["group"] == g["key"]],
                             skipped.get(g["key"], 0), group_min.get(g["key"], 0))
              for g in GROUPS]
    for gs in groups:
        if gs["key"] == "full_bi":
            gs.update(_tab_summary(_FULL_BI_TABS, fb_sessions, fb_stats, interval, [r for r in rows if r["group"] == "full_bi"]))   # 整棟巡檢：場次口徑
        elif gs["key"] == "mall_fi":
            gs.update(_tab_summary(_MALL_FI_TABS, mf_sessions, mf_stats, interval, [r for r in rows if r["group"] == "mall_fi"]))   # 商場每日巡檢：場次口徑
        elif gs["key"] == "hotel_di":
            gs.update(_tab_summary(_HOTEL_DI_TABS, hd_sessions, hd_stats, interval, [r for r in rows if r["group"] == "hotel_di"]))   # 飯店每日巡檢：場次口徑

    for r in rows:
        r["cells"] = {str(d): c for d, c in sorted(r["cells"].items())}
    return {
        "month": f"{y:04d}-{m:02d}",
        "today": today.isoformat(),
        "days": days,
        "roster": roster,
        "groups": groups,
        "rows": rows,
    }


# ── Excel 匯出（Samuel 的 Excel 版面）──────────────────────────────────────────
def _cell_text(cell: dict[str, Any]) -> str:
    lines = []
    if cell.get("planned"):
        lines.append("排：" + "、".join(cell["planned"]))
    lines.append("執：" + ("、".join(cell["executors"]) if cell.get("executors") else "－"))
    if cell.get("text"):
        lines.append("值：" + "、".join(cell["text"]))
    return "\n".join(lines)


def _summary_text(g: dict[str, Any]) -> str:
    unit = g.get("unit", "件")
    parts = [f"小計：工項 {g['items']:,} {unit}", f"已完成 {g['done']:,}",
             f"預排 {'—' if g.get('planned') is None else format(g['planned'], ',')}",
             f"完成率 {g['rate']:.0f}%"]
    if g.get("overdue"):
        parts.append(f"逾期 {g['overdue']:,}")
    if g.get("abnormal"):
        parts.append(f"異常 {g['abnormal']:,}")
    if g.get("work_min"):
        parts.append(f"工時 {g['work_min']:,} 分")
    return "｜".join(parts)


# ── 匯出篩選（與畫面篩選規則一致，共用於戰情 KPI 與集團決策 Dashboard 兩組匯出端點）──────
# 畫面規則（WorkTableTab.tsx）：場域 matchVenue（商場含全棟）；列＝場域＋模組＋關鍵字（人員姓名或項目文字）；
# 班表＝場域（有該場域班表的人）＋關鍵字（姓名命中才留；只命中項目文字則班表不篩人）。
_VENUE_FILTERS = ("全部", "飯店", "商場")


def _match_venue(v: str, venue: str) -> bool:
    if venue not in _VENUE_FILTERS or venue == "全部":
        return True
    if venue == "商場":
        return v in ("商場", "全棟")   # 商場篩選包含場域為全棟的列與卡片
    return v == venue


def _row_text_hit(r: dict[str, Any], kw: str) -> bool:
    names = [n for c in r["cells"].values() for n in c["planned"] + c["executors"]] + list(r.get("planned_only") or [])
    text = f"{r.get('parent_name', '')} {r.get('child_no', '')} {r.get('child_name', '')}"
    return any(kw in n for n in names) or kw in text


def filter_work_table(data: dict[str, Any], venue: str = "全部", groups: Optional[list[str]] = None,
                      q: str = "") -> dict[str, Any]:
    """依畫面篩選條件過濾整月資料，回傳新 dict（不改動原資料，快取安全）。"""
    groups = [g for g in (groups or []) if g]
    kw = (q or "").strip()
    rows = [r for r in data["rows"]
            if _match_venue(r["venue"], venue)
            and (not groups or r["group"] in groups)
            and (not kw or _row_text_hit(r, kw))]
    flag = {"飯店": "飯", "商場": "商"}.get(venue)
    roster = [p for p in data["roster"] if not flag or flag in p["venues"]]
    if kw:
        if any(kw in p["name"] for p in data["roster"]):          # 關鍵字命中姓名：只留姓名命中者
            roster = [p for p in roster if kw in p["name"]]
        elif any(_row_text_hit(r, kw) for r in data["rows"]):     # 只命中項目文字：班表不篩人
            pass
        else:
            roster = []
    group_list = [g for g in data["groups"]
                  if _match_venue(g["venue"], venue) and (not groups or g["key"] in groups)]
    return {**data, "rows": rows, "roster": roster, "groups": group_list}


def build_filtered_work_table_xlsx(data: dict[str, Any], venue: str = "全部", groups: Optional[list[str]] = None,
                                   q: str = "") -> tuple[bytes, str]:
    """依篩選條件產生 Excel，回傳 (檔案內容, 檔名)。檔名例：排班執行表_2026-12_商場_每日巡檢.xlsx"""
    groups = [g for g in (groups or []) if g]
    kw = (q or "").strip()
    venue = venue if venue in _VENUE_FILTERS else "全部"
    filtered = venue != "全部" or bool(groups) or bool(kw)
    sel = [g for g in data["groups"] if g["key"] in groups]
    mod_long = [f"{g['venue']}｜{g['label']}" for g in sel]       # Excel 篩選說明用
    mod_short = [g["label"] for g in sel]                          # 檔名用
    desc = "篩選條件：場域＝{}｜模組＝{}｜關鍵字＝{}".format(
        venue, "、".join(mod_long) or "全部", kw or "全部")
    parts = [p for p in ([venue] if venue != "全部" else []) + (["+".join(mod_short)] if mod_short else [])
             + ([f"關鍵字-{kw}"] if kw else []) if p]
    slug = re.sub(r'[\\/:*?"<>|\s]+', "", "_".join(parts))[:60]
    fname = f"排班執行表_{data['month']}" + (f"_{slug}" if slug else "") + ".xlsx"
    content = build_work_table_xlsx(filter_work_table(data, venue, groups, kw), desc, filtered=filtered)
    return content, fname


def build_work_table_xlsx(data: dict[str, Any], filter_desc: str = "", filtered: bool = False) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws_sum = wb.active
    ws_sum.title = "模組小計"
    ws_roster = wb.create_sheet("班表")
    ws_items = wb.create_sheet("排班執行表")
    ws = ws_roster
    days = data["days"]
    nd = len(days)
    first_day_col = 8                       # H
    tot_col = first_day_col + nd            # 出勤天數 / 已完成
    tot2_col = tot_col + 1                  # 工時 / 未完成＋逾期

    thin = Side(style="thin", color="D0D7E2")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor="1B3A5C")
    sec_fill = PatternFill("solid", fgColor="DCE6F2")
    wkend_fill = PatternFill("solid", fgColor="F3F4F6")
    status_fill = {
        "done": PatternFill("solid", fgColor="D1FAE5"),
        "open": PatternFill("solid", fgColor="FEF3C7"),
        "overdue": PatternFill("solid", fgColor="E8E8E8"),
        "abnormal": PatternFill("solid", fgColor="FECACA"),
    }
    wrap_c = Alignment(horizontal="center", vertical="center", wrap_text=True)
    wrap_l = Alignment(horizontal="left", vertical="center", wrap_text=True)
    white_b = Font(bold=True, color="FFFFFF")

    y, m = data["month"].split("-")

    def title(sh, text: str, note: str = "") -> None:
        sh.cell(row=1, column=1, value=f"{text}　{int(y)} 年 {int(m)} 月").font = Font(bold=True, size=14)
        if note:
            sh.cell(row=1, column=8, value=note).font = Font(color="6B7280")

    def fit(sh, totals: bool) -> None:
        widths = {1: 6, 2: 14, 3: 8, 4: 20, 5: 8, 6: 32, 7: 18}
        for col, w in widths.items():
            sh.column_dimensions[get_column_letter(col)].width = w
        for i in range(nd):
            sh.column_dimensions[get_column_letter(first_day_col + i)].width = 9
        if totals:
            for col in range(tot_col, tot_col + 4):
                sh.column_dimensions[get_column_letter(col)].width = 12
        sh.freeze_panes = sh.cell(row=5, column=first_day_col)

    title(ws_roster, "班表", f"資料時間：{data.get('generated_at', '')}")

    def header(r: int, *lasts: str) -> None:
        heads = ["場域", "模組", "項目(母)", "項目", "項目(子)", "子項", "班表人員"]
        for i, h in enumerate(heads, 1):
            c = ws.cell(row=r, column=i, value=h)
            c.fill, c.font, c.alignment, c.border = head_fill, white_b, wrap_c, border
        for i, d in enumerate(days):
            c = ws.cell(row=r, column=first_day_col + i, value=f"{d['day']}\n{d['weekday']}")
            c.fill, c.font, c.alignment, c.border = head_fill, white_b, wrap_c, border
        for col, txt in zip(range(tot_col, tot_col + len(lasts)), lasts):
            if txt is None:
                continue
            c = ws.cell(row=r, column=col, value=txt)
            c.fill, c.font, c.alignment, c.border = head_fill, white_b, wrap_c, border
        ws.row_dimensions[r].height = 30

    def section(r: int, title: str, end_col: int = 0) -> None:
        c = ws.cell(row=r, column=1, value=title)
        c.font = Font(bold=True, color="1B3A5C")
        for col in range(1, (end_col or tot2_col) + 1):
            ws.cell(row=r, column=col).fill = sec_fill

    # ── 上半部：班表 ──
    r = 3
    section(r, "一、班表（飯店班表＋商場班表，同一人合併）")
    r += 1
    header(r, "出勤天數", "班表工時(h)", "平均工時(分)", "總工時(分)")
    r += 1
    for p in data["roster"]:
        venue_txt = "".join(f"【{v}】" for v in p["venues"])
        vals = ["班表", "班表人員" if p["in_roster"] else "不在班表（有執行紀錄）", "", "", "", "",
                f"{p['name']} {venue_txt}".strip()]
        for i, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=i, value=xlsx_safe(v))
            c.alignment, c.border = wrap_l, border
        for i, d in enumerate(days):
            cell = p["cells"].get(str(d["day"]))
            txt = ""
            if cell:
                parts = [f"{s['venue']}{s['code']}" if len(p["venues"]) > 1 else s["code"] for s in cell["shifts"]]
                txt = "\n".join(parts)
                if cell.get("exec"):
                    txt = (txt + "\n" if txt else "") + f"執{cell['exec']}"
                if cell.get("work_min"):
                    txt = (txt + "\n" if txt else "") + f"{cell['work_min']:,}分"
            c = ws.cell(row=r, column=first_day_col + i, value=xlsx_safe(txt) or None)
            c.alignment, c.border = wrap_c, border
            if cell and cell["shifts"]:
                color = (cell["shifts"][0].get("color") or "").lstrip("#")
                if re.fullmatch(r"[0-9A-Fa-f]{6}", color) and cell["shifts"][0]["working"]:
                    c.fill = PatternFill("solid", fgColor=color.upper())
                    c.font = Font(color="FFFFFF", bold=True)
            elif d["is_weekend"]:
                c.fill = wkend_fill
        ws.cell(row=r, column=tot_col, value=p["work_days"]).border = border
        ws.cell(row=r, column=tot2_col, value=round(p["work_minutes"] / 60, 1)).border = border
        for col, key in ((tot2_col + 1, "avg_minutes"), (tot2_col + 2, "journal_minutes")):
            c = ws.cell(row=r, column=col, value=p[key])
            c.border, c.number_format = border, "#,##0"
        r += 1

    fit(ws_roster, True)

    # ── 第三張：排班執行表（子項×日，無總計欄）──
    ws = ws_items
    title(ws_items, "排班執行表", f"資料時間：{data.get('generated_at', '')}　狀態色：綠＝已完成、黃＝未完成、紅＝逾期")
    r = 3
    section(r, "工作子項（每格：排＝主管排定人員、執＝實際執行人員）", tot_col - 1)
    r += 1
    header(r)
    r += 1
    sub_fill = PatternFill("solid", fgColor="EEF2FF")
    summary = {g["key"]: g for g in data["groups"]}
    last_group = None
    for row in data["rows"]:
        if row["group"] != last_group:
            # 模組小計列（整月）：放在每個模組的第一列之前
            last_group = row["group"]
            g = summary.get(last_group)
            if g:
                for col in range(1, tot_col):
                    ws.cell(row=r, column=col).fill = sub_fill
                    ws.cell(row=r, column=col).border = border
                ws.cell(row=r, column=1, value=g["venue"]).font = Font(bold=True)
                ws.cell(row=r, column=2, value=g["label"]).font = Font(bold=True)
                c = ws.cell(row=r, column=4, value=_summary_text(g))
                c.font = Font(bold=True, color="1B3A5C")
                r += 1
        cells = row["cells"]
        people = []
        for c in cells.values():
            for n in c["executors"]:
                if n not in people:
                    people.append(n)
        child_name = row["child_name"] + ("（未排定日期）" if row.get("unscheduled") else "")
        vals = [row["venue"], row["module"], row["parent_no"], row["parent_name"],
                row["child_no"], child_name, "、".join(people)]
        for i, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=i, value=xlsx_safe(v) or None)
            c.alignment, c.border = wrap_l, border
        for i, d in enumerate(days):
            cell = cells.get(str(d["day"]))
            c = ws.cell(row=r, column=first_day_col + i, value=xlsx_safe(_cell_text(cell)) if cell else None)
            c.alignment, c.border = wrap_c, border
            if cell:
                c.fill = status_fill.get(cell["status"], status_fill["open"])
            elif d["is_weekend"]:
                c.fill = wkend_fill
        r += 1

    fit(ws_items, False)

    # ── 第一張：模組小計（整月）──
    ws2 = ws_sum
    ws2.cell(row=1, column=1, value=f"模組小計　{int(y)} 年 {int(m)} 月（整月）").font = Font(bold=True, size=14)
    ws2.cell(row=1, column=6, value=f"資料時間：{data.get('generated_at', '')}").font = Font(color="6B7280")
    heads2 = ["場域", "模組", "類別", "工項/案件數", "單位", "已完成", "預排數", "完成率(%)",
              "逾期", "未完成", "排≠執", "工時(分)", "工時(h)"]
    if filter_desc:
        ws2.cell(row=2, column=1, value=filter_desc).font = Font(bold=True, color="1B3A5C")
    for i, h in enumerate(heads2, 1):
        c = ws2.cell(row=3, column=i, value=h)
        c.fill, c.font, c.alignment, c.border = head_fill, white_b, wrap_c, border
    r2 = 4
    for g in data["groups"]:
        vals = [g["venue"], g["label"], g.get("category", ""), g["items"], g.get("unit", ""), g["done"],
                "—" if g.get("planned") is None else g["planned"], g["rate"], g["overdue"], g["open"],
                "—" if g.get("mismatch") is None else g["mismatch"], g["work_min"],
                round(g["work_min"] / 60, 1)]
        for i, v in enumerate(vals, 1):
            c = ws2.cell(row=r2, column=i, value=v)
            c.border = border
            if i >= 4 and isinstance(v, (int, float)):
                c.number_format = "#,##0.0" if isinstance(v, float) else "#,##0"
        r2 += 1
    # 合併小計列（2026-12-22）：與網頁 CARD_MERGE 一致，數字為成員相加
    #   例行維護＝商場週期保養＋全棟例行維護；每日巡檢＝商場每日巡檢＋整棟巡檢
    # 與網頁 SUMMARY_CELLS 一致：上級交辦／緊急、週期保養（含 IHG，不計預排）
    merged_sets = [
        (("mall_pm", "full_bldg_pm"), "例行維護（商場週期保養＋全棟例行維護）"),
        (("mall_fi", "full_bi"), "每日巡檢（每日巡檢＋整棟巡檢）"),
        (("mall_assign", "mall_urgent"), "上級交辦／緊急（商場上級交辦＋緊急事件）"),
        (("hotel_assign", "hotel_urgent"), "上級交辦／緊急（飯店上級交辦＋緊急事件）"),
        (("hotel_pm", "ihg"), "例行維護（飯店週期保養＋IHG客房保養）"),
    ]
    for keys, label in merged_sets:
        mg = [summary[k] for k in keys if k in summary]
        if len(mg) < 2:
            continue
        m_items = sum(g["items"] for g in mg)
        m_done = sum(g["done"] for g in mg)
        m_plan = [g["planned"] for g in mg if g.get("planned") is not None]
        m_mis = [g["mismatch"] for g in mg if g.get("mismatch") is not None]
        m_venue = "飯店" if mg[0]["venue"] == "飯店" else "商場＋全棟"
        m_unit = mg[0].get("unit", "") if len({g.get("unit", "") for g in mg}) == 1 else "項"
        vals = [m_venue, label, mg[0].get("category", ""), m_items, m_unit,
                m_done, sum(m_plan) if m_plan else "—", round(m_done / m_items * 100, 1) if m_items else 0,
                sum(g["overdue"] for g in mg), sum(g["open"] for g in mg),
                sum(m_mis) if m_mis else "—", sum(g["work_min"] for g in mg),
                round(sum(g["work_min"] for g in mg) / 60, 1)]
        for i, v in enumerate(vals, 1):
            c = ws2.cell(row=r2, column=i, value=v)
            c.border = border
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="EEF2FF")
            if i >= 4 and isinstance(v, (int, float)):
                c.number_format = "#,##0.0" if isinstance(v, float) else "#,##0"
        r2 += 1
    # 合計列：工項、已完成、逾期、未完成、工時加總；預排／排≠執只加有排定欄的模組
    tot_items = sum(g["items"] for g in data["groups"])
    tot_done = sum(g["done"] for g in data["groups"])
    plan_gs = [g for g in data["groups"] if g.get("planned") is not None]
    mis_gs = [g for g in data["groups"] if g.get("mismatch") is not None]
    tot_row = ["合計（篩選後）" if filtered else "合計（全部模組）", "", "", tot_items, "", tot_done,
               sum(g["planned"] for g in plan_gs) if plan_gs else "—",
               round(tot_done / tot_items * 100, 1) if tot_items else 0,
               sum(g["overdue"] for g in data["groups"]), sum(g["open"] for g in data["groups"]),
               sum(g["mismatch"] for g in mis_gs) if mis_gs else "—",
               sum(g["work_min"] for g in data["groups"])]
    tot_row.append(round(tot_row[-1] / 60, 1))
    for i, v in enumerate(tot_row, 1):
        c = ws2.cell(row=r2, column=i, value=v)
        c.border, c.font = border, Font(bold=True)
        if i >= 4 and isinstance(v, (int, float)):
            c.number_format = "#,##0.0" if isinstance(v, float) else "#,##0"
    for i, w in enumerate([6, 22, 10, 12, 6, 8, 8, 10, 6, 8, 8, 10, 9], 1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "C4"
    note_row = r2 + 2
    for txt in RATE_FORMULA_NOTES:
        ws2.cell(row=note_row, column=1, value=txt).font = Font(italic=True, color="555555")
        note_row += 1
    for g in data["groups"]:
        if not g.get("tab_days"):
            continue
        note_row += 1
        ws2.cell(row=note_row, column=1, value=f"{g['label']}（{g.get('venue', '')}）逐項目執行明細：應巡 {g['items']}｜已完成 {g['done']}｜完成率 {g['rate']:.1f}%").font = Font(bold=True)
        note_row += 1
        for t in g["tab_days"]:
            txt = f"• {t['name']}：" + (f"{len(t['days'])} 天（{'、'.join(str(x) for x in t['days'])}）" if t["days"] else "0 天")
            ws2.cell(row=note_row, column=1, value=txt)
            note_row += 1
        ws2.cell(row=note_row, column=1, value=f"合計 {g['done']} ÷（{g['tab_count']} × {g['days']}）＝ {g['rate']:.1f}%")
        note_row += 1

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── 日期格明細（Drawer）─────────────────────────────────────────────────────────
# 2026-12-21 Samuel：每一格都要能開明細。原本前端拿「當日工作日誌」去比對，
# 但週期保養有維修記錄時，工作日誌改用維修記錄的實際日期歸戶，排定日期那天就找不到。
# 改由後端依來源直接組出工作日誌同格式的列（JournalRow），找不到當日的就在本月其他天找，
# 週期保養仍找不到（例如維修記錄落在別月）則直接由保養子項組一列，保證有明細。
_CELL_FETCHERS: dict[str, Callable[[Session, int, int, int], list[dict]]] = {
    "dazhi": wj._fetch_dazhi, "luqun": wj._fetch_luqun,
    "hotel_pm": wj._fetch_hotel_pm, "mall_pm": wj._fetch_mall_pm, "full_bldg_pm": wj._fetch_full_bldg_pm,
    "ihg": wj._fetch_ihg, "hotel_di": wj._fetch_hotel_di, "mall_fi": wj._fetch_mall_fi,
    "full_bi": wj._fetch_full_bi, "other_tasks": wj._fetch_other_tasks,
}
CELL_SOURCES = set(_CELL_FETCHERS)


def _pm_fallback_row(db: Session, source: str, ragic_id: str) -> Optional[dict[str, Any]]:
    batch_model, item_model, _ = _PM_SOURCES[source]
    it = db.query(item_model).filter(item_model.ragic_id == ragic_id).first()
    if it is None:
        return None
    b = db.query(batch_model).filter(batch_model.ragic_id == it.batch_ragic_id).first()
    task = " ".join(filter(None, [it.task_name, getattr(it, "location", "")]))
    wl_model = _PM_WORKLOG[source]
    wls = db.query(wl_model).filter(wl_model.item_ragic_id == ragic_id).all()
    executors = wj._pm_exec_names(it.executor_name, wls)
    return wj._make_row(
        source=source,
        category="例行維護",
        task=task or "(無說明)",
        person=executors[0] if executors else UNASSIGNED,
        est_min=it.estimated_minutes or None,
        start_time=getattr(it, "start_time", "") or "",
        end_time=getattr(it, "end_time", "") or "",
        remark=getattr(it, "result_note", "") or "",
        ragic_id=it.ragic_id,
        ragic_url=wj._ragic_url(wj._SOURCE_PATH.get(source, ""), it.ragic_id) if wj._SOURCE_PATH.get(source) else "",
        detail={
            "日誌編號": (b.journal_no if b else "") or "",
            "保養月份": (b.period_month if b else "") or "",
            "項目(母)": it.parent_no or "",
            "項目(子)": (getattr(it, "child_no", None) or "") or "",
            "類別": getattr(it, "category", "") or "",
            "頻率": getattr(it, "frequency", "") or "",
            "區域": getattr(it, "location", "") or "",
            "排定日期": it.scheduled_date or "",
            "排定人員": it.scheduler_name or "",
            "執行人員": it.executor_name or "",
            "完成狀況": "已完成" if it.is_completed else "未完成",
            "執行結果": getattr(it, "result_note", "") or "",
        },
    )


def cell_journal_rows(db: Session, source: str, day: _date, ids: list[str]) -> list[dict[str, Any]]:
    fetch = _CELL_FETCHERS[source]
    cdb = wj._QueryCacheSession(db)   # 可能要掃整個月，各表只查一次
    want = [i for i in ids if i]
    found: dict[str, dict[str, Any]] = {}

    def scan(d: int) -> None:
        for r in fetch(cdb, day.year, day.month, d):
            rid = r.get("ragic_id") or ""
            if rid in want and rid not in found:
                found[rid] = r

    scan(day.day)
    if len(found) < len(want):
        for d in range(1, calendar.monthrange(day.year, day.month)[1] + 1):
            if d != day.day:
                scan(d)
            if len(found) == len(want):
                break
    if source in _PM_SOURCES:
        for rid in want:
            if rid not in found:
                row = _pm_fallback_row(db, source, rid)
                if row is not None:
                    found[rid] = row
    labels = wj._source_labels(db)
    out = []
    for rid in want:
        r = found.get(rid)
        if r is not None:
            r["source_label"] = labels.get(r["source"], r.get("source_label", ""))
            out.append(r)
    return out
