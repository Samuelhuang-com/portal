"""電表請款（水電管理 → 月結與請款 → 電表請款）— 整年 12 個月，依 2026年電表 的列結構計算。

規則（2026-12-19 Samuel 決定）：
- 列對應：services/utility_meter_billing_map.json（由 Excel 列與 Portal 電錶比對產生）。
- 夏季／非夏季：依月份整月切換，4～10 月用夏季單價，其餘用非夏季單價；同店的兩列只有當月生效的那一列計算。
- 單價：優先 utility_tenant_prices（依生效月份），沒有版本時用電錶主檔的 price_summer／price_nonsummer。
- 用量：本月月底累計讀數 − 上月月底累計讀數，乘電錶倍率（與 meter_usage 相同）。
- 收費：ROUND(單價 × 收費度數, 0)（Excel 公式皆為此式）。
- 不扣除（3-01 驢子），3-02N／3-06／3-06A 一律以 Portal 為準。
- 快閃櫃、餐車、飯店空調仍手填，不在此計算。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.utility import UtilityMeter
from app.services import utility_calc_service as calc
from app.services import utility_service as S

MAP_PATH = Path(__file__).with_name("utility_meter_billing_map.json")
SUMMER_MONTHS = frozenset(range(4, 11))  # 4～10 月為夏季（整月切換）
INCLUDED_STATUS = ("matched", "ambiguous")


def _load_map() -> list[dict[str, Any]]:
    rows = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    return [r for r in rows if r.get("status") in INCLUDED_STATUS and (r.get("mgl") or r.get("mel"))]


def _season_of(month: int) -> str:
    return "夏季" if month in SUMMER_MONTHS else "非夏季"


def _row_active(row: dict[str, Any], month: int) -> bool:
    return row["season"] == "單列" or row["season"] == _season_of(month)


def _meter_ids(row: dict[str, Any]) -> list[int]:
    return [x["id"] for x in (row.get("mgl"), row.get("mel")) if x]


def build_year(db: Session, year: int = 2026) -> dict[str, Any]:
    rows = _load_map()
    meters = {m.id: m for m in db.query(UtilityMeter).filter(UtilityMeter.id.in_(
        {i for r in rows for i in _meter_ids(r)})).all()}
    # 2025-12 為 1 月用量的基準；之後逐月取月底累計讀數
    periods = [f"{year - 1}-12"] + [f"{year}-{m:02d}" for m in range(1, 13)]
    readings: dict[str, dict[int, Any]] = {}
    prices: dict[str, dict[str, tuple[Optional[float], Optional[float]]]] = {}
    for p in periods:
        prices[p] = S.tenant_price_map(db, p)
        sess_by_route: dict[str, Any] = {}
        readings[p] = {}
        for mid, mt in meters.items():
            if mt.route not in sess_by_route:
                sess_by_route[mt.route] = S.month_end_session(db, p, mt.route)
            rd = S._readings_by_meter(db, sess_by_route[mt.route]).get(mid)
            readings[p][mid] = rd.cumulative_value if rd is not None else None

    out_rows = []
    for r in rows:
        months = []
        for m in range(1, 13):
            cur, prv = f"{year}-{m:02d}", periods[m - 1]
            entry: dict[str, Any] = {"month": m, "active": _row_active(r, m)}
            if not entry["active"]:
                months.append(entry)
                continue
            usage_total: Optional[float] = 0.0
            price: Optional[float] = None
            for key in ("mgl", "mel"):
                ref = r.get(key)
                if not ref:
                    entry[f"reading_{key}"] = None
                    entry[f"usage_{key}"] = None
                    continue
                mt = meters.get(ref["id"])
                cur_v = readings[cur].get(ref["id"])
                prv_v = readings[prv].get(ref["id"])
                entry[f"reading_{key}"] = cur_v
                if cur_v is None or prv_v is None or mt is None:
                    entry[f"usage_{key}"] = None
                    usage_total = None
                elif usage_total is not None:
                    u = (float(cur_v) - float(prv_v)) * float(mt.multiplier or 1)
                    entry[f"usage_{key}"] = u
                    usage_total += u
                else:
                    entry[f"usage_{key}"] = (float(cur_v) - float(prv_v)) * float(mt.multiplier or 1)
                if price is None and mt is not None:
                    pair = prices[cur].get(mt.code)
                    summer, nonsummer = pair if pair else (mt.price_summer, mt.price_nonsummer)
                    price = float(summer if m in SUMMER_MONTHS else nonsummer) if (
                        (summer if m in SUMMER_MONTHS else nonsummer) is not None) else None
            entry["price"] = price
            entry["units"] = usage_total
            entry["fee"] = (calc.xround(price * usage_total, 0)
                            if price is not None and usage_total is not None else None)
            months.append(entry)
        out_rows.append({
            "excel_row": r["excel_row"], "label": r["label"], "season": r["season"],
            "billing_group": r.get("billing_group"), "status": r["status"], "note": r.get("note", ""),
            "months": months,
        })

    return {
        "year": year,
        "rows": out_rows,
        "totals": {
            f"{year}-{m:02d}": {
                "fee": calc.xround(sum((row["months"][m - 1].get("fee") or 0) for row in out_rows), 0),
                "units": sum((row["months"][m - 1].get("units") or 0) for row in out_rows),
            }
            for m in range(1, 13)
        },
    }
