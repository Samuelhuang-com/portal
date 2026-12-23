"""
戰情 KPI（War Room）API — 2026-10-10 新增，第一階模組
Prefix: /api/v1/war-room

把「人員動態（工作日誌動線）」「樓層巡檢圖點位狀態」「未完成報修」「IHG 客房保養」
依樓層／房間／設備整合成一張整棟戰情圖，並提供房間與設備的履歷查詢。

權限（兩者都要有，見 CLAUDE.md §11.7）：
  1. 頁面權限 war_room_view
  2. 白名單 .env WAR_ROOM_ALLOWED_EMAILS（留空＝沒有任何人看得到，系統管理員也受限）

端點：
  GET /access                 目前帳號能否看（只需登入）
  GET /floors?date=           各樓層戰情（人員工作、巡檢點位狀態、未完成報修）＋全棟 KPI
  GET /hotel-floor-plan       客房標準層向量幾何（3D 樓層視圖用）
  GET /points                 全部樓層巡檢圖點位（履歷查詢下拉用）
  GET /point/{id}?date=&year=&month=   設備履歷：當日檢查結果＋當月每日狀況
  GET /room/{room_no}?days=   房間履歷：報修紀錄＋IHG 客房保養紀錄
  GET /work-table?month=      排班執行表：班表（飯＋商合併）＋子項×日（排定／執行）
  GET /work-table/export     排班執行表匯出 Excel
  GET /work-table/cell        排班執行表日期格明細（Drawer）
  GET /alerts?date=           異常告警清單 A1～A5（只偵測，不寄信）
  POST /alerts/send           寄出所選告警（dry_run=true 只回傳會寄給誰）
  GET/PUT /alert-settings     告警門檻與自動寄送開關
  GET /alert-log              最近的寄送紀錄
  GET/PUT /alert-recipients   告警收件人名單（飯店／商場分開，由使用者維護）

口徑（皆為「今日現況」）：
  - 未完成報修：排除 Ragic 已刪除（is_ragic_deleted）與取消／作廢；
      飯店＝處理狀態 ∈ dazhi_repair_service.UNFINISHED_STATUSES；
      商場＝處理狀態 ∉ luqun_repair_service.COMPLETED_STATUSES
  - 巡檢點位狀態：provider.day_status（與樓層巡檢圖同一份，四種狀態）
  - 人員工作：人員動線 /work-journal/path/day 同一份資料
"""
from __future__ import annotations

import calendar
import json
import re
import time
from datetime import date as _date, datetime, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.time import twnow
from app.dependencies import get_current_user, is_system_admin, require_permission
from app.models.user import User
from app.models.system_setting import SystemSetting
from app.models.dazhi_repair import DazhiRepairCase
from app.models.luqun_repair import LuqunRepairCase
from app.models.floor_map import FloorMapPoint
from app.models.ihg_room_maintenance import IHGRoomMaintenanceMaster, IHGRoomMaintenanceDetail
from app.routers.ihg_room_maintenance import CANONICAL_ROOM_SET, _calc_record_status
from app.routers.work_journal import _QueryCacheSession, _ragic_url, _SOURCE_PATH, _build_daily
from app.routers.work_journal_path import get_staff_path_day
from app.services import dazhi_repair_service as dazhi_svc
from app.services import luqun_repair_service as luqun_svc
from app.services.floor_map.providers import PROVIDERS, get_provider
from app.services.floor_map.registry import FLOOR_MAP, floor_image_path
from app.services.staff_path.locator import (
    FLOOR_INDEX, building_floors, load_hotel_plan, parse_floors, parse_rooms, room_floor,
)

PERM = "war_room_view"

router = APIRouter(dependencies=[Depends(get_current_user)])


# ── 白名單（CLAUDE.md §11.7）─────────────────────────────────────────────────
def _allowed_emails() -> set[str]:
    raw = getattr(settings, "WAR_ROOM_ALLOWED_EMAILS", "") or ""
    return {e.strip().lower() for e in re.split(r"[,;]", raw) if e.strip()}


def is_war_room_allowed(user: User) -> bool:
    return (getattr(user, "email", "") or "").strip().lower() in _allowed_emails()


def require_war_room(user: User = Depends(require_permission(PERM))) -> User:
    if not is_war_room_allowed(user):
        raise HTTPException(status_code=403, detail="戰情 KPI 尚未開放給此帳號")
    return user


@router.get("/access", summary="戰情 KPI — 目前帳號是否可看")
def get_access(user: User = Depends(get_current_user)):
    return {"allowed": is_war_room_allowed(user)}


# ── 共用 ─────────────────────────────────────────────────────────────────────
def _parse_date(s: Optional[str]) -> _date:
    if not s:
        return twnow().date()
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=422, detail="date 格式須為 YYYY-MM-DD")


def _repair_location(c: Any) -> tuple[Optional[str], list[str]]:
    """報修案件 → (房號, 樓層清單)。房號優先用同步時解析好的 room_no，須在 IHG 規範清單內。"""
    room = (c.room_no or "").strip()
    if room not in CANONICAL_ROOM_SET:
        rooms = parse_rooms(f"{c.floor or ''} {c.title or ''}")
        room = rooms[0] if rooms else ""
    if room:
        return room, [room_floor(room)]
    floors = parse_floors(c.floor or "") or parse_floors(c.title or "")
    return None, floors


def _repair_out(c: Any, source: str, now: datetime) -> dict[str, Any]:
    room, floors = _repair_location(c)
    occ = c.occurred_at
    return {
        "source": source,
        "source_label": "飯店工務報修" if source == "dazhi" else "商場工務報修",
        "ragic_id": c.ragic_id,
        "ragic_url": _ragic_url(_SOURCE_PATH[source], c.ragic_id),
        "case_no": c.case_no or "",
        "title": c.title or "",
        "status": c.status or "",
        "repair_type": c.repair_type or "",
        "floor_raw": c.floor or "",
        "room": room,
        "floors": floors,
        "responsible_unit": c.responsible_unit or "",
        "occurred_at": occ.strftime("%Y-%m-%d %H:%M") if occ else "",
        "completed_at": c.completed_at.strftime("%Y-%m-%d") if c.completed_at else "",
        "wait_days": (now - occ).days if occ else None,
    }


