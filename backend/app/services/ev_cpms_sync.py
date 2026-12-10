"""充電椿 CPMS 排程同步（sync_tool 模組「充電樁CPMS」呼叫）。

流程：執行 scripts/utility_fetch_ev_cpms.py 取得「上個月」CSV → 寫到 EV_CPMS_CSV_PATH → 解析並寫入 utility_ev_daily。
寫入與設定頁「同步充電樁」共用 app/services/utility_ev_sync.py。回傳格式與其他同步模組一致：{fetched, upserted, errors}。
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.database import SessionLocal
from app.core.config import settings
from app.services import utility_ev_sync as EVS

logger = logging.getLogger(__name__)
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def previous_month() -> str:
    today = datetime.now(ZoneInfo("Asia/Taipei")).date()
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _run_blocking() -> dict:
    period = previous_month()
    path = settings.EV_CPMS_CSV_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    script = os.path.join(BACKEND_DIR, "scripts", "utility_fetch_ev_cpms.py")
    proc = subprocess.run([sys.executable, script, "--period", period, "--out", path],
                          capture_output=True, text=True, timeout=600, cwd=BACKEND_DIR)
    if proc.returncode != 0:
        last = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError("CPMS 下載失敗：" + (last[-1] if last else "未知錯誤"))
    with open(path, "rb") as f:
        raw = f.read()
    daily, skipped = EVS.parse_csv_text(EVS.decode_csv_bytes(raw))
    EVS.derive_period(daily.keys(), period)
    db = SessionLocal()
    try:
        n = EVS.apply_daily(db, period, daily, f"CPMS 排程 {period}", "sync_tool")
    finally:
        db.close()
    errors = [f"略過 {len(skipped)} 列無法辨識的資料"] if skipped else []
    logger.info("[EV CPMS Sync] %s 來源 %d 天，寫入 %d 筆", period, len(daily), n)
    return {"period": period, "fetched": len(daily), "upserted": n, "errors": errors}


async def sync_from_cpms() -> dict:
    try:
        return await asyncio.to_thread(_run_blocking)
    except Exception as exc:
        logger.error("[EV CPMS Sync] 失敗：%s", exc)
        return {"fetched": 0, "upserted": 0, "errors": [str(exc)]}
