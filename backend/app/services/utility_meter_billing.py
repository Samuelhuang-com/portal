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
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.utility import UtilityMeter, UtilityReading, UtilitySession
from app.services import utility_calc_service as calc
from app.services import utility_service as S

MAP_PATH = Path(__file__).with_name("utility_meter_billing_map.json")
SUMMER_MONTHS = frozenset(range(4, 11))  # 4～10 月為夏季（整月切換）
INCLUDED_STATUS = ("matched", "ambiguous")


def _month_end(period: str) -> date:
    y, m = int(period[:4]), int(period[5:7])
    nxt = date(y + (m // 12), m % 12 + 1, 1)
    return nxt - timedelta(days=1)


def _cum_at(db: Session, mt: UtilityMeter, end: date) -> Optional[tuple[float, date]]:
    """電錶在 end 當日或之前最近一筆有效累計讀數（與 kind 同類的抄表場次：tenant_power／tenant_water）。"""
    row = (db.query(UtilityReading.cumulative_value, UtilitySession.read_date)
           .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
           .filter(UtilityReading.meter_id == mt.id,
                   UtilityReading.cumulative_value.isnot(None),
                   UtilitySession.read_date <= end,
                   UtilitySession.task_type == mt.kind)
           .order_by(UtilitySession.read_date.desc(), UtilityReading.id.desc())
           .first())
    if row is None:
        return None
    return (float(row[0]), row[1])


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
    # 2025-12 為 1 月用量的基準；每支電錶取「月底當日或之前最近一筆」累計讀數（Portal 讀數不是每月都有）
    periods = [f"{year - 1}-12"] + [f"{year}-{m:02d}" for m in range(1, 13)]
    ends = {p: _month_end(p) for p in periods}
    cum: dict[str, dict[int, Optional[tuple[float, date]]]] = {}
    prices: dict[str, dict[str, tuple[Optional[float], Optional[float]]]] = {}
    for p in periods:
        prices[p] = S.tenant_price_map(db, p)
        cum[p] = {mid: _cum_at(db, mt, ends[p]) for mid, mt in meters.items()}

    out_rows = []
    for r in rows:
        months = []
        for m in range(1, 13):
            cur, prv = f"{year}-{m:02d}", periods[m - 1]
            entry: dict[str, Any] = {"month": m, "active": _row_active(r, m)}
            if not entry["active"]:
                months.append(entry)
                continue
            usage_total: float = 0.0
            price: Optional[float] = None
            for key in ("mgl", "mel"):
                ref = r.get(key)
                if not ref:
                    entry[f"reading_{key}"] = None
                    entry[f"usage_{key}"] = None
                    continue
                mt = meters.get(ref["id"])
                c_now = cum[cur].get(ref["id"])
                c_prev = cum[prv].get(ref["id"])
                entry[f"reading_{key}"] = c_now[0] if c_now else None
                # 本月沒有新讀數（取到的仍是上月那一筆，或資料缺漏）就補 0；下一個有讀數的月份會把缺的月份一起算進去
                if c_now is None or c_prev is None or mt is None or c_now[1] <= c_prev[1]:
                    entry[f"usage_{key}"] = 0.0
                else:
                    u = (c_now[0] - c_prev[0]) * float(mt.multiplier or 1)
                    entry[f"usage_{key}"] = u
                    usage_total += u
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
        base = {}
        for key in ("mgl", "mel"):
            ref = r.get(key)
            c0 = cum[periods[0]].get(ref["id"]) if ref else None
            base[f"baseline_{key}"] = c0[0] if c0 else None
        out_rows.append({
            "excel_row": r["excel_row"], "label": r["label"], "season": r["season"], **base,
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


# ── Excel 匯出（版型：202610 的「2026年電表」；數值全部來自 Portal）──────────────────────
# 模板只用來排版（表頭、欄位、格式、列標籤）。模板裡的舊數值與公式全部清空，不匯入任何 Excel 數字。
# 模板的舊數值只用來和 Portal 做差異比對，比對結果列在「說明」頁，差異格標紅。
TEMPLATE_PATH = Path(__file__).with_name("utility_meter_billing_template.xlsx")
SHEET_NAME = "2026年電表"
FLAG_FILL_NAME = "FFF4CCCC"


def export_xlsx(db: Session, year: int = 2026) -> bytes:
    import io
    from openpyxl import load_workbook
    from openpyxl.cell.cell import MergedCell
    from openpyxl.styles import Font, PatternFill

    data = build_year(db, year)
    wb = load_workbook(TEMPLATE_PATH)
    ref = load_workbook(TEMPLATE_PATH, data_only=True)[SHEET_NAME]
    for name in list(wb.sheetnames):
        if name != SHEET_NAME:
            del wb[name]
    ws = wb[SHEET_NAME]
    flag = PatternFill("solid", fgColor=FLAG_FILL_NAME)
    bold = Font(bold=True)

    # 數值區（第 3 列以下）的合併儲存格先解除合併，才能寫入各格；表頭列 1–2 的合併保留
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row >= 3:
            ws.unmerge_cells(str(rng))

    # 清空數值與公式（表頭列 1–2、A/B 列標籤保留）
    for row in ws.iter_rows(min_row=3, max_row=ws.max_row, min_col=3, max_col=ws.max_column):
        for c in row:
            if not isinstance(c, MergedCell):
                c.value = None

    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    diffs: list[str] = []
    missing = 0
    sums: dict[int, dict[str, float]] = {}
    for r in data["rows"]:
        er = r["excel_row"]
        for b in [0] + list(range(1, 13)):
            c0 = 3 + 7 * b
            if b == 0:
                for j, key in enumerate(("baseline_mgl", "baseline_mel")):
                    v = r.get(key)
                    ws.cell(er, c0 + j, v)
                    t = ref.cell(er, c0 + j).value
                    if num(t) and num(v) and abs(t - v) > 0.5:
                        diffs.append(f"第{er}列 {r['label']} {year-1}/12 {'MGL' if j == 0 else 'MEL'}：Excel {t:g} ／ Portal {v:g}")
                        ws.cell(er, c0 + j).fill = PatternFill("solid", fgColor=FLAG_FILL_NAME)
                continue
            cell = r["months"][b - 1]
            if not cell.get("active"):
                continue
            vals = [("reading_mgl", "MGL讀數"), ("reading_mel", "MEL讀數"), ("usage_mgl", "MGL用量"),
                    ("usage_mel", "MEL用量"), ("price", "單價"), ("units", "收費度數"), ("fee", "收費")]
            for j, (key, lab) in enumerate(vals):
                v = cell.get(key)
                if v is not None:
                    v = round(v, 4) if isinstance(v, float) else v
                ws.cell(er, c0 + j, v)
                if key in ("reading_mgl", "reading_mel", "fee"):
                    t = ref.cell(er, c0 + j).value
                    if num(t) and num(v) and abs(t - v) > 0.5:
                        diffs.append(f"第{er}列 {r['label']} {b}月 {lab}：Excel {t:g} ／ Portal {v:g}")
                        ws.cell(er, c0 + j).fill = flag
                    elif num(t) and v is None:
                        missing += 1
                if key in ("usage_mgl", "usage_mel", "units") and num(v) and (v < 0 or v > 5000):
                    ws.cell(er, c0 + j).fill = flag
                if key == "fee" and num(v) and v < 0:
                    ws.cell(er, c0 + j).fill = flag
            agg = sums.setdefault(b, {"units": 0.0, "fee": 0.0})
            agg["units"] += cell.get("units") or 0.0
            agg["fee"] += cell.get("fee") or 0.0

    # 小計（Excel 第 67 列）與合計（第 78 列）：由 Portal 數值加總
    for er in (67, 78):
        for b, agg in sums.items():
            c0 = 3 + 7 * b
            ws.cell(er, c0 + 5, round(agg["units"], 4)).font = bold
            ws.cell(er, c0 + 6, round(agg["fee"], 2)).font = bold

    note = wb.create_sheet("說明")
    lines = [
        f"電表請款 {year}（由 Portal 產生）",
        "版型：202610專櫃水電費計收表.xlsx 的「2026年電表」排列；數值全部來自 Portal 的讀數與計算。",
        "規則：4～10 月用夏季單價，其餘用非夏季；沒有讀數的月份用量補 0；下一個有讀數的月份會把缺的月份用量一起算進去。",
        "紅底格：負值、單月用量超過 5000 度，或與原檔不同的讀數／收費（請你核對，本檔未修改 Portal 資料）。",
        "快閃櫃、餐車、飯店空調仍為手填，不在此表內計算。",
        f"與原檔不同的格數：{len(diffs)}；原檔有值但 Portal 沒有讀數的格數：{missing}",
        "",
        "差異清單（Excel 原檔 ／ Portal）：",
    ]
    lines += diffs
    for i, line in enumerate(lines, start=1):
        note.cell(i, 1, line)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