def _open_repairs(db: Session) -> list[dict[str, Any]]:
    """目前未完成的報修（今日現況），飯店＋商場。"""
    now = twnow()
    out: list[dict[str, Any]] = []
    hotel = (
        db.query(DazhiRepairCase)
        .filter(DazhiRepairCase.is_ragic_deleted.is_(False),
                DazhiRepairCase.status.in_(list(dazhi_svc.UNFINISHED_STATUSES)))
        .all()
    )
    out += [_repair_out(c, "dazhi", now) for c in hotel if not c.is_excluded_flag]
    mall = (
        db.query(LuqunRepairCase)
        .filter(LuqunRepairCase.is_ragic_deleted.is_(False))
        .all()
    )
    out += [
        _repair_out(c, "luqun", now) for c in mall
        if not c.is_excluded_flag and not luqun_svc.is_completed(c.status or "")
    ]
    out.sort(key=lambda r: -(r["wait_days"] or 0))
    return out


def _point_out(p: FloorMapPoint, group: dict, day: dict) -> dict[str, Any]:
    provider = get_provider(p.module)
    return {
        "id": p.id,
        "module": p.module,
        "module_label": provider.label if provider else p.module,
        "floor_key": p.floor_key,
        "x": p.x,
        "y": p.y,
        "label": p.label,
        "equipment_code": p.equipment_code or "",
        "source_ref": p.source_ref,
        "group_label": group.get("label", p.source_ref),
        "system": group.get("system", ""),
        "shared_label": group.get("shared_label", ""),
        "placement": p.placement or "confirmed",
        "status": (day.get(p.source_ref) or {}).get("status", "no_record"),
    }


# 戰情樓層順序：building_floors()（人員動線共用）不含 B1~B4；整棟巡檢 b1b4 點位在戰情內補一層（2026-11-06）
_WR_EXTRA_FLOORS = [{"key": "b1b4", "label": "B1~B4", "kind": "none", "rooms": []}]
_WR_FLOOR_INDEX = {**FLOOR_INDEX, "b1b4": FLOOR_INDEX.get("b4f", 0) + 0.5}


def _war_floors() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in building_floors():
        out.append(f)
        if f["key"] == "b4f":
            out += [dict(x) for x in _WR_EXTRA_FLOORS]
    return out


def _all_points(db: Session, insp_date: Optional[str]) -> list[dict[str, Any]]:
    """戰情點位（只含 in_war_room 模組）。
    two_level（例行維護）模組：母項狀態依點位所在樓層計算（day_status_floor）；
    母項底下子項全部停用（all_disabled）→ 不上圖。（2026-11-06）"""
    out: list[dict[str, Any]] = []
    for module, provider in PROVIDERS.items():
        if not provider.in_war_room:   # 不列入戰情 KPI 的模組略過
            continue
        pts = (
            db.query(FloorMapPoint)
            .filter(FloorMapPoint.module == module, FloorMapPoint.is_active.is_(True))
            .order_by(FloorMapPoint.floor_key, FloorMapPoint.sort_order, FloorMapPoint.id)
            .all()
        )
        if not pts:
            continue
        gmap = provider.group_map()
        cache: dict[Optional[str], dict] = {}

        def day_for(floor_key: str) -> dict:
            key = floor_key if provider.two_level else None
            if key not in cache:
                cache[key] = {}
                if insp_date:
                    try:
                        cache[key] = (provider.day_status_floor(db, insp_date, floor_key)
                                      if key else provider.day_status(db, insp_date))
                    except Exception:
                        db.rollback()
                        cache[key] = {}
            return cache[key]

        for p in pts:
            day = day_for(p.floor_key)
            if (day.get(p.source_ref) or {}).get("all_disabled"):
                continue
            out.append(_point_out(p, gmap.get(p.source_ref, {}), day))
    return out


# ── 樓層戰情 ─────────────────────────────────────────────────────────────────
@router.get("/floors", summary="戰情 KPI — 各樓層人員工作／巡檢點位／未完成報修",
            dependencies=[Depends(require_war_room)])
def get_floors(
    date: Optional[str] = Query(None, description="YYYY-MM-DD；省略＝今天"),
    db: Session = Depends(get_db),
):
    base = _parse_date(date)
    floors = _war_floors()
    keys = [f["key"] for f in floors]
    board: dict[str, dict[str, Any]] = {
        k: {"people": {}, "stops": 0, "work_min": 0, "rooms": set(), "points": [], "repairs": []}
        for k in keys + ["__unknown"]
    }

    # 1. 人員工作（與人員動態同一份）
    day = get_staff_path_day(date=base.isoformat(), venue="all", db=db)
    for p in day["persons"]:
        for s in p["stops"]:
            fl = s["floors"] or ["__unknown"]
            for f in fl:
                b = board.get(f) or board["__unknown"]
                b["stops"] += 1
                b["work_min"] += int(s.get("work_min") or 0) // max(1, len(fl))
                person = b["people"].setdefault(p["person"], {"person": p["person"], "stops": []})
                person["stops"].append({
                    "seq": s["seq"], "start_time": s["start_time"], "end_time": s["end_time"],
                    "task": s["row"]["task"], "room": s["room"], "confidence": s["confidence"],
                    "source_label": s["row"]["source_label"], "row": s["row"],
                })
                if s["room"] and f == room_floor(s["room"]):
                    b["rooms"].add(s["room"])

    # 2. 巡檢點位（當日狀態）
    for pt in _all_points(db, base.strftime("%Y/%m/%d")):
        (board.get(pt["floor_key"]) or board["__unknown"])["points"].append(pt)

    # 3. 未完成報修（今日現況）
    repairs = _open_repairs(db)
    for r in repairs:
        fl = r["floors"] or ["__unknown"]
        (board.get(fl[0]) or board["__unknown"])["repairs"].append(r)

    out_floors = []
    for f in floors + [{"key": "__unknown", "label": "未定位", "kind": "none", "rooms": []}]:
        b = board[f["key"]]
        pts = b["points"]
        cnt = {s: sum(1 for p in pts if p["status"] == s) for s in ("normal", "abnormal", "unchecked", "no_record")}
        out_floors.append({
            "key": f["key"],
            "label": f["label"],
            "kind": f["kind"],
            "rooms": f.get("rooms", []),
            "people": sorted(b["people"].values(), key=lambda x: x["person"]),
            "people_count": len(b["people"]),
            "stops": b["stops"],
            "work_min": b["work_min"],
            "rooms_visited": sorted(b["rooms"]),
            "points": pts,
            "point_status": cnt,
            "repairs": b["repairs"],
            "repairs_count": len(b["repairs"]),
            "plan": _plan_meta(f["key"]),
        })

    all_pts = [p for f in out_floors for p in f["points"]]
    return {
        "date": base.isoformat(),
        "generated_at": twnow().strftime("%Y-%m-%d %H:%M"),
        "floors": out_floors,
        "summary": {
            "persons": day["summary"]["persons"],
            "stops": day["summary"]["stops"],
            "work_min": sum(p["stats"]["work_min"] for p in day["persons"]),
            "points": len(all_pts),
            "abnormal": sum(1 for p in all_pts if p["status"] == "abnormal"),
            "unchecked": sum(1 for p in all_pts if p["status"] == "unchecked"),
            "no_record": sum(1 for p in all_pts if p["status"] == "no_record"),
            "repairs_open": len(repairs),
            "repairs_open_hotel": sum(1 for r in repairs if r["source"] == "dazhi"),
            "repairs_open_mall": sum(1 for r in repairs if r["source"] == "luqun"),
            "repairs_over_7d": sum(1 for r in repairs if (r["wait_days"] or 0) > 7),
        },
    }


