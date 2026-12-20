"""水費請款（水電管理 → 月結與請款 → 水費請款）— 整年 12 個月，依 2026年水費 的櫃位列結構計算。

規則：
- 櫃位對應：WATER_ROWS（Excel 列 ↔ Portal 專櫃水錶 TW:{櫃位}，2026-12-20 由 Portal 水錶主檔比對）。
- 用量：本月期末抄表讀數 − 上月期末抄表讀數，乘水錶倍率（與 utility_service.meter_usage 相同）。
- 單價：utility_service.tenant_water_price_map（期末抄表日取生效日不晚於它的版本）；沒有版本時用水錶主檔單價。
- 收費：ROUND(單價 × 用量, 0)。
- 2-01 與 2-02+03 共用一個計費群組：收費寫在 27 列（同 Excel 公式 ROUND((用量27+用量28)×單價)），28 列不計費。
- 沒有期末抄表場次的月份留空；有場次但該錶沒讀數，用量記 0。
- Portal 無水錶的列（1-14B、3-05）整年留空，但仍匯出整年份（2026-12-20 Samuel 決定）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.utility import UtilityMeter
from app.services import utility_calc_service as calc
from app.services import utility_service as S

TEMPLATE_PATH = Path(__file__).with_name("utility_water_billing_template.xlsx")
SHEET_NAME = "2026年水費"
FLAG_FILL_NAME = "FFF4CCCC"

# 2026年水費：各月「抄錶日（期末讀數）」欄；使用度數＝+1、費用＝+2。index 0＝2025/12 基準。
# 3 月起中間有「實際／補扣」（M、N）兩欄，所以 3 月以後欄位跳開。
READ_COL = {0: 4, 1: 7, 2: 10, 3: 15, 4: 18, 5: 21, 6: 24, 7: 27, 8: 30, 9: 33, 10: 36, 11: 39, 12: 42}

# Excel 列 ↔ Portal 專櫃水錶。tw＝用量來源；no_fee＝此列收費併入他列（同 Excel 公式）；fee_codes＝計費時併入的水錶。
WATER_ROWS: list[dict[str, Any]] = [
    {"excel_row": 4, "label": "1-01 woolloomooloo", "tw": ["TW:1-01"]},
    {"excel_row": 5, "label": "1-02 Froot By Woolloomooloo", "tw": ["TW:1-02"]},
    {"excel_row": 6, "label": "1-03", "tw": ["TW:1-03"]},
    {"excel_row": 7, "label": "1-04", "tw": ["TW:1-04"]},
    {"excel_row": 8, "label": "1-05 SUNBERNO", "tw": ["TW:1-05"]},
    {"excel_row": 9, "label": "1-06 Taipei Wine", "tw": ["TW:1-06"]},
    {"excel_row": 10, "label": "1-07 小倉屋", "tw": ["TW:1-07"]},
    {"excel_row": 11, "label": "1-08 豚豚", "tw": ["TW:1-08"]},
    {"excel_row": 12, "label": "1-09 Bar Salud", "tw": ["TW:1-09"]},
    {"excel_row": 13, "label": "1-10 牪肉舖", "tw": ["TW:1-10"]},
    {"excel_row": 14, "label": "1-12+13 富錦樹", "tw": ["TW:1-12+13"]},
    {"excel_row": 15, "label": "1-14A 小後苑", "tw": ["TW:1-14A"]},
    {"excel_row": 16, "label": "1-A01 YAKKA", "tw": ["TW:1-A01"]},
    {"excel_row": 17, "label": "1-A02 味爵", "tw": ["TW:1-A02"]},
    {"excel_row": 18, "label": "1-A03 POKE Lee", "tw": ["TW:1-A03"]},
    {"excel_row": 19, "label": "1-A04 SAKEMARU", "tw": ["TW:1-A04"]},
    {"excel_row": 20, "label": "1-A05 傻雞", "tw": ["TW:1-A05"]},
    {"excel_row": 21, "label": "1-A06 傻滷", "tw": ["TW:1-A06"]},
    {"excel_row": 22, "label": "1-A07 瞞著爹", "tw": ["TW:1-A07"]},
    {"excel_row": 23, "label": "1-A08 Little Lam", "tw": ["TW:1-A08"]},
    {"excel_row": 24, "label": "1-A09 Goodwell", "tw": ["TW:1-A09"]},
    {"excel_row": 25, "label": "1-14B", "tw": []},                       # Portal 無此水錶
    {"excel_row": 27, "label": "2-01 朧粵", "tw": ["TW:2-01"], "fee_codes": ["TW:2-01", "TW:2-02+03"]},
    {"excel_row": 28, "label": "2-02+03", "tw": ["TW:2-02+03"], "no_fee": True},  # 收費併入 27 列
    {"excel_row": 29, "label": "2-04 燒鳥", "tw": ["TW:2-04"]},
    {"excel_row": 30, "label": "2-05+06 雅室", "tw": ["TW:2-05+06"]},
    {"excel_row": 31, "label": "3-01 驢子", "tw": ["TW:3-01"]},
    {"excel_row": 32, "label": "3-02 九華樓", "tw": ["TW:3-02"]},
    {"excel_row": 33, "label": "3-03 牛琅火鍋", "tw": ["TW:3-03"]},
    {"excel_row": 34, "label": "3-05", "tw": []},                       # Portal 無此水錶
    {"excel_row": 35, "label": "3-06 燒肉牛匠．新", "tw": ["TW:3-06"]},
    {"excel_row": 36, "label": "餐車1 旨燕拉麵", "tw": ["TW:餐車C"]},
    {"excel_row": 37, "label": "餐車2 漢堡世家", "tw": ["TW:餐車B"]},
    {"excel_row": 38, "label": "餐車3 秋吉．秋串燒", "tw": ["TW:餐車A"]},
    {"excel_row": 41, "label": "4F 泰市場（計費週期：每月1日~月底）", "tw": ["TW:4-泰市場水錶"], "thai": True},
]
MAIN_SUBTOTAL_ROW, THAI_SUBTOTAL_ROW, TOTAL_ROW = 39, 42, 43


def _period(year: int, m: int) -> str:
    return f"{year}-{m:02d}"


def _units(a: Optional[float], b: Optional[float], mult: float) -> Optional[float]:
    if a is None or b is None:
        return None
    return (a - b) * mult


def build_year(db: Session, year: int = 2026) -> dict[str, Any]:
    codes = {c for r in WATER_ROWS for c in r["tw"] + r.get("fee_codes", [])}
    meters = {m.code: m for m in db.query(UtilityMeter).filter(
        UtilityMeter.kind == "tenant_water", UtilityMeter.code.in_(codes)).all()}
    periods = [f"{year - 1}-12"] + [_period(year, m) for m in range(1, 13)]
    has_session: dict[str, bool] = {}
    cum: dict[str, dict[str, Optional[float]]] = {}
    prices: dict[str, dict[str, Optional[float]]] = {}
    for p in periods:
        s = S.month_end_session(db, p, "tenant_water")
        has_session[p] = s is not None
        rd = S._readings_by_meter(db, s)
        cum[p] = {code: (S.f(rd[mt.id].cumulative_value) if mt.id in rd and rd[mt.id].cumulative_value is not None else None)
                  for code, mt in meters.items()}
        prices[p] = S.tenant_water_price_map(db, p)

    def unit_of(code: str, idx: int) -> Optional[float]:
        mt = meters.get(code)
        if mt is None:
            return None
        return _units(cum[periods[idx]].get(code), cum[periods[idx - 1]].get(code), float(S.f(mt.multiplier) or 1.0))

    def price_of(code: str, p: str) -> Optional[float]:
        mt = meters.get(code)
        if mt is None:
            return None
        pr = prices[p].get(mt.tenant_code) if mt.tenant_code else None
        return pr if pr is not None else S.f(mt.price_nonsummer)

    out_rows = []
    for r in WATER_ROWS:
        base = cum[periods[0]].get(r["tw"][0]) if r["tw"] else None
        months = []
        for m in range(1, 13):
            p = _period(year, m)
            entry: dict[str, Any] = {"month": m, "active": has_session[p]}
            if not entry["active"]:
                months.append(entry)
                continue
            if not r["tw"]:
                entry.update({"reading": None, "units": None, "price": None, "fee": None})
                months.append(entry)
                continue
            vals = [unit_of(c, m) for c in r["tw"]]
            units = None if all(v is None for v in vals) else sum(v or 0.0 for v in vals)
            entry["reading"] = cum[p].get(r["tw"][0])
            entry["units"] = units
            price = price_of(r["tw"][0], p)
            entry["price"] = price
            if r.get("no_fee") or price is None:
                entry["fee"] = None
            else:
                fee_codes = r.get("fee_codes", r["tw"])
                fee_units = sum(unit_of(c, m) or 0.0 for c in fee_codes)
                entry["fee"] = calc.xround(price * fee_units, 0)
            months.append(entry)
        out_rows.append({
            "excel_row": r["excel_row"], "label": r["label"], "thai": bool(r.get("thai")),
            "status": "matched" if r["tw"] else "missing",
            "baseline": base, "months": months,
        })

    def total(rows: list[dict[str, Any]], idx: int, key: str) -> Optional[float]:
        vals = [row["months"][idx].get(key) for row in rows if row["months"][idx].get("active")]
        if not any(v is not None for v in vals):
            return None
        return sum(v or 0.0 for v in vals)

    main_rows = [x for x in out_rows if not x["thai"]]
    thai_rows = [x for x in out_rows if x["thai"]]
    totals = {}
    for m in range(1, 13):
        p = _period(year, m)
        if not has_session[p]:
            totals[p] = {"units": None, "fee": None}
            continue
        main_u, main_f = total(main_rows, m - 1, "units"), total(main_rows, m - 1, "fee")
        thai_u, thai_f = total(thai_rows, m - 1, "units"), total(thai_rows, m - 1, "fee")
        totals[p] = {
            "units": (main_u or 0.0) + (thai_u or 0.0),
            "fee": calc.xround((main_f or 0.0) + (thai_f or 0.0), 0),
        }
    return {"year": year, "rows": out_rows, "totals": totals}


# ── Excel 匯出（版型：202610 的「2026年水費」；數值全部來自 Portal）──────────────────────
# 模板只用來排版（表頭、欄位、格式、櫃位標籤）。模板裡的舊數值與公式全部清空，不匯入任何 Excel 數字。
# 模板的舊數值只用來和 Portal 做差異比對，結果列在「說明」頁，差異格標紅。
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

    # 數值區（第 3 列以下）的合併儲存格先解除合併；表頭列 1–2 的合併保留
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row >= 3:
            ws.unmerge_cells(str(rng))
    # 清空數值與公式（表頭與 A/B 欄標籤保留）
    for row in ws.iter_rows(min_row=3, max_row=ws.max_row, min_col=3, max_col=ws.max_column):
        for c in row:
            if not isinstance(c, MergedCell):
                c.value = None

    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    diffs: list[str] = []
    missing = 0
    sums: dict[int, dict[int, dict[str, float]]] = {}   # sums[subtotal_row][m][key]

    # 2025/12 基準讀數（D 欄）
    for r in data["rows"]:
        er = r["excel_row"]
        t = ref.cell(er, READ_COL[0]).value
        v = r["baseline"]
        if v is not None:
            ws.cell(er, READ_COL[0], v)
        if num(t) and num(v) and abs(t - v) > 0.5:
            ws.cell(er, READ_COL[0]).fill = flag
            diffs.append(f"第{er}列 {r['label']} 2025/12 抄錶：Excel {t:g} ／ Portal {v:g}")

    for r in data["rows"]:
        er = r["excel_row"]
        sub = THAI_SUBTOTAL_ROW if r["thai"] else MAIN_SUBTOTAL_ROW
        for m in range(1, 13):
            cell = r["months"][m - 1]
            if not cell.get("active"):
                continue
            rc = READ_COL[m]
            for key, col, lab in (("reading", rc, "抄錶"), ("units", rc + 1, "使用度數"), ("fee", rc + 2, "費用")):
                v = cell.get(key)
                if isinstance(v, float):
                    v = round(v, 4)
                ws.cell(er, col, v)
                t = ref.cell(er, col).value
                if key in ("reading", "fee") and num(t):
                    if v is None:
                        missing += 1
                    elif abs(t - v) > 0.5:
                        ws.cell(er, col).fill = flag
                        diffs.append(f"第{er}列 {r['label']} {m}月 {lab}：Excel {t:g} ／ Portal {v:g}")
                if key == "units" and num(v) and v < 0:
                    ws.cell(er, col).fill = flag
                if key == "fee" and num(v) and v < 0:
                    ws.cell(er, col).fill = flag
                if r["status"] == "matched" and key in ("units", "fee") and v is not None:
                    agg = sums.setdefault(sub, {}).setdefault(m, {"units": 0.0, "fee": 0.0})
                    agg[key] += float(v)

    # 小計（39 列：櫃位 4–38；42 列：4F 泰市場）與商場合計（43 列）
    for sub_row in (MAIN_SUBTOTAL_ROW, THAI_SUBTOTAL_ROW):
        for m, agg in sums.get(sub_row, {}).items():
            ws.cell(sub_row, READ_COL[m] + 1, round(agg["units"], 4)).font = bold
            ws.cell(sub_row, READ_COL[m] + 2, round(agg["fee"], 2)).font = bold
    for m in range(1, 13):
        if data["totals"][_period(year, m)]["units"] is None:
            continue
        u = sum(sums.get(s, {}).get(m, {}).get("units", 0.0) for s in (MAIN_SUBTOTAL_ROW, THAI_SUBTOTAL_ROW))
        f_ = sum(sums.get(s, {}).get(m, {}).get("fee", 0.0) for s in (MAIN_SUBTOTAL_ROW, THAI_SUBTOTAL_ROW))
        ws.cell(TOTAL_ROW, READ_COL[m] + 1, round(u, 4)).font = bold
        ws.cell(TOTAL_ROW, READ_COL[m] + 2, round(f_, 2)).font = bold

    note = wb.create_sheet("說明")
    lines = [
        f"水費請款 {year}（由 Portal 產生）",
        "版型：202610專櫃水電費計收表.xlsx 的「2026年水費」排列；數值全部來自 Portal 的水錶期末讀數與單價計算。",
        "規則：用量＝本月期末讀數－上月期末讀數；收費＝ROUND(單價×用量, 0)；2-01 與 2-02+03 合併計費（收費寫在 2-01 列）。",
        "單價：依期末抄表日取 Portal 水費單價版本，沒有版本則用水錶主檔單價。",
        "紅底格：負值，或與原檔不同的讀數／收費（請核對；本檔未修改 Portal 資料）。",
        "沒有期末抄表場次的月份留空；有場次但該水錶沒有讀數，用量記 0。",
        "Portal 無水錶的列：1-14B、3-05（整年留空）。",
        "2025/12 的使用度數與費用欄（E、F）未由 Portal 計算，留空。",
        f"與原檔不同的格數：{len(diffs)}；原檔有值但 Portal 沒有讀數的格數：{missing}",
        "",
        "差異清單（Excel 原檔 ／ Portal）：",
    ]
    lines += diffs
    for i, line in enumerate(lines, start=1):
        note.cell(i, 1, line)

    import io as _io
    buf = _io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
