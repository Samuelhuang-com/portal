"""充電椿（源點 CPMS）每日用電量：解析 CSV、比對差異、寫入 utility_ev_daily。

供兩處共用：
- scripts/utility_import_ev_csv.py（命令列匯入）
- routers/utility.py 的 /ev/cpms/preview、/ev/cpms/apply（設定頁「同步充電樁」TAB）
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models import utility as M
from app.services import utility_service as S

class EvClosedError(Exception):
    """指定期間已月結鎖定；路由層轉成 HTTP 409，排程層記錄為錯誤。"""


DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S")


def decode_csv_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp950"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("無法辨識 CSV 編碼（預期 UTF-8 或 Big5/cp950）")


def parse_date(s: str) -> Optional[date]:
    s = (s or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def parse_csv_text(text: str) -> tuple[dict[date, float], list[str]]:
    """回傳 ({日期: kWh}, 略過列的說明)。表頭需含日期欄（Period/日期）與能量欄（能量／千瓦時）。"""
    reader = csv.reader(io.StringIO(text))
    cols = [h.strip() for h in next(reader)]

    def find(*keys):
        for i, h in enumerate(cols):
            if any(k in h for k in keys):
                return i
        return None

    di = find("Period", "period", "日期", "Date")
    vi = find("能量", "千瓦時", "kWh", "kwh")
    if di is None or vi is None:
        raise ValueError(f"找不到日期或能量欄位，表頭為 {cols}")
    daily: dict[date, float] = {}
    skipped: list[str] = []
    for ln, row in enumerate(reader, start=2):
        if not row or all(not c.strip() for c in row):
            continue
        d = parse_date(row[di]) if di < len(row) else None
        raw = row[vi].replace(",", "").strip() if vi < len(row) else ""
        if d is None or raw == "":
            skipped.append(f"第 {ln} 行：{row[di] if di < len(row) else ''}")
            continue
        try:
            v = round(float(raw), 3)
        except ValueError:
            skipped.append(f"第 {ln} 行：能量值 {raw}")
            continue
        if d in daily:
            raise ValueError(f"CSV 有重複日期 {d}（第 {ln} 行）")
        daily[d] = v
    return daily, skipped


def derive_period(days, want: Optional[str] = None) -> str:
    months = {d.strftime("%Y-%m") for d in days}
    if len(months) != 1:
        raise ValueError(f"資料跨越多個月份：{sorted(months)}，請拆成單月")
    p = months.pop()
    if want and want != p:
        raise ValueError(f"指定期間 {want} 與資料月份 {p} 不符")
    return p


def build_plan(db: Session, period: str, daily: dict[date, float]) -> dict:
    existing = {r.day: r for r in db.query(M.UtilityEvDaily).filter(M.UtilityEvDaily.period == period)}
    rows = []
    for d in sorted(set(existing) | set(daily)):
        old = round(float(existing[d].kwh), 3) if d in existing else None
        new = daily.get(d)
        if new is None:
            act = "保留（來源無此日）"
        elif old is None:
            act = "新增"
        elif abs(old - new) > 1e-9:
            act = "變更"
        else:
            act = "不變"
        rows.append({"day": d.isoformat(), "old": old, "new": new, "action": act})
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["action"]] += 1
    return {
        "period": period,
        "rows": rows,
        "counts": dict(counts),
        "old_total": round(sum(float(r.kwh) for r in existing.values()), 3),
        "new_total": round(sum(daily.values()), 3),
        "days_in_source": len(daily),
    }


def is_closed(db: Session, period: str) -> bool:
    c = db.query(M.UtilityClose).filter(M.UtilityClose.period == period).first()
    return bool(c and c.status == "closed")


def apply_daily(db: Session, period: str, daily: dict[date, float], source: str, user: str) -> int:
    """只寫入新增與變更的日期；回傳寫入筆數。不自行 commit，由呼叫端決定。"""
    if is_closed(db, period):
        raise EvClosedError(f"{period} 已月結鎖定，無法寫入（需先由月結權限人員解鎖）")
    existing = {r.day: r for r in db.query(M.UtilityEvDaily).filter(M.UtilityEvDaily.period == period)}
    n = 0
    for d, new in sorted(daily.items()):
        row = existing.get(d)
        old = round(float(row.kwh), 3) if row is not None else None
        if old is not None and abs(old - new) <= 1e-9:
            continue
        if row is None:
            row = M.UtilityEvDaily(day=d, period=period)
            db.add(row)
        row.kwh = new
        row.source_ref = source
        S.audit(db, "ev", d.isoformat(), "kwh", old, new, "CPMS 同步", user)
        n += 1
    db.commit()
    return n