# ── 設備（巡檢點位）履歷 ──────────────────────────────────────────────────────
def _plan_meta(floor_key: str) -> Optional[dict[str, Any]]:
    """樓層底圖尺寸與旋轉（Dashboard 疊底圖與點位換算用）；沒有底圖檔則為 None（2026-11-06）"""
    f = FLOOR_MAP.get(floor_key)
    if not f or not floor_image_path(floor_key).is_file():
        return None
    return {"width": f["width"], "height": f["height"], "rotation": float(f.get("rotation") or 0)}


@router.get("/floor-image/{floor_key}", summary="戰情 KPI — 樓層底圖（rotate＝顯示旋轉角度）",
            dependencies=[Depends(require_war_room)])
def get_floor_image(floor_key: str, rotate: float = Query(0, ge=-360, le=360)):
    if floor_key not in FLOOR_MAP:
        raise HTTPException(status_code=404, detail=f"未知的樓層：{floor_key}")
    path = floor_image_path(floor_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"找不到底圖檔：{path.name}")
    deg = round(float(rotate) % 360, 2)
    headers = {"Cache-Control": "private, no-cache"}
    if deg == 0:
        return FileResponse(path, media_type="image/webp", headers=headers)
    import io
    from PIL import Image
    resample = getattr(Image, "Resampling", Image).BICUBIC
    with Image.open(path) as im:
        out = im.convert("RGBA").rotate(deg, resample=resample, expand=True)
        buf = io.BytesIO()
        out.save(buf, format="WEBP", quality=90)
    return Response(content=buf.getvalue(), media_type="image/webp", headers=headers)


@router.get("/person-journal", summary="戰情 KPI — 人員工作日誌（人員×日期，具名人員，區間最多 31 天）",
            dependencies=[Depends(require_war_room)])
def get_person_journal(
    date_from: str = Query(..., description="YYYY-MM-DD"),
    date_to: str = Query(..., description="YYYY-MM-DD"),
    db: Session = Depends(get_db),
):
    """與 exec-work-dashboard「工作日誌」TAB 同口徑：_build_daily，person_scope=named（具名人員）、venue=all。"""
    start, end = _parse_date(date_from), _parse_date(date_to)
    if end < start:
        start, end = end, start
    if (end - start).days > 30:
        raise HTTPException(status_code=422, detail="區間最多 31 天")
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    persons: dict[str, dict[str, Any]] = {}
    with_data: set[str] = set()
    cdb = _QueryCacheSession(db)   # 區間內各表只查一次
    for d in days:
        key = d.isoformat()
        daily = _build_daily(cdb, d.year, d.month, d.day, person_scope="named", venue="all")
        for pd in daily["persons"]:
            name = pd["person"]
            if name == "未指定":
                continue
            ent = persons.setdefault(name, {"person": name, "total_min": 0, "cells": {}})
            for r in pd["rows"]:
                ent["total_min"] += r.get("work_min") or 0
                ent["cells"].setdefault(key, []).append(r)
                with_data.add(key)
    today = twnow().date()
    data_end = max(with_data) if with_data else min(end, today).isoformat()
    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "data_end": data_end,
        "days": [{"date": d.isoformat(), "weekday": "一二三四五六日"[d.weekday()]} for d in days],
        "persons": sorted(persons.values(), key=lambda x: (-x["total_min"], x["person"])),
        "generated_at": twnow().strftime("%Y-%m-%d %H:%M"),
    }


# ── 工作總覽（2026-11-24；規劃見 claude/plan_war_room_work_overview.md）──────────
# 口徑：工時一律走 _build_daily（具名人員，與工作日誌／矩陣同一份）。
#   實際工時＝work_min_basis ≠ estimated；預估工時＝work_min_basis = estimated。
#   實際＋預估＝/work-journal/matrix named TOTAL（對帳用）。
#   完成狀況：保養、報修、上級交辦／緊急事件（狀態）；每日巡檢無完成狀態，只計已登錄筆數。
#   未來排定的報修：報修無排定日欄位，故「即將到期」只含保養；未完成報修計入待執行。
WO_CATEGORIES = ["現場報修", "上級交辦", "緊急事件", "例行維護", "每日巡檢"]
WO_PM_SOURCES = ("hotel_pm", "mall_pm", "full_bldg_pm")
WO_WINDOW_DAYS = 7
WO_UPCOMING_MAX = 20
WO_RECENT_MAX = 10
WO_RANK_MAX = 5
WO_TREND_DAYS = 7
WO_PERSON_ITEMS_MAX = 60
# 人員散點圖紅區門檻：逾期件數 ≥ 或 實際工時（分鐘）≥ 即標示為紅區。數值待確認。
WO_RISK_OVERDUE = 3
WO_RISK_MINUTES = 6000
WO_CACHE_TTL = 60   # 秒；與前端 60 秒自動更新對齊
_wo_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _wo_month(s: Optional[str]) -> tuple[int, int]:
    if not s:
        t = twnow().date()
        return t.year, t.month
    try:
        dt = datetime.strptime(s, "%Y-%m")
    except ValueError:
        raise HTTPException(status_code=422, detail="month 格式須為 YYYY-MM")
    return dt.year, dt.month


