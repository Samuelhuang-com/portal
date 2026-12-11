"""臺北月均溫（中央氣象署月統計）自動抓取。

來源：https://www.cwa.gov.tw/V8/C/C/Statistics/MonthlyData/MOD/{YYYY}_{MM}.html?ID=321
頁面為 HTML 表格片段，「臺北」列的第一個數字即為溫度平均（℃）。
寫入 utility_monthly_inputs（key=avg_temp），來源標示為 CWA，欄位在 Portal 唯讀。
sync_tool 模組「台北月均溫CWA」呼叫 sync_from_cwa()（每日排程，預設抓上個月）；
「營業與其他資料」頁的按鈕則呼叫 sync_period()。
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.utility import UtilityMonthlyInput
from app.services import utility_service as S

logger = logging.getLogger(__name__)

URL_TMPL = "https://www.cwa.gov.tw/V8/C/C/Statistics/MonthlyData/MOD/{y}_{m:02d}.html"
ID_PARAM = 321
STATION = "臺北"
KEY = "avg_temp"
SOURCE = "CWA 氣象署月統計（自動抓取）"


def previous_month() -> str:
    today = datetime.now(ZoneInfo("Asia/Taipei")).date()
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def parse_taipei_avg_temp(html: str) -> float:
    """從月統計表片段取出「臺北」列的平均溫度。找不到時丟出 ValueError。"""
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    m = re.search(rf"{STATION} (-?\d+(?:\.\d+)?)", text)
    if not m:
        raise ValueError(f"找不到「{STATION}」列的平均溫度")
    return float(m.group(1))


def fetch_taipei_avg_temp(period: str) -> float:
    y, m = period.split("-")
    r = httpx.get(URL_TMPL.format(y=int(y), m=int(m)), params={"ID": ID_PARAM}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return parse_taipei_avg_temp(r.content.decode("utf-8", errors="replace"))


def sync_period(db: Session, period: str, user: str = "CWA 自動抓取") -> float:
    """抓取指定月份並寫入 avg_temp；回傳溫度。呼叫端負責結算鎖與錯誤轉換。"""
    value = fetch_taipei_avg_temp(period)
    r = db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period, UtilityMonthlyInput.key == KEY).first()
    if r is None:
        r = UtilityMonthlyInput(period=period, key=KEY)
        db.add(r)
    old = S.f(r.value_num)
    if old != value:
        S.audit(db, "input", period, KEY, old, value, "CWA 自動抓取", user)
    r.value_num, r.source_ref, r.updated_by = value, SOURCE, user
    db.commit()
    return value


def _run_blocking(period: str | None = None) -> dict:
    period = period or previous_month()
    db = SessionLocal()
    try:
        value = sync_period(db, period, user="sync_tool")
    finally:
        db.close()
    logger.info("[CWA Temp Sync] %s 臺北月均溫 %s ℃", period, value)
    return {"period": period, "fetched": 1, "upserted": 1, "errors": []}


async def sync_from_cwa() -> dict:
    try:
        return await asyncio.to_thread(_run_blocking)
    except Exception as exc:
        logger.error("[CWA Temp Sync] 失敗：%s", exc)
        return {"fetched": 0, "upserted": 0, "errors": [str(exc)]}
