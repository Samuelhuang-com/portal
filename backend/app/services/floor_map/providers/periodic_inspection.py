"""
樓層巡檢圖 Provider — 商場週期巡檢、全棟週期巡檢（2026-12-25）

資料：periodic_insp_item／worklog；判定沿用 services/periodic_inspection_service.py
source_ref：'{樓層}|{項目(主)}'，例 '1-3F|空調箱'
點位顏色＝所選日期「當月應檢項目」的狀態（週期項目不是每天執行）；右側每日狀況＝實際巡檢日。
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from typing import Any, ClassVar

from sqlalchemy.orm import Session

from app.core.time import twnow
from app.services import periodic_inspection_service as svc
from app.services.floor_map.common import hhmm, merge_group_status, normalize_date
from app.services.floor_map.providers.base import FloorMapProvider

_SHARED = {"1-4F": "1F~4F 共用一筆", "1-3F": "1F~3F 共用一筆", "B1-B4F": "B1~B4 共用一筆"}


def _row(it: Any, logs: list[Any]) -> dict[str, Any]:
    result = svc.result_status(it.result_raw)
    abnormal = result == "abnormal"
    status = "abnormal" if abnormal else (result or "normal") if it.is_completed else "unchecked"
    readings = [{"label": label, "value": value}
                for label, value in (("度數", it.temperature), ("濕數", it.humidity)) if value]
    show = it.is_completed or abnormal
    return {
        "check_content":  f"{it.child_item}（{it.frequency}）" if it.frequency else it.child_item,
        "result_options": "",
        "kind":           "status",
        "status":         status,
        "results":        [{
            "batch_ragic_id": it.ragic_id,
            "ragic_url":      svc.item_url(it),
            "time_label":     "",
            "status":         status,
            "text":           (it.result_raw or "已巡檢") if show else "",
            "readings":       readings if show else [],
        }],
        "abnormal":       abnormal,
        "abnormal_note":  "；".join(w.record_note for w in logs if w.record_note) if abnormal else "",
    }


class PeriodicInspectionProvider(FloorMapProvider):
    site: ClassVar[str]
    attr_fields    = ["機房位置", "供應區域"]
    in_war_room    = False
    source_label   = "對應巡檢母項"
    empty_day_text = "當月無應檢項目"

    @staticmethod
    def _meta(floor: str, parent: str, system: str) -> dict[str, Any]:
        return {"source_ref": svc.group_key(floor, parent), "label": svc.group_label(floor, parent),
                "system": system, "shared_label": _SHARED.get(floor, "")}

    def groups(self) -> list[dict[str, Any]]:
        return [self._meta(f, p, s) for f, p, s in svc.SITE_GROUPS[self.site]]

    def dynamic_groups(self, db: Session) -> list[dict[str, Any]]:
        return [self._meta(g["floor"], g["parent"], g["system"]) for g in svc.groups_of(db, self.site)]

    def _due(self, db: Session, month: str) -> tuple[dict[str, list[Any]], dict[str, list[Any]]]:
        items = [i for i in svc.load_items(db, self.site, month) if svc.item_status(i) != "not_due"]
        by_ref: dict[str, list[Any]] = defaultdict(list)
        for i in items:
            by_ref[svc.group_key(i.floor, i.parent_item)].append(i)
        return by_ref, svc.load_worklogs(db, [i.ragic_id for i in items])

    def day_status(self, db: Session, insp_date: str) -> dict[str, dict[str, Any]]:
        by_ref, logs = self._due(db, insp_date[:7])
        out = {}
        for ref, g in self.group_map(db).items():
            items = by_ref.get(ref, [])
            rows = [_row(i, logs[i.ragic_id]) for i in items]
            wl = [(i, w) for i in items for w in logs[i.ragic_id]]
            out[ref] = {
                **g,
                "status":     merge_group_status(rows, bool(rows)),
                "rows":       rows,
                "batches":    [{
                    "ragic_id": w.ragic_id, "ragic_url": svc.item_url(i), "inspector": w.staff_name,
                    "start_hhmm": hhmm(w.start_time), "end_hhmm": hhmm(w.end_time),
                    "actual_minutes": svc.worklog_minutes(w),
                } for i, w in wl],
                "inspectors": list(dict.fromkeys(n for i in items for n in i.inspector_name.split("、") if n)),
                "actual_minutes": sum(svc.worklog_minutes(w) for _, w in wl),
            }
        return out

    def month_status(self, db: Session, source_ref: str, year: int, month: int) -> list[dict[str, Any]]:
        prefix = f"{year}/{month:02d}"
        by_ref, logs = self._due(db, prefix)
        by_day: dict[str, dict[str, Any]] = defaultdict(dict)
        for i in by_ref.get(source_ref, []):
            for w in logs[i.ragic_id]:
                by_day[normalize_date(w.start_time)][i.ragic_id] = i
        days = []
        for d in range(1, calendar.monthrange(year, month)[1] + 1):
            date_str = f"{prefix}/{d:02d}"
            rows = [_row(i, logs[i.ragic_id]) for i in by_day.get(date_str, {}).values()]
            days.append({"day": d, "date": date_str, "status": merge_group_status(rows, bool(rows)),
                         "abnormal_rows": sum(r["abnormal"] for r in rows)})
        return days

    def data_end(self, db: Session) -> str | None:
        months = svc.available_months(db, self.site)
        if not months:
            return None
        now = twnow()
        current = now.strftime("%Y/%m")
        if current in months:
            return now.strftime("%Y/%m/%d")
        past = [m for m in months if m < current]
        if not past:
            return f"{months[-1]}/01"      # 只有未來排程：最近的一個月
        year, mon = map(int, past[0].split("/"))
        return f"{past[0]}/{calendar.monthrange(year, mon)[1]:02d}"


class MallPeriodicInspectionProvider(PeriodicInspectionProvider):
    site            = "mall"
    module          = "mall_periodic_inspection"
    label           = "商場週期巡檢"
    view_permission = "mall_periodic_inspection_view"
    edit_permission = "mall_periodic_inspection_floor_map_edit"
    floors          = ["4f", "3f", "2f", "1f"]
    default_floor   = "3f"


class FullBuildingPeriodicInspectionProvider(PeriodicInspectionProvider):
    site            = "full"
    module          = "full_building_periodic_inspection"
    label           = "全棟週期巡檢"
    view_permission = "mall_full_building_periodic_inspection_view"
    edit_permission = "mall_full_building_periodic_inspection_floor_map_edit"
    floors          = ["rf", "b1f", "b2f", "b3f", "b4f"]
    default_floor   = "b1f"