def _wo_new_person(name: str) -> dict[str, Any]:
    return {"person": name, "actual_min": 0, "estimated_min": 0, "done": 0, "open": 0, "overdue": 0, "items": []}


def _wo_day_items(daily: dict[str, Any], d: _date, items: dict[tuple, dict[str, Any]],
                  per_person: Optional[dict[str, dict[str, Any]]], today: _date) -> None:
    """把單日 _build_daily 結果彙整進 items（去重：日期＋來源＋ragic_id）與 per_person（僅具名、僅已到期的完成狀態）。"""
    for pd in daily["persons"]:
        name = pd["person"]
        for r in pd["rows"]:
            basis = r.get("work_min_basis") or "none"
            wm = int(r.get("work_min") or 0)
            det = r.get("detail") or {}
            status = det.get("完成狀況")
            k = (d.isoformat(), r.get("source"), r.get("ragic_id") or r.get("task"))
            it = items.get(k)
            if it is None:
                it = items[k] = {
                    "date": d.isoformat(),
                    "source": r.get("source"),
                    "source_label": r.get("source_label", ""),
                    "category": r.get("category", ""),
                    "task": r.get("task", ""),
                    "status": status,
                    "planned_person": det.get("排定人員") or "",
                    "work_min": wm,
                    "basis": basis,
                    "ragic_url": r.get("ragic_url", ""),
                    "detail": {str(a): ("" if b is None else str(b)) for a, b in det.items()},
                    "persons": set(),
                }
            if name != "未指定":
                it["persons"].add(name)
            if per_person is not None and name != "未指定":
                pp = per_person.setdefault(name, _wo_new_person(name))
                pp["estimated_min" if basis == "estimated" else "actual_min"] += wm
                if status is not None and d <= today:
                    pp["done" if status == "已完成" else "open"] += 1


def _wo_finalize_item(it: dict[str, Any], state: Optional[str] = None) -> dict[str, Any]:
    out = {k: v for k, v in it.items() if k not in ("persons", "basis")}
    out["persons"] = ", ".join(sorted(it["persons"])) if it["persons"] else "未指定"
    out["is_estimated"] = it["basis"] == "estimated"
    if state:
        out["state"] = state
    return out


