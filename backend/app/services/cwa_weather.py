"""中央氣象署臺北今日天氣摘要（表頭用）。

來源：https://www.cwa.gov.tw/Data/js/TableData_36hr_County_C.js 的 '63'（臺北市）36 小時預報。
只取數字欄位（溫度、天氣 icon 代碼、降雨機率、時段結束時間）；天氣文字在該檔為亂碼，不使用。
結果快取 30 分鐘，避免每次開頁都打氣象署。
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from app.core.config import settings

FORECAST_URL = "https://www.cwa.gov.tw/Data/js/TableData_36hr_County_C.js"
TAIPEI_ID = "63"
TPE = ZoneInfo("Asia/Taipei")
CACHE_TTL = 1800

_cache: dict = {"at": 0.0, "data": None}
_obs_cache: dict = {"at": 0.0, "data": None}
_week_cache: dict = {"at": 0.0, "data": None}

OBS_URL = "https://opendata.cwa.gov.tw/api/v1/rest/datastore/O-A0003-001"   # 現在天氣觀測報告
OBS_STATION_ID = "466920"                                                     # 臺北測站
OBS_TTL = 3600   # 實測每小時更新一次
WEEK_URL = "https://www.cwa.gov.tw/Data/js/week/ChartData_Week_County_C.js"
WEEKDAYS = "一二三四五六日"


def _parse_item(line: str, year: int) -> dict | None:
    rng = re.search(r"'TimeRange':'([^']+)'", line)
    lo = re.search(r"'Temp':\{'C':\{'L':'(-?\d+)','H':'(-?\d+)'", line)
    pop = re.search(r"'PoP':'(\d+)'", line)
    icon = re.search(r"'Wx_Icon':'(\d+)'", line)
    if not (rng and lo and pop and icon):
        return None
    end = rng.group(1).split(" ~ ")[1]          # 例 "12/12-06:00"
    md, hm = end.split("-")
    mo, d = md.split("/")
    hh, mm = hm.split(":")
    end_dt = datetime(year, int(mo), int(d), int(hh), int(mm), tzinfo=TPE)
    return {"range": rng.group(1), "end": end_dt, "low": int(lo.group(1)), "high": int(lo.group(2)),
            "pop": int(pop.group(1)), "icon": int(icon.group(1))}


def parse_taipei_periods(js: str, year: int) -> tuple[str, list[dict]]:
    issued = re.search(r"IssuedTime_36hr\s*=\s*'([^']+)'", js)
    block = re.search(r"'63'\s*:\s*\[(.*?)\]", js, re.S)
    if not block:
        raise ValueError("預報檔找不到臺北市（63）資料")
    items = [_parse_item(l, year) for l in block.group(1).splitlines() if "'TimeRange'" in l]
    return (issued.group(1) if issued else ""), [i for i in items if i]


def _load_periods(now: datetime) -> tuple[str, list[dict]]:
    if _cache["data"] is not None and time.time() - _cache["at"] < CACHE_TTL:
        return _cache["data"]
    r = httpx.get(FORECAST_URL, timeout=20, follow_redirects=True)
    r.raise_for_status()
    data = parse_taipei_periods(r.content.decode("utf-8", errors="replace"), now.year)
    _cache.update(at=time.time(), data=data)
    return data


def taipei_today_summary(now: datetime | None = None) -> dict:
    """今天（含今晚）尚未結束的時段：溫度範圍、天氣 icon、最高降雨機率。"""
    now = now or datetime.now(TPE)
    issued, periods = _load_periods(now)
    upcoming = [p for p in periods if p["end"] > now][:2]   # 白天、夜間
    if not upcoming:
        return {"available": False, "issued": issued}
    try:
        observed = fetch_taipei_observation(now)
    except Exception:  # 實測資料失敗不影響預報
        observed = None
    try:
        daily = _load_week(now)
    except Exception:  # 一週預報失敗時表頭不顯示 5 天
        daily = []
    return {
        "available": True,
        "issued": issued,
        "observed": observed,
        "daily": daily,
        "low": min(p["low"] for p in upcoming),
        "high": max(p["high"] for p in upcoming),
        "icon": upcoming[0]["icon"],
        "pop": max(p["pop"] for p in upcoming),
        "period": upcoming[0]["range"],
    }


def parse_taipei_observation(payload: dict) -> dict | None:
    """O-A0003-001 JSON：records.Station[]，取臺北測站的 AirTemperature（℃）與 ObsTime.DateTime。缺測（≤ -90）回傳 None。"""
    stations = (payload.get("records") or {}).get("Station") or []
    for st in stations:
        if str(st.get("StationId")) == OBS_STATION_ID or st.get("StationName") == "臺北":
            try:
                temp = float((st.get("WeatherElement") or {}).get("AirTemperature"))
            except (TypeError, ValueError):
                return None
            if temp <= -90:
                return None
            return {"temp": temp, "observed_at": (st.get("ObsTime") or {}).get("DateTime")}
    return None


def fetch_taipei_observation(now: datetime) -> dict | None:
    if not settings.CWA_API_KEY:
        return None
    if _obs_cache["data"] is not None and time.time() - _obs_cache["at"] < OBS_TTL:
        return _obs_cache["data"]
    r = httpx.get(OBS_URL, params={"Authorization": settings.CWA_API_KEY, "StationId": OBS_STATION_ID, "format": "JSON"},
                  timeout=20, follow_redirects=True)
    r.raise_for_status()
    data = parse_taipei_observation(r.json())
    _obs_cache.update(at=time.time(), data=data)
    return data


def _nums(seg: str) -> list:
    return [None if t.strip() in ("null", "") else int(t) for t in seg.split(",")]


def parse_taipei_week(js: str, year: int) -> list[dict]:
    """一週預報（ChartData_Week_County_C.js）：14 格＝7 天 × 白天／夜間。
    白天最高在偶數格 H[2d]，夜間最低在奇數格 L[2d+1]，白天天氣 icon 為 Wx[2d][0]。取前 5 天。"""
    dates = re.findall(r"'(\d{2})/(\d{2})<br>", js.split("var TempArray_Week")[0])
    m = re.search(r"'63'\s*:\s*\{(.*?)'65'\s*:", js, re.S) or re.search(r"'63'\s*:\s*\{(.*)", js, re.S)
    if not m:
        raise ValueError("一週預報檔找不到臺北市（63）")
    seg = m.group(1)
    hs = re.search(r"'H':\[([^\]]*)\]", seg)
    ls = re.search(r"'L':\[([^\]]*)\]", seg)
    icons = re.findall(r"\['(\d+)','", seg.split("'Wx'")[1]) if "'Wx'" in seg else []
    if not hs or not ls:
        raise ValueError("一週預報格式不符")
    H, L = _nums(hs.group(1)), _nums(ls.group(1))
    labels = re.findall(r"'(\d{2})/(\d{2})<br>", js)
    out = []
    for d in range(5):
        if 2 * d + 1 >= len(H) or d >= len(labels) // 2:
            break
        mo, dd = int(labels[2 * d][0]), int(labels[2 * d][1])
        wd = datetime(year, mo, dd).weekday()
        out.append({
            "date": f"{mo:02d}/{dd:02d}",
            "weekday": WEEKDAYS[wd],
            "high": H[2 * d],
            "low": L[2 * d + 1],
            "icon": int(icons[2 * d]) if 2 * d < len(icons) else None,
        })
    return out


def _load_week(now: datetime) -> list[dict]:
    if _week_cache["data"] is not None and time.time() - _week_cache["at"] < CACHE_TTL:
        return _week_cache["data"]
    r = httpx.get(WEEK_URL, timeout=20, follow_redirects=True)
    r.raise_for_status()
    data = parse_taipei_week(r.content.decode("utf-8", errors="replace"), now.year)
    _week_cache.update(at=time.time(), data=data)
    return data
