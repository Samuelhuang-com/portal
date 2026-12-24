"""
商場／全棟週期巡檢 統計與判定（2026-12-25）

2026-12-24 Samuel 裁示：Dashboard 依「當月應檢項目」統計（應檢、已檢、逾期），不用每日缺漏天數。

當月應檢（is_due）——每月排程會帶出全部項目，含非本月的季項目，不能只看排程月份：
  1. 已有巡檢記錄 → 計入
  2. 執行月份有值 → 該月在執行月份內才計入
  3. 執行月份空白 → 依頻率推算（月＝每月；其他自 1 月起算）；頻率空白或未知 → 計入

已檢：每一筆巡檢記錄都有開始與結束時間。
逾期：應檢、未完成，且「結束日期（沒填則排定日期）」已過；兩者都沒填以月底為準。
異常：依「運轉狀況(結果)」；未知選項視為異常，避免漏報。
"""
from __future__ import annotations

import calendar
import json
from datetime import date, datetime
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.core.time import twnow
from app.models.periodic_inspection import PeriodicInspItem, PeriodicInspWorklog
from app.services.floor_map.common import normalize_date, ragic_record_url
from app.services.periodic_inspection_sync import SITES

FREQ_INTERVAL = {"月": 1, "雙月": 2, "季": 3, "半年": 6, "年": 12}

# (樓層, 項目(主), 系統)；TAB 與樓層巡檢圖的固定順序，Ragic 新增的母項會自動排在後面
SITE_GROUPS: dict[str, list[tuple[str, str, str]]] = {
    "mall": [
        ("1-4F", "配電室", "電力"),
        ("4F", "空調箱", "空調"),
        ("3F", "靜電機", "油煙處理"),
        ("1-3F", "空調箱", "空調"),
        ("1F", "水洗機", "油煙處理"),
    ],
    "full": [
        ("RF", "冷卻水塔", "空調"),
        ("B1F", "發電機", "電力"),
        ("B1F", "電信設備", "電信"),
        ("B4F", "連續壁", "結構"),
        ("B1-B4F", "抽排風設備", "排風"),
    ],
}

NORMAL_RESULTS = {"正常", "乾淨"}
# 記錄值：不判定正常或異常。低／中／高、電瓶電壓範圍、查修表為全棟表單的選項
MEASURE_RESULTS = {"室內度數濕度", "低", "中", "高", "查修表", "靜置12.4V~12.7V", "充電13.5V~14.5V"}

STATUS_LABEL = {
    "completed": "已檢", "in_progress": "巡檢中", "overdue": "逾期",
    "scheduled": "待執行", "unscheduled": "未排定", "not_due": "非本月",
}


def group_key(floor: str, parent: str) -> str:
    return f"{floor}|{parent}"


def group_label(floor: str, parent: str) -> str:
    return " ".join(x for x in (floor, parent) if x) or "未分類"


def exec_months(item: Any) -> list[int]:
    try:
        return json.loads(item.exec_months_json or "[]")
    except ValueError:
        return []


def is_due(item: Any) -> bool:
    if item.start_time or item.end_time:
        return True
    month = int((item.period_month or "0/0").split("/")[1])
    months = exec_months(item)
    if months:
        return month in months
    interval = FREQ_INTERVAL.get((item.frequency or "").strip())
    return True if interval is None else (month - 1) % interval == 0


def result_status(raw: str) -> str:
    """normal / abnormal / measure / 空字串（未填）"""
    text = (raw or "").strip()
    if not text:
        return ""
    if text in NORMAL_RESULTS:
        return "normal"
    if text in MEASURE_RESULTS or text.startswith("□"):
        return "measure"
    return "abnormal"


def deadline(item: Any) -> str:
    if item.schedule_end_date or item.scheduled_date:
        return item.schedule_end_date or item.scheduled_date
    year, month = map(int, item.period_month.split("/"))
    return f"{item.period_month}/{calendar.monthrange(year, month)[1]:02d}"


def item_status(item: Any, today: date | None = None) -> str:
    if item.is_completed:
        return "completed"
    if not is_due(item):
        return "not_due"
    today_str = (today or twnow().date()).strftime("%Y/%m/%d")
    if deadline(item) < today_str:
        return "overdue"
    if item.start_time or item.end_time:
        return "in_progress"
    return "scheduled" if item.scheduled_date else "unscheduled"


def _parse_dt(raw: str) -> datetime | None:
    text = (raw or "").strip().replace("-", "/")
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def worklog_minutes(w: Any) -> int:
    start, end = _parse_dt(w.start_time), _parse_dt(w.end_time)
    if not start or not end or end < start:
        return 0
    return round((end - start).total_seconds() / 60)


def item_url(item: Any) -> str:
    return ragic_record_url(SITES[item.site]["item_path"], item.ragic_id.split("_", 1)[1])


# ── 讀取 ──────────────────────────────────────────────────────────────────────

def load_items(db: Session, site: str, month: str) -> list[PeriodicInspItem]:
    items = db.query(PeriodicInspItem).filter(
        PeriodicInspItem.site == site, PeriodicInspItem.period_month == month,
    ).all()
    items.sort(key=lambda i: (i.batch_ragic_id, i.seq_no, i.ragic_id))
    return items