def _wo_trend(db: Session, y: int, m: int, today: _date, month_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """近 7 日（含今日）：每日已登錄實際工作筆數、完成數、完成率（無完成狀態者為 None）。"""
    out = []
    for i in range(WO_TREND_DAYS - 1, -1, -1):
        wd = today - timedelta(days=i)
        if wd.year == y and wd.month == m:
            day_items = [it for it in month_items if it["date"] == wd.isoformat()]
        else:
            tmp: dict[tuple, dict[str, Any]] = {}
            daily = _build_daily(db, wd.year, wd.month, wd.day, person_scope="all", venue="all")
            _wo_day_items(daily, wd, tmp, None, today)
            day_items = list(tmp.values())
        logged = sum(1 for it in day_items if it["basis"] != "estimated")
        due = [it for it in day_items if it["status"] is not None]
        done = sum(1 for it in due if it["status"] == "已完成")
        out.append({
            "date": wd.isoformat(),
            "logged": logged,
            "done": done,
            "rate": round(done / len(due) * 100) if due else None,
            "is_today": i == 0,
        })
    return out


def _wo_compute(db: Session, y: int, m: int, today: _date) -> dict[str, Any]:
    first = _date(y, m, 1)
    last = _date(y, m, calendar.monthrange(y, m)[1])
    per_person: dict[str, dict[str, Any]] = {}
    items: dict[tuple, dict[str, Any]] = {}
    cdb = _QueryCacheSession(db)   # 整月掃描、近 7 日、未來 7 日共用：各表只查一次

    # 1) 整月一次掃描：工時、人員、項目（完成狀況）
    d = first
    while d <= last:
        daily = _build_daily(cdb, d.year, d.month, d.day, person_scope="all", venue="all")
        _wo_day_items(daily, d, items, per_person, today)
        d += timedelta(days=1)

    today_s = today.isoformat()
    month_items = list(items.values())
    logged = [it for it in month_items if it["date"] <= today_s and it["basis"] != "estimated"]
    kpi_actual = sum(v["actual_min"] for v in per_person.values())
    kpi_estimated = sum(v["estimated_min"] for v in per_person.values())

    pm_open = [it for it in month_items if it["source"] in WO_PM_SOURCES and it["status"] == "未完成"]
    pending_pm = [it for it in pm_open if it["date"] >= today_s]
    overdue_pm = [it for it in pm_open if it["date"] < today_s]
    open_repairs = _open_repairs(db)

    for it in overdue_pm:
        for p in it["persons"]:
            per_person.setdefault(p, _wo_new_person(p))["overdue"] += 1

    # 2) 完成率環：每個工作類別一顆（只計有完成狀態且已到期的項目）＋總計
    rings = []
    done_all = total_all = 0
    for cat in WO_CATEGORIES:
        scoped = [it for it in month_items if it["category"] == cat and it["status"] is not None and it["date"] <= today_s]
        done = sum(1 for it in scoped if it["status"] == "已完成")
        total = len(scoped)
        done_all += done
        total_all += total
        # logged：本月已到期的實際工作筆數（不含預估）。無完成狀態的類別只顯示此數，不算完成率。
        logged_n = sum(1 for it in month_items
                       if it["category"] == cat and it["date"] <= today_s and it["basis"] != "estimated")
        rings.append({"category": cat, "done": done, "total": total,
                      "rate": round(done / total * 100) if total else None, "logged": logged_n})
    rings.append({"category": "總計", "done": done_all, "total": total_all,
                  "rate": round(done_all / total_all * 100) if total_all else None,
                  "logged": sum(r["logged"] for r in rings)})

    # 3) 近 7 日趨勢
    trend = _wo_trend(cdb, y, m, today, month_items)

    # 4) 最近完成（依日期倒序）
    completed = [it for it in month_items if it["status"] == "已完成" and it["date"] <= today_s]
    completed.sort(key=lambda it: (it["date"], it["source"] or ""), reverse=True)
    recent = [_wo_finalize_item(it) for it in completed[:WO_RECENT_MAX]]

    # 5) 已排定：逾期（本月、未完成、早於今日）＋ 7 日內（含今日）未完成保養
    window_items: dict[tuple, dict[str, Any]] = {}
    for i in range(WO_WINDOW_DAYS + 1):
        wd = today + timedelta(days=i)
        daily = _build_daily(cdb, wd.year, wd.month, wd.day, person_scope="all", venue="all")
        _wo_day_items(daily, wd, window_items, None, today)
    window_open = [it for it in window_items.values()
                   if it["source"] in WO_PM_SOURCES and it["status"] == "未完成"]
    upcoming_rows: list[dict[str, Any]] = []
    for it in sorted(overdue_pm, key=lambda x: (x["date"], x["source"] or "")):
        upcoming_rows.append(_wo_finalize_item(it, "逾期"))
    for it in sorted(window_open, key=lambda x: (x["date"], x["source"] or "")):
        state = "今日" if it["date"] == today_s else "即將"
        upcoming_rows.append(_wo_finalize_item(it, state))
    upcoming = upcoming_rows[:WO_UPCOMING_MAX]

    # 6) 人員：每人明細（最近優先）與紅區判定
    for it in sorted(month_items, key=lambda x: (x["date"], x["source"] or ""), reverse=True):
        for p in it["persons"]:
            pp = per_person.get(p)
            if pp is not None and len(pp["items"]) < WO_PERSON_ITEMS_MAX:
                pp["items"].append(_wo_finalize_item(it))
    people = []
    for p, pp in per_person.items():
        people.append({
            "person": p,
            "actual_min": pp["actual_min"],
            "estimated_min": pp["estimated_min"],
            "done": pp["done"],
            "open": pp["open"],
            "overdue": pp["overdue"],
            "risk": pp["overdue"] >= WO_RISK_OVERDUE or pp["actual_min"] >= WO_RISK_MINUTES,
            "items": pp["items"],
        })
    people.sort(key=lambda x: (-x["actual_min"], -x["estimated_min"], x["person"]))
    ranking = [{k: p[k] for k in ("person", "actual_min", "estimated_min", "done", "open")} for p in people[:WO_RANK_MAX]]

    data_end = max((it["date"] for it in logged), default=min(last, today).isoformat())
    return {
        "month": f"{y:04d}-{m:02d}",
        "today": today_s,
        "kpis": {
            "actual_min": kpi_actual,
            "estimated_min": kpi_estimated,
            "logged_count": len(logged),
            "pending_pm_count": len(pending_pm),
            "open_repairs_count": len(open_repairs),
            "overdue_count": len(overdue_pm),
        },
        "rings": rings,
        "trend": trend,
        "recent": recent,
        "upcoming": upcoming,
        "ranking": ranking,
        "people": people,
        "thresholds": {"overdue": WO_RISK_OVERDUE, "minutes": WO_RISK_MINUTES},
        "data_end": data_end,
        "generated_at": twnow().strftime("%Y-%m-%d %H:%M"),
    }


@router.get("/work-overview", summary="戰情 KPI — 工作總覽（工作日誌＋已排定工作，本月）",
            dependencies=[Depends(require_war_room)])
def get_work_overview(
    month: Optional[str] = Query(None, description="YYYY-MM，預設本月"),
    db: Session = Depends(get_db),
):
    y, m = _wo_month(month)
    today = twnow().date()
    key = f"{y:04d}-{m:02d}:{today.isoformat()}"
    now_ts = time.monotonic()
    hit = _wo_cache.get(key)
    if hit and now_ts - hit[0] < WO_CACHE_TTL:
        return hit[1]
    payload = _wo_compute(db, y, m, today)
    _wo_cache[key] = (now_ts, payload)
    return payload


# ── 排班執行表（2026-12-21，services/war_room_work_table.py）──────────────────
def _wt_data(db: Session, month: Optional[str], refresh: bool) -> dict[str, Any]:
    # 快取與計算在服務層，與集團決策 Dashboard 共用同一份（見 services/war_room_work_table.py）
    from app.services.war_room_work_table import get_work_table_cached
    y, m = _wo_month(month)
    return get_work_table_cached(db, y, m, twnow().date(), twnow().strftime("%Y-%m-%d %H:%M"), refresh)


@router.get("/work-table", summary="戰情 KPI — 排班執行表（班表＋子項×日，一個月）",
            dependencies=[Depends(require_war_room)])
def get_work_table(
    month: Optional[str] = Query(None, description="YYYY-MM，預設本月"),
    refresh: bool = Query(False, description="true＝不用快取、重新計算"),
    db: Session = Depends(get_db),
):
    return _wt_data(db, month, refresh)


@router.get("/work-table/cell", summary="戰情 KPI — 排班執行表：日期格明細（工作日誌同格式，供 Drawer）",
            dependencies=[Depends(require_war_room)])
def get_work_table_cell(
    source: str = Query(..., description="工作日誌來源 key（dazhi / luqun / hotel_pm / mall_pm / full_bldg_pm / ihg / hotel_di / mall_fi / full_bi / other_tasks）"),
    date: str = Query(..., description="YYYY-MM-DD"),
    ids: str = Query(..., description="Ragic 記錄 ID，逗號分隔"),
    db: Session = Depends(get_db),
):
    from app.services.war_room_work_table import CELL_SOURCES, cell_journal_rows
    if source not in CELL_SOURCES:
        raise HTTPException(status_code=422, detail="source 不支援")
    return {"rows": cell_journal_rows(db, source, _parse_date(date), [i.strip() for i in ids.split(",")][:50])}


@router.get("/work-table/export", summary="戰情 KPI — 排班執行表匯出 Excel",
            dependencies=[Depends(require_war_room)])
def export_work_table(
    month: Optional[str] = Query(None, description="YYYY-MM，預設本月"),
    venue: str = Query("全部", description="場域篩選：全部／飯店／商場（商場含全棟）"),
    groups: str = Query("", description="模組 group key，逗號分隔；空＝全部"),
    q: str = Query("", description="關鍵字（人員姓名或項目文字）"),
    db: Session = Depends(get_db),
):
    from urllib.parse import quote
    from app.services.war_room_work_table import build_filtered_work_table_xlsx
    data = _wt_data(db, month, False)
    content, fname = build_filtered_work_table_xlsx(data, venue, groups.split(","), q)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=work_table_{data['month']}.xlsx; filename*=UTF-8''{quote(fname)}"},
    )


