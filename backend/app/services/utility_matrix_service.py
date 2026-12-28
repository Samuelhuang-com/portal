"""
商場與飯店水電管理 — 月表輸入（依日期登打）與抄錶 Sheet 匯入（2026-11-30）

規則（Samuel 2026-11-30 決定，docs/SPEC_utility_billing.md §15.12）：
  - 不預先開抄表日期；有人輸入某一天才建立該天的場次（task_type＋read_date）。
  - 月用量＝本月最後一筆讀數 − 上月最後一筆讀數（不限 28／30／31 日）；最後一筆不是月底時警示「月底未抄」。
  - 建議抄表日（參數 suggest_days.<類別>）只提醒、不強制。
  - 貼上／匯入遇到已有資料：覆寫並留異動紀錄。
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any, Optional

from openpyxl.utils import column_index_from_string, get_column_letter
from sqlalchemy.orm import Session

from app.models.utility import UtilityClose, UtilityMeter, UtilityReading, UtilitySession
from app.services import utility_service as S

TASKS = ["building", "tenant_power", "tenant_water", "tenant_mid", "external", "water_bill"]
ROUTE_KINDS = {
    "building": ("building", ("power", "water", "ac_box")),
    "water_bill": (None, ("water",)),
    "tenant_power": ("tenant", ("tenant_power",)),   # 2026-12-01 拆分：專櫃電（MGL／MEL）
    "tenant_water": ("tenant", ("tenant_water",)),   # 2026-12-01 拆分：專櫃水
    "tenant_mid": ("tenant", ("tenant_power",)),
    "external": ("external", ("external",)),
}
SUGGEST_DEFAULT = {"building": "1,15,25,L", "tenant_power": "25", "tenant_water": "25", "tenant_mid": "15", "external": "25", "water_bill": "L"}
SHEET_CODE_ALIAS = {"泰市場另接": "THAI-EXT"}
WATER_COLS = {"BA": "W-TOTAL", "BC": "W-MALL", "BE": "W-HOTEL", "BG": "W-THAI"}
WEEKDAYS = "一二三四五六日"


# ── 共用 ─────────────────────────────────────────────────────────────────────
def _excel_pos(mt: UtilityMeter) -> tuple[int, int, int]:
    """依 excel_ref 排出與現行 Excel 相同的欄序：主抄錶 Sheet 在前、空調箱電表在後。"""
    ref = mt.excel_ref or ""
    m = re.search(r"!([A-Z]{1,3})\d", ref)
    rank = 1 if "空調箱" in ref else 0
    return (rank, column_index_from_string(m.group(1)) if m else 9999, mt.route_seq or 0)


def route_meters(db: Session, task: str, period: Optional[str] = None) -> list[UtilityMeter]:
    route, kinds = ROUTE_KINDS[task]
    q = db.query(UtilityMeter).filter(UtilityMeter.is_active.is_(True), UtilityMeter.kind.in_(kinds))
    if route:
        q = q.filter(UtilityMeter.route == route)
    ms = q.all()
    if period:   # 生效／停用月份：只取該月仍有效的電錶（停用後過去月份仍看得到）
        ms = [m for m in ms if (not m.active_from or m.active_from <= period) and (not m.active_to or m.active_to >= period)]
    if task == "tenant_mid":
        ms = [m for m in ms if m.price_summer is not None and m.price_nonsummer is not None
              and float(m.price_summer) != float(m.price_nonsummer)]
    if task == "building":
        return sorted(ms, key=_excel_pos)
    return sorted(ms, key=lambda m: (m.route_seq or 0, m.code))


def is_closed(db: Session, period: str) -> bool:
    c = db.query(UtilityClose).filter(UtilityClose.period == period).first()
    return bool(c and c.status == "closed")


def suggested_days(db: Session, period: str, task: str) -> list[date]:
    if task == "tenant_mid" and int(period[5:]) not in (5, 10):
        return []
    raw = str(S.get_params(db, period).get(f"suggest_days.{task}") or SUGGEST_DEFAULT.get(task, ""))
    ld = S.last_day(period)
    out: set[date] = set()
    for tok in re.split(r"[,，、\s]+", raw.strip()):
        if not tok:
            continue
        if tok.upper() in ("L", "月底"):
            out.add(ld)
        elif tok.isdigit() and 1 <= int(tok) <= 31:
            out.add(date(ld.year, ld.month, min(int(tok), ld.day)))
    return sorted(out)


def _has_value(db: Session, sess_id: int) -> bool:
    return db.query(UtilityReading.id).filter(UtilityReading.session_id == sess_id).first() is not None


def prune_empty(db: Session, period: str) -> int:
    """刪除沒有任何讀數的場次（舊版預開的日期、或改空的日期）；使用者手動存下的空白抄表日保留。"""
    n = 0
    for s in db.query(UtilitySession).filter(UtilitySession.period == period).all():
        if s.notes != S.KEEP_BLANK and not _has_value(db, s.id):
            db.delete(s)
            n += 1
    db.flush()
    return n


def refresh_month_end(db: Session, period: str, task: str) -> Optional[UtilitySession]:
    """月底旗標＝該類別當月最後一個有讀數的場次（舊程式與報表仍讀 is_month_end）。"""
    sess = (db.query(UtilitySession).filter(UtilitySession.period == period, UtilitySession.task_type == task)
            .order_by(UtilitySession.read_date.desc()).all())
    last = None
    for s in sess:
        has = db.query(UtilityReading.id).filter(UtilityReading.session_id == s.id,
                                                 UtilityReading.cumulative_value.isnot(None)).first() is not None
        if last is None and has:
            last = s
    for s in sess:
        s.is_month_end = s is last
    db.flush()
    return last


def _cell(rd: UtilityReading) -> dict[str, Any]:
    codes = (rd.warn_codes or "").split(",") if rd.warn_codes else []
    return {"face": S.f(rd.face_value), "cumulative": S.f(rd.cumulative_value), "rollover": bool(rd.rollover),
            "unreadable_reason": rd.unreadable_reason, "note": rd.note, "status": rd.status, "codes": codes,
            "warn_text": "；".join(S.WARN_TEXT.get(c, c) for c in codes), "source_ref": rd.source_ref,
            "entered_by": rd.entered_by, "entered_at": rd.entered_at}


# ── 讀月表 ───────────────────────────────────────────────────────────────────
def get_matrix(db: Session, period: str, task: str) -> dict[str, Any]:
    if task not in TASKS:
        raise ValueError(f"不認得的抄表類別：{task}")
    prune_empty(db, period)
    meters = route_meters(db, task, period)
    ids = [m.id for m in meters]
    sessions = (db.query(UtilitySession).filter(UtilitySession.period == period, UtilitySession.task_type == task)
                .order_by(UtilitySession.read_date).all())
    rows = []
    for s in sessions:
        rds = db.query(UtilityReading).filter(UtilityReading.session_id == s.id, UtilityReading.meter_id.in_(ids)).all()
        rows.append({"session_id": s.id, "date": s.read_date.isoformat(), "is_month_end": s.is_month_end,
                     "status": s.status, "cells": {str(r.meter_id): _cell(r) for r in rds}})
    # 起算列＝上月最後一筆（同類別）
    start = None
    prev = S.month_end_session(db, S.prev_period(period), task)
    if prev is not None:
        rds = db.query(UtilityReading).filter(UtilityReading.session_id == prev.id, UtilityReading.meter_id.in_(ids)).all()
        start = {"date": prev.read_date.isoformat(), "cells": {str(r.meter_id): _cell(r) for r in rds}}
    usage: dict[str, Optional[float]] = {}
    for m in meters:
        st = start["cells"].get(str(m.id), {}).get("cumulative") if start else None
        last = next((r["cells"][str(m.id)]["cumulative"] for r in reversed(rows)
                     if str(m.id) in r["cells"] and r["cells"][str(m.id)]["cumulative"] is not None), None)
        usage[str(m.id)] = None if st is None or last is None else round((last - st) * float(S.f(m.multiplier) or 1), 4)
    names = S.tenant_name_map(db, period)   # 專櫃名稱依月份（2026-12-08）
    ld = S.last_day(period)
    have = {r["date"] for r in rows if r["cells"]}   # 空白抄表日不算已抄
    sug = suggested_days(db, period, task)
    today = date.today()
    last_date = next((r["date"] for r in reversed(rows) if r["cells"]), None)
    return {
        "period": period, "task_type": task, "task_label": S.TASK_LABELS.get(task, task), "closed": is_closed(db, period),
        "meters": [{"id": m.id, "code": m.code, "name": m.name, "kind": m.kind, "side": m.side, "group_key": m.group_key,
                    "floor": m.floor, "brand_name": names.get(m.tenant_code, m.brand_name) if m.tenant_code else m.brand_name,
                    "tenant_code": m.tenant_code, "billing_group": m.billing_group,
                    "multiplier": S.f(m.multiplier) or 1.0, "decimals": m.decimals, "max_reading": S.f(m.max_reading),
                    "excel_ref": m.excel_ref} for m in meters],
        "start": start, "rows": rows, "usage": usage,
        "suggested": [{"date": d.isoformat(), "done": d.isoformat() in have, "due": d <= today} for d in sug],
        "last_day": ld.isoformat(), "last_date": last_date,
        "month_end_missing": last_date is not None and last_date != ld.isoformat() and today > ld,
    }


# ── 存月表 ───────────────────────────────────────────────────────────────────
def _get_or_create_session(db: Session, task: str, d: date) -> UtilitySession:
    s = db.query(UtilitySession).filter(UtilitySession.task_type == task, UtilitySession.read_date == d).first()
    if s is None:
        s = UtilitySession(task_type=task, read_date=d, period=d.strftime("%Y-%m"), is_month_end=False, status="submitted")
        db.add(s)
        db.flush()
    return s


def _parse_date(v: str) -> date:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ValueError(f"日期格式錯誤：{v}")


def save_matrix(db: Session, period: str, task: str, rows: list[dict], moves: list[dict], deletes: list[str],
                user: Optional[str], source_ref: str = "Portal 輸入", allow_dates_outside: Optional[set[date]] = None) -> dict[str, int]:
    """rows：[{date, keep, cells:{meter_id: {face, rollover, unreadable_reason, note} 或 null（清除）}}]
    keep=True：新增的抄表日，沒有任何讀數也要保留（2026-12-28）。"""
    if task not in TASKS:
        raise ValueError(f"不認得的抄表類別：{task}")
    allowed = {m.id: m for m in route_meters(db, task, period)}
    params = S.get_params(db, period)
    touched_periods = {period}
    stat = {"set": 0, "cleared": 0, "moved": 0, "deleted": 0, "blank": 0}
    earliest: Optional[date] = None   # 移動／刪除／清除的最早日期，之後的累計鏈需重算

    def touch(d: date):
        nonlocal earliest
        earliest = d if earliest is None or d < earliest else earliest

    def check(d: date):
        # 2026-12-14：允許未來日期（Samuel 決定，2027-01 可先登打）；原「是未來日期」檢查已移除
        p = d.strftime("%Y-%m")
        if p != period and not (allow_dates_outside and d in allow_dates_outside):
            raise ValueError(f"{d} 不在 {period}")
        if is_closed(db, p):
            raise ValueError(f"{p} 已月結，需先解鎖")
        touched_periods.add(p)

    for mv in moves or []:
        a, b = _parse_date(mv["from"]), _parse_date(mv["to"])
        check(a); check(b)
        s = db.query(UtilitySession).filter(UtilitySession.task_type == task, UtilitySession.read_date == a).first()
        if s is None or a == b:
            continue
        if db.query(UtilitySession).filter(UtilitySession.task_type == task, UtilitySession.read_date == b).first():
            raise ValueError(f"{b} 已有抄表資料，不能把 {a} 改成這一天")
        S.audit(db, "session", f"{task}@{a}", "read_date", a.isoformat(), b.isoformat(), None, user)
        s.read_date, s.period = b, b.strftime("%Y-%m")
        touch(a); touch(b)
        stat["moved"] += 1
    for ds in deletes or []:
        d = _parse_date(ds)
        check(d)
        s = db.query(UtilitySession).filter(UtilitySession.task_type == task, UtilitySession.read_date == d).first()
        if s is None:
            continue
        for rd in db.query(UtilityReading).filter(UtilityReading.session_id == s.id).all():
            S.audit(db, "reading", rd.id, "face_value", S.f(rd.face_value), None, f"刪除抄表日 {d}", user)
            db.delete(rd)
        db.delete(s)
        touch(d)
        stat["deleted"] += 1
    db.flush()
    for row in sorted(rows or [], key=lambda r: r["date"]):
        d = _parse_date(row["date"])
        check(d)
        sess = _get_or_create_session(db, task, d)
        # 同一天已被歸在別的期別：寫進去畫面上看不到，直接擋下（2026-12-28）
        if d.strftime("%Y-%m") == period and sess.period != period:
            raise ValueError(f"{d} 的資料目前被歸在 {sess.period} 期，存了在 {period} 看不到。請先執行 scripts/utility_fix_prev_dec_sessions.py")
        for mid, v in (row.get("cells") or {}).items():
            mt = allowed.get(int(mid))
            if mt is None:
                raise ValueError(f"電錶 {mid} 不屬於「{S.TASK_LABELS.get(task, task)}」")
            if v is None or (v.get("face") is None and not v.get("unreadable_reason")):
                rd = db.query(UtilityReading).filter(UtilityReading.session_id == sess.id, UtilityReading.meter_id == mt.id).first()
                if rd is not None:
                    S.audit(db, "reading", rd.id, "face_value", S.f(rd.face_value), None, "清除", user)
                    db.delete(rd)
                    touch(d)
                    stat["cleared"] += 1
                continue
            face = v.get("face")
            if face is not None and float(face) < 0:
                raise ValueError(f"{mt.code} {d}：讀數不可為負數")
            src = v.get("source_ref") or source_ref
            S.apply_reading(db, mt, sess, None if face is None else float(face), rollover=bool(v.get("rollover")),
                            unreadable_reason=v.get("unreadable_reason") or None, note=v.get("note") or None,
                            user=user, source_ref=src, params=params)
            stat["set"] += 1
        db.flush()
        if _has_value(db, sess.id):
            if sess.notes == S.KEEP_BLANK:
                sess.notes = None
        elif row.get("keep"):
            sess.notes = S.KEEP_BLANK
            stat["blank"] += 1
    db.flush()
    if earliest is not None:
        for mt in allowed.values():
            S.rechain_meter(db, mt, task, earliest)
    for p in touched_periods:
        prune_empty(db, p)
        for t in TASKS:
            refresh_month_end(db, p, t)
        S.revalidate_readings(db, p)
    S.revalidate_readings(db, S.next_period(period))   # 下個月第一筆的驗證依賴本月最後一筆
    return stat


# ── 匯入抄錶 Sheet ───────────────────────────────────────────────────────────
def _as_date(v: Any, period: str) -> Optional[date]:
    """A 欄：整數日（本月）、datetime、或 '2026/6/30' 字串。"""
    y, m = int(period[:4]), int(period[5:])
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= int(v) <= 31 and float(v) == int(v):
        try:
            return date(y, m, int(v))
        except ValueError:
            return None
    if isinstance(v, str):
        mm = re.match(r"^\s*(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})\s*$", v)
        if mm:
            return date(int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))
    return None


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def parse_sheet(ws, period: str, code_to_meter: dict[str, UtilityMeter], water: bool) -> dict[str, Any]:
    """讀一張抄錶表：找錶號列 → 起算列（上月最後一天）→ 日期列 → Total／小計列（取日用量欄合計）。"""
    header_row, colmap = None, {}
    for r in range(1, 40):
        cols = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str):
                code = SHEET_CODE_ALIAS.get(v.strip(), v.strip())
                if code in code_to_meter:
                    cols[get_column_letter(c)] = code
        if len(cols) >= 3:
            header_row, colmap = r, cols
            break
    if header_row is None:
        raise ValueError(f"「{ws.title}」找不到錶號列（例如 MOF、AH-R21）")
    if water:
        colmap.update({k: v for k, v in WATER_COLS.items() if v in code_to_meter})
    start, rows, totals = None, [], {}
    for r in range(header_row + 1, ws.max_row + 1):
        a = ws.cell(r, 1).value
        c3 = ws.cell(r, 3).value
        if (isinstance(a, str) and a.strip().lower() == "total") or (isinstance(c3, str) and c3.strip() == "小計"):
            for col, code in colmap.items():
                totals[code] = _num(ws.cell(r, column_index_from_string(col) + 1).value)
            break
        d = _as_date(a, period)
        if d is None:
            continue
        vals = {}
        for col, code in colmap.items():
            v = _num(ws[f"{col}{r}"].value)
            if v is not None:
                vals[code] = (v, f"{col}{r}")
        if not vals:
            continue
        entry = {"date": d, "row": r, "values": vals}
        if d.strftime("%Y-%m") != period:
            if start is None and not rows:
                start = entry
            continue
        rows.append(entry)
    return {"sheet": ws.title, "header_row": header_row, "columns": colmap, "start": start, "rows": rows, "totals": totals}


def import_preview(db: Session, content: bytes, filename: str, period: str, sheet: Optional[str] = None) -> dict[str, Any]:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=False)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"無法讀取 Excel：{e}")
    ym = period.replace("-", "")
    cands = [s for s in wb.sheetnames if "抄錶" in s or "抄表" in s]
    if sheet is None:
        y, m = period.split("-")
        pref = [s for s in cands if ym in s or f"{y}0{m}" in s or f"{y}{int(m):02d}" in s]
        sheet = (pref or cands or [None])[0]
    if sheet is None or sheet not in wb.sheetnames:
        raise ValueError("檔案中找不到抄錶 Sheet（名稱含「抄錶」）")
    meters = route_meters(db, "building")
    by_code = {m.code: m for m in meters}
    main = parse_sheet(wb[sheet], period, {c: m for c, m in by_code.items() if m.kind in ("power", "water")}, water=True)
    parts = [main]
    if "空調箱電表" in wb.sheetnames:
        try:
            parts.append(parse_sheet(wb["空調箱電表"], period, {c: m for c, m in by_code.items() if m.kind == "ac_box"}, water=False))
        except ValueError:
            pass
    # 與 Portal 現有資料比對
    existing = get_matrix(db, period, "building")
    ex_rows = {r["date"]: r["cells"] for r in existing["rows"]}
    ex_start = existing["start"]
    out_rows: dict[str, dict] = {}
    start_cmp, totals = [], []
    for part in parts:
        for e in part["rows"]:
            key = e["date"].isoformat()
            row = out_rows.setdefault(key, {"date": key, "cells": {}, "new": 0, "overwrite": 0, "same": 0})
            for code, (v, cell) in e["values"].items():
                mt = by_code[code]
                old = ex_rows.get(key, {}).get(str(mt.id), {}).get("face")
                kind = "new" if old is None else ("same" if abs(old - v) < 1e-9 else "overwrite")
                row[kind] += 1
                row["cells"][str(mt.id)] = {"face": v, "old": old, "kind": kind,
                                            "source_ref": f"{filename}｜{part['sheet']}!{cell}"}
        if part["start"]:
            for code, (v, cell) in part["start"]["values"].items():
                mt = by_code[code]
                old = (ex_start or {}).get("cells", {}).get(str(mt.id), {}).get("face") if ex_start else None
                start_cmp.append({"meter_id": mt.id, "code": code, "date": part["start"]["date"].isoformat(), "excel": v,
                                  "portal": old, "portal_date": ex_start["date"] if ex_start else None,
                                  "match": old is not None and abs(old - v) < 1e-9, "source_ref": f"{filename}｜{part['sheet']}!{cell}"})
        # Excel Total 與「Excel 最後一列−起算列」×倍率 的對照（匯入後 Portal 的月用量會等於右邊）
        for code, tot in part["totals"].items():
            mt = by_code[code]
            last = next((e["values"][code][0] for e in reversed(part["rows"]) if code in e["values"]), None)
            st = part["start"]["values"].get(code, (None,))[0] if part["start"] else None
            calc = None if last is None or st is None else round((last - st) * float(S.f(mt.multiplier) or 1), 4)
            totals.append({"meter_id": mt.id, "code": code, "excel_total": tot, "computed": calc,
                           "match": tot is not None and calc is not None and abs(tot - calc) < 0.51})
    rows = sorted(out_rows.values(), key=lambda r: r["date"])
    prev_has = ex_start is not None
    return {
        "filename": filename, "sheet": sheet, "sheets": cands, "acbox_sheet": "空調箱電表" in wb.sheetnames,
        "period": period, "rows": rows, "start": start_cmp, "start_date": (main["start"] or {}).get("date").isoformat() if main["start"] else None,
        "prev_month_has_data": prev_has, "totals": totals,
        "summary": {"dates": len(rows), "new": sum(r["new"] for r in rows), "overwrite": sum(r["overwrite"] for r in rows),
                    "same": sum(r["same"] for r in rows), "total_mismatch": sum(1 for t in totals if not t["match"]),
                    "start_mismatch": sum(1 for s in start_cmp if s["portal"] is not None and not s["match"])},
    }


def import_commit(db: Session, content: bytes, filename: str, period: str, sheet: Optional[str], include_start: bool,
                  user: Optional[str]) -> dict[str, Any]:
    pv = import_preview(db, content, filename, period, sheet)
    rows = [{"date": r["date"], "cells": {mid: {"face": c["face"], "source_ref": c["source_ref"]}
                                          for mid, c in r["cells"].items() if c["kind"] != "same"}} for r in pv["rows"]]
    outside: set[date] = set()
    if include_start and pv["start"]:
        sd = pv["start"][0]["date"]
        outside.add(date.fromisoformat(sd))
        rows.insert(0, {"date": sd, "cells": {str(s["meter_id"]): {"face": s["excel"], "source_ref": s["source_ref"]}
                                              for s in pv["start"] if not s["match"]}})
    rows = [r for r in rows if r["cells"]]
    stat = save_matrix(db, period, "building", rows, [], [], user, allow_dates_outside=outside)
    return {"ok": True, **stat, "preview": pv["summary"]}