def load_worklogs(db: Session, item_ids: Iterable[str]) -> dict[str, list[PeriodicInspWorklog]]:
    ids = list(item_ids)
    out: dict[str, list[PeriodicInspWorklog]] = {i: [] for i in ids}
    for n in range(0, len(ids), 500):
        for w in db.query(PeriodicInspWorklog).filter(PeriodicInspWorklog.item_ragic_id.in_(ids[n:n + 500])).all():
            out[w.item_ragic_id].append(w)
    for rows in out.values():
        rows.sort(key=lambda w: (w.start_time, w.seq_no))
    return out


def available_months(db: Session, site: str) -> list[str]:
    rows = db.query(PeriodicInspItem.period_month).filter(PeriodicInspItem.site == site).distinct().all()
    return sorted({r[0] for r in rows if r[0]}, reverse=True)


def groups_of(db: Session, site: str) -> list[dict[str, str]]:
    systems = {(f, p): s for f, p, s in SITE_GROUPS[site]}
    pairs = list(systems)
    rows = db.query(PeriodicInspItem.floor, PeriodicInspItem.parent_item).filter(
        PeriodicInspItem.site == site).distinct().all()
    pairs += sorted({(r[0], r[1]) for r in rows} - set(pairs))
    return [{"key": group_key(f, p), "floor": f, "parent": p, "label": group_label(f, p),
             "system": systems.get((f, p), "其他")} for f, p in pairs]


# ── 統計 ──────────────────────────────────────────────────────────────────────

def calc_kpi(items: Iterable[Any], today: date | None = None) -> dict[str, Any]:
    """只計當月應檢項目。"""
    statuses, abnormal, total_items = [], 0, 0
    for it in items:
        total_items += 1
        st = item_status(it, today)
        if st == "not_due":
            continue
        statuses.append(st)
        abnormal += result_status(it.result_raw) == "abnormal"
    due, completed = len(statuses), statuses.count("completed")
    return {
        "total_items":     total_items,
        "due":             due,
        "completed":       completed,
        "in_progress":     statuses.count("in_progress"),
        "overdue":         statuses.count("overdue"),
        "pending":         statuses.count("scheduled") + statuses.count("unscheduled"),
        "abnormal":        abnormal,
        "completion_rate": round(completed / due * 100, 1) if due else 0.0,
    }


def item_out(it: Any, worklogs: list[Any], today: date | None = None) -> dict[str, Any]:
    st = item_status(it, today)
    return {
        "ragic_id":          it.ragic_id,
        "ragic_url":         item_url(it),
        "group_key":         group_key(it.floor, it.parent_item),
        "group_label":       group_label(it.floor, it.parent_item),
        "seq_no":            it.seq_no,
        "floor":             it.floor,
        "parent_item":       it.parent_item,
        "child_item":        it.child_item,
        "frequency":         it.frequency,
        "exec_months":       exec_months(it),
        "scheduled_date":    it.scheduled_date,
        "schedule_end_date": it.schedule_end_date,
        "scheduler_name":    it.scheduler_name,
        "inspector_name":    it.inspector_name,
        "status":            st,
        "status_label":      STATUS_LABEL[st],
        "result_raw":        it.result_raw,
        "result_status":     result_status(it.result_raw),
        "temperature":       it.temperature,
        "humidity":          it.humidity,
        "estimated_minutes": it.estimated_minutes,
        "actual_minutes":    sum(worklog_minutes(w) for w in worklogs),
    }


def calendar_rows(groups: list[dict[str, str]], items: list[Any], worklogs: dict[str, list[Any]],
                  month: str, today: date | None = None) -> list[dict[str, Any]]:
    """母項 × 日。應檢項目放在排定日，以及實際巡檢日（同一天只算一次）。"""
    year, mon = map(int, month.split("/"))
    max_day = calendar.monthrange(year, mon)[1]
    cells: dict[str, dict[int, dict[str, Any]]] = {g["key"]: {} for g in groups}
    for it in items:
        if item_status(it, today) == "not_due":
            continue
        days = {it.scheduled_date} | {normalize_date(w.start_time) for w in worklogs.get(it.ragic_id, [])}
        for d in days:
            if d.startswith(f"{month}/"):
                cells[group_key(it.floor, it.parent_item)].setdefault(int(d[-2:]), {})[it.ragic_id] = it
    out = []
    for g in groups:
        daily = {}
        for day in range(1, max_day + 1):
            its = list(cells[g["key"]].get(day, {}).values())
            daily[str(day)] = {
                "has_record":      bool(its),
                "completion_rate": round(sum(i.is_completed for i in its) / len(its) * 100, 1) if its else 0,
                "abnormal_count":  sum(result_status(i.result_raw) == "abnormal" for i in its),
                "pending_count":   0,
                "item_ids":        [i.ragic_id for i in its],
            }
        out.append({"key": g["key"], "label": g["label"], "daily": daily})
    return out