@router.get("/hotel-floor-plan", summary="戰情 KPI — 客房標準層向量平面圖（3D 樓層用）",
            dependencies=[Depends(require_war_room)])
def get_hotel_floor_plan():
    """與人員動線同一份幾何；另開端點是因為戰情 KPI 不要求 STAFF_PATH_ALLOWED_EMAILS。"""
    return load_hotel_plan()


@router.get("/points", summary="戰情 KPI — 全部樓層巡檢圖點位清單",
            dependencies=[Depends(require_war_room)])
def list_points(db: Session = Depends(get_db)):
    pts = _all_points(db, None)
    pts.sort(key=lambda p: (_WR_FLOOR_INDEX.get(p["floor_key"], 99), p["module"], p["label"]))
    rooms = [r for f in building_floors() for r in f.get("rooms", [])]
    return {"points": pts, "rooms": rooms}


@router.get("/point/{point_id}", summary="戰情 KPI — 設備履歷（當日檢查結果＋當月每日狀況）",
            dependencies=[Depends(require_war_room)])
def get_point(
    point_id: int,
    date: Optional[str] = Query(None, description="YYYY-MM-DD；省略＝今天"),
    db: Session = Depends(get_db),
):
    p = db.query(FloorMapPoint).filter(FloorMapPoint.id == point_id, FloorMapPoint.is_active.is_(True)).first()
    if not p:
        raise HTTPException(status_code=404, detail="找不到這個點位")
    provider = get_provider(p.module)
    if not provider:
        raise HTTPException(status_code=404, detail=f"未知的模組：{p.module}")
    base = _parse_date(date)
    dstr = base.strftime("%Y/%m/%d")
    day = provider.day_status_floor(db, dstr, p.floor_key) if provider.two_level else provider.day_status(db, dstr)
    g = day.get(p.source_ref) or {}
    month = provider.month_status(db, p.source_ref, base.year, base.month)
    info = _point_out(p, provider.group_map().get(p.source_ref, {}), day)
    attrs = p.attrs if isinstance(p.attrs, dict) else {}
    info["attrs"] = {k: v for k, v in attrs.items() if v not in (None, "")}
    info["note"] = p.note or ""
    return {
        "date": base.isoformat(),
        "point": info,
        "today": {
            "status": g.get("status", "no_record"),
            "rows": g.get("rows", []),
            "batches": g.get("batches", []),
            "inspectors": g.get("inspectors", []),
            "actual_minutes": g.get("actual_minutes", 0),
            "abnormal_notes": g.get("abnormal_notes", []),
        },
        "month": month,
    }


# ── 房間履歷 ─────────────────────────────────────────────────────────────────
@router.get("/room/{room_no}", summary="戰情 KPI — 房間履歷（報修＋IHG 客房保養）",
            dependencies=[Depends(require_war_room)])
def get_room(
    room_no: str,
    days: int = Query(180, ge=7, le=730, description="報修紀錄往回看幾天（未完成的不受限）"),
    db: Session = Depends(get_db),
):
    room = room_no.strip()
    if room not in CANONICAL_ROOM_SET:
        raise HTTPException(status_code=404, detail=f"{room} 不在 IHG 規範房號清單")
    now = twnow()
    since = now - timedelta(days=days)

    repairs: list[dict[str, Any]] = []
    for model, source in ((DazhiRepairCase, "dazhi"), (LuqunRepairCase, "luqun")):
        rows = (
            db.query(model)
            .filter(model.is_ragic_deleted.is_(False))
            .filter((model.room_no == room) | (model.title.contains(room)) | (model.floor.contains(room)))
            .all()
        )
        for c in rows:
            if c.is_excluded_flag:
                continue
            r_room, _ = _repair_location(c)
            if r_room != room:
                continue      # 標題含 613 但其實是別的數字（金額等）→ 以解析結果為準
            open_ = (dazhi_svc.is_unfinished(c.status or "") if source == "dazhi"
                     else not luqun_svc.is_completed(c.status or ""))
            if not open_ and (not c.occurred_at or c.occurred_at < since):
                continue
            item = _repair_out(c, source, now)
            item["open"] = open_
            repairs.append(item)
    repairs.sort(key=lambda r: r["occurred_at"], reverse=True)

    ihg = (
        db.query(IHGRoomMaintenanceMaster)
        .filter(IHGRoomMaintenanceMaster.room_no == room)
        .order_by(IHGRoomMaintenanceMaster.maint_date.desc())
        .limit(12)
        .all()
    )
    ng: dict[str, int] = {}
    if ihg:
        for d in (
            db.query(IHGRoomMaintenanceDetail)
            .filter(IHGRoomMaintenanceDetail.master_ragic_id.in_([m.ragic_id for m in ihg]))
            .all()
        ):
            if (d.result or "").strip().upper() == "NG":
                ng[d.master_ragic_id] = ng.get(d.master_ragic_id, 0) + 1
    ihg_out = [{
        "ragic_id": m.ragic_id,
        "ragic_url": _ragic_url(_SOURCE_PATH["ihg"], m.ragic_id),
        "maint_date": (m.maint_date or "")[:10].replace("/", "-"),
        "maint_year": m.maint_year or "",
        "maint_month": m.maint_month or "",
        "maint_type": m.maint_type or "",
        # 與 IHG 客房保養模組同一判定（raw_json 檢查欄位）：completed / abnormal / pending
        "status": _calc_record_status(m.raw_json),
        "is_completed": bool(m.is_completed),
        "assignee": m.assignee_name or "",
        "checker": m.checker_name or "",
        "work_minutes": round(m.work_minutes) if m.work_minutes is not None else None,
        "ng_count": ng.get(m.ragic_id, 0),
        "notes": m.notes or "",
    } for m in ihg]

    return {
        "room": room,
        "floor": room_floor(room),
        "days": days,
        "repairs": repairs,
        "repairs_open": sum(1 for r in repairs if r["open"]),
        "ihg": ihg_out,
    }


# ── 異常告警（A1～A5；規格 docs/SPEC_war_room.md §7）─────────────────────────
from app.services import war_room_alert_service as alert_svc   # noqa: E402


class AlertSendBody(BaseModel):
    keys: list[str]
    dry_run: bool = True          # 預設乾跑：必須明確傳 false 才會真的寄
    force: bool = False           # True＝忽略去重（已寄過也再寄）


class AlertRecipient(BaseModel):
    email: str
    name: str = ""
    venues: list[str]
    enabled: bool = True


class AlertRecipientsBody(BaseModel):
    recipients: list[AlertRecipient]


class AlertSettingsBody(BaseModel):
    enabled: Optional[dict[str, bool]] = None
    repair_warn_days: Optional[int] = None
    repair_critical_days: Optional[int] = None
    inspect_deadline: Optional[str] = None
    ihg_lookback_days: Optional[int] = None
    repeat_critical_days: Optional[int] = None
    room_repeat_count: Optional[int] = None
    room_repeat_days: Optional[int] = None
    auto_send: Optional[bool] = None


# ── 值班總覽（2026-10-15 新增）：每個巡檢模組一張卡＋7 日趨勢 ─────────────────
TREND_DAYS = 7


def _overview_counts(pts: list[dict[str, Any]]) -> dict[str, Any]:
    cnt = {"normal": 0, "abnormal": 0, "unchecked": 0, "no_record": 0}
    for p in pts:
        cnt[p["status"]] = cnt.get(p["status"], 0) + 1
    judged = cnt["normal"] + cnt["abnormal"] + cnt["unchecked"]
    coverage = round((cnt["normal"] + cnt["abnormal"]) * 100 / judged) if judged else None
    return {**cnt, "total": len(pts), "judged": judged, "coverage": coverage}


@router.get("/overview", summary="戰情 KPI — 值班總覽（每個巡檢模組一張卡＋7 日趨勢）",
            dependencies=[Depends(require_war_room)])
def get_overview(
    date: Optional[str] = Query(None, description="YYYY-MM-DD；省略＝今天；趨勢為該日往前 7 天"),
    db: Session = Depends(get_db),
):
    base = _parse_date(date)
    now = twnow()
    is_today = base == now.date()
    deadline = alert_svc.get_settings(db)["inspect_deadline"]
    dl_h, dl_m = (int(x) for x in deadline.split(":"))
    past_deadline = is_today and (now.hour, now.minute) >= (dl_h, dl_m)

    days = [base - timedelta(days=TREND_DAYS - 1 - i) for i in range(TREND_DAYS)]
    day_points = {d: _all_points(db, d.strftime("%Y/%m/%d")) for d in days}
    today_pts = day_points[base]

    modules = []
    for module, provider in PROVIDERS.items():
        if not provider.in_war_room:   # 同 _all_points
            continue
        today = _overview_counts([p for p in today_pts if p["module"] == module])
        abnormal_pts = [p for p in today_pts if p["module"] == module and p["status"] == "abnormal"]
        unchecked_pts = [p for p in today_pts if p["module"] == module and p["status"] == "unchecked"]

        if today["abnormal"]:
            level = "critical"
            names = "、".join(f"{p['floor_key'].upper()} {p['label']}" for p in abnormal_pts[:3])
            headline = f"{today['abnormal']} 點位異常：{names}" + ("…" if len(abnormal_pts) > 3 else "")
        elif today["unchecked"] and past_deadline:
            level = "warning"
            headline = f"{today['unchecked']} 點位未填（已過 {deadline}）"
        elif today["unchecked"]:
            level = "ok"
            headline = f"{today['unchecked']} 點位待巡檢（截止 {deadline}）" if is_today else f"{today['unchecked']} 點位未填"
        elif not today["judged"]:
            level = "none"
            headline = "今日無排定巡檢"
        else:
            level = "ok"
            headline = "全部正常"

        trend = []
        for d in days:
            c = _overview_counts([p for p in day_points[d] if p["module"] == module])
            trend.append({"date": d.isoformat(), "normal": c["normal"], "abnormal": c["abnormal"],
                          "unchecked": c["unchecked"], "coverage": c["coverage"]})

        items = [
            {"id": p["id"], "label": p["label"], "floor_key": p["floor_key"], "group_label": p["group_label"],
             "equipment_code": p["equipment_code"], "status": p["status"]}
            for p in (abnormal_pts + unchecked_pts)[:50]
        ]
        modules.append({
            "module": module,
            "label": provider.label,
            "venue": alert_svc.MODULE_VENUE.get(module, "both"),
            "venue_label": alert_svc.VENUE_LABEL[alert_svc.MODULE_VENUE.get(module, "both")],
            "level": level,
            "headline": headline,
            "today": today,
            "trend": trend,
            "items": items,
            "items_total": today["abnormal"] + today["unchecked"],
        })

    return {
        "date": base.isoformat(),
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "deadline": deadline,
        "is_today": is_today,
        "trend_days": [d.isoformat() for d in days],
        "modules": modules,
    }


# 巡檢城市人偶：巡檢模組 → 工作日誌來源（2026-12-23）
CITY_PEOPLE_SOURCE = {
    "mall_facility_inspection":       "mall_fi",
    "full_building_inspection":       "full_bi",
    "hotel_daily_inspection":         "hotel_di",
    "mall_periodic_maintenance":      "mall_pm",
    "mall_full_building_maintenance": "full_bldg_pm",
    "hotel_periodic_maintenance":     "hotel_pm",
}


@router.get("/city-people", summary="戰情 KPI — 巡檢城市人員（工作日誌具名人員，模組×近 7 日）",
            dependencies=[Depends(require_war_room)])
def get_city_people(
    date: Optional[str] = Query(None, description="YYYY-MM-DD；省略＝今天；往前 7 天"),
    db: Session = Depends(get_db),
):
    """口徑同工作日誌（_build_daily、具名人員）；工時為原始值，不扣重疊。
    回傳 days[日期][巡檢模組] = [{name, work_min, rows}]。"""
    base = _parse_date(date)
    module_of = {src: module for module, src in CITY_PEOPLE_SOURCE.items()}
    cdb = _QueryCacheSession(db)   # 7 天內各表只查一次
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for i in range(TREND_DAYS - 1, -1, -1):
        d = base - timedelta(days=i)
        acc: dict[str, dict[str, dict[str, Any]]] = {}
        for pd in _build_daily(cdb, d.year, d.month, d.day, person_scope="named", venue="all")["persons"]:
            for r in pd["rows"]:
                module = module_of.get(r["source"])
                if not module:
                    continue
                ent = acc.setdefault(module, {}).setdefault(
                    pd["person"], {"name": pd["person"], "work_min": 0, "rows": 0})
                ent["work_min"] += r.get("work_min") or 0
                ent["rows"] += 1
        out[d.isoformat()] = {
            m: sorted(v.values(), key=lambda x: (-x["work_min"], x["name"])) for m, v in acc.items()
        }
    return {"date": base.isoformat(), "days": out}


@router.get("/alerts", summary="戰情 KPI — 異常告警清單（只偵測，不寄信）",
            dependencies=[Depends(require_war_room)])
def get_alerts(
    date: Optional[str] = Query(None, description="YYYY-MM-DD；省略＝今天"),
    db: Session = Depends(get_db),
):
    base = _parse_date(date)
    alerts = alert_svc.compute_alerts(db, ref_date=base)
    rc = alert_svc.recipients(db)
    cfg = alert_svc.get_settings(db)
    by_type = {t: sum(1 for a in alerts if a["type"] == t) for t in alert_svc.TYPE_LABEL}
    return {
        "date": base.isoformat(),
        "generated_at": twnow().strftime("%Y-%m-%d %H:%M"),
        "alerts": alerts,
        "summary": {
            "total": len(alerts),
            "critical": sum(1 for a in alerts if a["level"] == "critical"),
            "warning": sum(1 for a in alerts if a["level"] == "warning"),
            "info": sum(1 for a in alerts if a["level"] == "info"),
            "due": sum(1 for a in alerts if a["due"]),
            "by_type": by_type,
        },
        "recipients": {"hotel": rc["hotel"], "mall": rc["mall"]},
        "auto_send": cfg["auto_send"],
        "type_labels": alert_svc.TYPE_LABEL,
    }


@router.post("/alerts/send", summary="戰情 KPI — 寄出所選告警（預設乾跑）")
def post_alerts_send(
    body: AlertSendBody,
    user: User = Depends(require_war_room),
    db: Session = Depends(get_db),
):
    # 不信任前端傳來的內容：用 key 重新偵測，只寄後端自己算出來的項目
    wanted = set(body.keys)
    if not wanted:
        raise HTTPException(status_code=422, detail="請先勾選要寄出的告警")
    alerts = [a for a in alert_svc.compute_alerts(db)
              if a["key"] in wanted and (body.force or a["due"] or body.dry_run)]
    if not alerts:
        raise HTTPException(status_code=409, detail="所選項目已不存在，或今天已寄過（需要再寄請勾「強制再寄」）")
    return alert_svc.send_alerts(
        db, alerts, by=getattr(user, "email", "") or "user", mode="manual",
        dry_run=body.dry_run, title="異常告警",
    )


@router.get("/alert-settings", summary="戰情 KPI — 告警設定",
            dependencies=[Depends(require_war_room)])
def get_alert_settings(db: Session = Depends(get_db)):
    return alert_svc.get_settings(db)


@router.put("/alert-settings", summary="戰情 KPI — 儲存告警設定")
def put_alert_settings(
    body: AlertSettingsBody,
    user: User = Depends(require_war_room),
    db: Session = Depends(get_db),
):
    try:
        return alert_svc.save_settings(
            db, body.model_dump(exclude_none=True), getattr(user, "email", "") or "user")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/alert-log", summary="戰情 KPI — 告警寄送紀錄",
            dependencies=[Depends(require_war_room)])
def get_alert_log(db: Session = Depends(get_db)):
    return {"log": alert_svc.get_log(db)}


@router.get("/alert-recipients", summary="戰情 KPI — 告警收件人名單",
            dependencies=[Depends(require_war_room)])
def get_alert_recipients(db: Session = Depends(get_db)):
    return {"recipients": alert_svc.get_recipient_list(db)}


@router.put("/alert-recipients", summary="戰情 KPI — 儲存告警收件人名單（整份取代）")
def put_alert_recipients(
    body: AlertRecipientsBody,
    user: User = Depends(require_war_room),
    db: Session = Depends(get_db),
):
    try:
        return {"recipients": alert_svc.save_recipient_list(
            db, [x.model_dump() for x in body.recipients], getattr(user, "email", "") or "user")}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ── 頁簽設定（2026-11-11）：顯示／隱藏、改名；讀取＝戰情權限，儲存＝僅系統管理員 ─────
# 存在 system_settings（JSON），不需 migration；沒有紀錄時採預設（中控台隱藏）。
TAB_CONFIG_KEY = "war_room.tab_config"
TAB_KEYS = ("overview", "work-overview", "work-table", "control", "dashboard", "iso", "city", "alerts", "staff", "person-journal", "history")
TAB_DEFAULT_HIDDEN = ("control",)   # 工務營運中控台：開發中，先隱藏
TAB_LABEL_MAX = 30


def _load_tab_config(db: Session) -> dict[str, Any]:
    # 讀寫邏輯在共用服務 services/tab_config.py（與集團決策 Dashboard 共用）
    from app.services.tab_config import load_tab_config
    return load_tab_config(db, TAB_CONFIG_KEY, TAB_KEYS, TAB_DEFAULT_HIDDEN)


from app.services.tab_config import TabConfigBody  # noqa: E402  共用（含 order 欄位）


@router.get("/tab-config", summary="戰情 KPI — 頁簽顯示與名稱設定",
            dependencies=[Depends(require_war_room)])
def get_tab_config(db: Session = Depends(get_db)):
    return _load_tab_config(db)


@router.put("/tab-config", summary="戰情 KPI — 儲存頁簽設定（僅系統管理員）",
            dependencies=[Depends(require_war_room), Depends(is_system_admin)])
def put_tab_config(
    body: TabConfigBody,
    user: User = Depends(require_war_room),
    db: Session = Depends(get_db),
):
    from app.services.tab_config import save_tab_config
    who = getattr(user, "email", "") or "user"
    return save_tab_config(db, TAB_CONFIG_KEY, body, TAB_KEYS, who)
