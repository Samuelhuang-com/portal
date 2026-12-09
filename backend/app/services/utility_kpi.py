"""飯店商場電費指標總表（utility/reports 新 TAB，2026-12-09）。

- 列號對應 Excel：第 6 列＝2019/9，第 91 列＝2026/10（與 Excel 完全相同，方便匯出時樣式逐格對齊）。
- 2019–2025：讀 utility_kpi_monthly（自 Excel 匯入的快取值）。
- 2026：由計算引擎即時算出；該月已月結者改用月結快照（與「電錶記錄及費用計算」一致）。
- 年度合計：另列於表下方（不改 Excel 版型）；每單位電費＝年總電費÷年總度數，DUI＝年內最大需量÷總面積。
"""
from __future__ import annotations

import io
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from sqlalchemy.orm import Session

from app.core.excel_utils import xlsx_safe
from app.models.utility import UtilityBill, UtilityClose, UtilityKpiMonthly
from app.services import utility_calc_service as calc
from app.services import utility_service as S

SHEET = "飯店商場電費指標總表-Fion更新"
EXPORT_SHEET_NAME = "飯店商場電費指標總表"   # 匯出檔的工作表名稱
_DIR = Path(__file__).parent
_STYLE = json.loads((_DIR / "utility_kpi_style.json").read_text(encoding="utf-8"))[SHEET]
_SEED = json.loads((_DIR / "utility_kpi_seed.json").read_text(encoding="utf-8"))

FIRST_ROW = 6                       # 2019/9
BASE_IDX = 2019 * 12 + 8            # 年*12＋(月-1)，2019/9 ↔ 第 6 列
CALC_YEARS = (2026,)                # 由計算引擎產生的年度；其餘年度讀匯入資料
DATA_COLS = [chr(c) for c in range(ord("C"), ord("Z") + 1)] + ["AA", "AB", "AC", "AD"]  # C..AD
DEMAND_COLS = ("E", "F", "G", "H")
# 年度合計要加總的欄位（度數與金額）
SUM_COLS = ("K", "M", "N", "O", "P", "Q", "R", "U", "V", "W", "Y", "Z", "AA")


def row_of(year: int, month: int) -> int:
    return (year * 12 + month - 1) - BASE_IDX + FIRST_ROW


def _ym(row: int) -> tuple[int, int]:
    y, mm = divmod(BASE_IDX + row - FIRST_ROW, 12)
    return y, mm + 1


def _num(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _season_label(year: int, month: int) -> str:
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    days = [first + timedelta(d) for d in range((nxt - first).days)]
    flags = [S._season_is_summer(d) for d in days]
    if all(flags):
        return "夏季"
    if not any(flags):
        return "一般"
    return "一般/夏季"


def _calc_row(db: Session, year: int, month: int) -> Optional[dict[str, Any]]:
    """2026（或任何已有電費帳單的月份）：由計算引擎或月結快照組出一列。"""
    period = f"{year:04d}-{month:02d}"
    bill = db.query(UtilityBill).filter(UtilityBill.period == period, UtilityBill.bill_type == "power").first()
    if bill is None:
        return None
    close = db.query(UtilityClose).filter(UtilityClose.period == period).first()
    if close and close.status == "closed" and close.result:
        nodes = {k: calc.Node(**{f: v.get(f) for f in ("key", "label", "value", "formula", "inputs", "excel", "unit", "group")})
                 for k, v in close.result.items()}
        source = "月結快照"
    else:
        nodes = S.run_calc(db, period)
        source = "即時計算"

    def v(key: str) -> Optional[float]:
        n = nodes.get(key)
        return _num(n.value) if n is not None else None

    bp = S.get_bill(db, period, "power")
    params = S.get_params(db, period)
    row = {
        "B": year, "C": month,
        "D": _num(params.get("contract_kw")),
        "E": _num(bp.get("demand_peak")), "F": _num(bp.get("demand_semi")),
        "G": _num(bp.get("demand_sat")), "H": _num(bp.get("demand_off")),
        "I": _num(bp.get("pf_percent")),
        "J": None,                                   # 減調係數：Portal 尚無來源，待確認
        "K": v("esg.carbon"), "L": _season_label(year, month),
        "M": v("bill.kwh"), "N": v("b.hotel_kwh"), "O": v("b.mall_kwh"),
        "P": v("bill.basic"), "Q": v("bill.flow"), "R": v("bill.subtotal"), "S": v("bill.avg_price"),
        "U": v("fee.hotel_basic"), "V": v("fee.hotel_flow"),
        "Y": v("fee.mall_basic"), "Z": v("fee.mall_flow"),
        "AC": None, "AD": None,
    }
    row["W"] = (row["U"] + row["V"]) if row["U"] is not None and row["V"] is not None else None
    row["AA"] = (row["Y"] + row["Z"]) if row["Y"] is not None and row["Z"] is not None else None
    _derived(row)
    row["_source"] = source
    return row


def _derived(row: dict[str, Any]) -> None:
    """與 Excel 相同的衍生欄：T 全棟 DUI、X 飯店 EUI、AB 商場 EUI。"""
    c2, c3 = _header_num("C2"), _header_num("C3")
    c4 = c2 + c3
    demands = [_num(row.get(c)) for c in DEMAND_COLS]
    demands = [d for d in demands if d is not None]
    row["T"] = (max(demands) / c4 * 1000) if demands and c4 else None
    row["X"] = (row["N"] / c2) if row.get("N") is not None and c2 else None
    row["AB"] = (row["O"] / c3) if row.get("O") is not None and c3 else None


def _header_num(coord: str) -> float:
    return float(_SEED["header"][coord])


def build(db: Session) -> dict[str, Any]:
    """整張表的資料（給前端畫面與匯出共用）。"""
    rows: dict[int, dict[str, Any]] = {}
    for rec in db.query(UtilityKpiMonthly).order_by(UtilityKpiMonthly.year, UtilityKpiMonthly.month).all():
        r = row_of(rec.year, rec.month)
        rows[r] = {**rec.data, "_source": rec.source or "Excel 匯入"}
    for y in CALC_YEARS:
        for m in range(1, 13):
            r = row_of(y, m)
            if r in rows:          # 資料庫已有（匯入或手動編輯）者為準
                continue
            got = _calc_row(db, y, m)
            if got is not None:
                rows[r] = got
    out_rows = []
    for r in sorted(rows):
        y, m = _ym(r)
        vals = {k: rows[r].get(k) for k in DATA_COLS}
        vals["B"], vals["C"] = y, m
        out_rows.append({"row": r, "year": y, "month": m, "source": rows[r].get("_source"), "values": vals})
    return {
        "sheet": SHEET,
        "header": _SEED["header"],
        "style": _STYLE,
        "rows": out_rows,
        "annual": _annual(out_rows),
        "flags": _SEED["flags"],
    }


def _annual(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_year: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        by_year.setdefault(r["year"], []).append(r["values"])
    c2, c3 = _header_num("C2"), _header_num("C3")
    out = []
    for y in sorted(by_year):
        vs = by_year[y]
        s: dict[str, Any] = {"year": y, "months": len(vs), "last_month": max(v["C"] for v in vs)}
        for c in SUM_COLS:
            nums = [_num(v.get(c)) for v in vs]
            nums = [n for n in nums if n is not None]
            s[c] = sum(nums) if nums else None
        peaks = [_num(v.get(c)) for v in vs for c in DEMAND_COLS]
        peaks = [p for p in peaks if p is not None]
        s["T"] = (max(peaks) / (c2 + c3) * 1000) if peaks else None
        s["S"] = (s["R"] / s["M"]) if s.get("R") is not None and s.get("M") else None
        s["X"] = (s["N"] / c2) if s.get("N") is not None else None
        s["AB"] = (s["O"] / c3) if s.get("O") is not None else None
        out.append(s)
    return out


# ── Excel 匯出：版型、顏色與框線與原檔相同（樣式表由原檔逐格抽出，主題色已換算為 RGB） ──
def _color(d):
    return Color(rgb="FF" + d["rgb"]) if d and "rgb" in d else None


def _font(d):
    return Font(name=d.get("name"), sz=d.get("sz"), b=d.get("b", False), i=d.get("i", False),
                u=d.get("u"), color=_color(d.get("color")))


def _fill(d):
    return PatternFill(fill_type=d.get("type"), fgColor=_color(d.get("fg")) or Color(rgb="00000000"))


def _border(d):
    def side(k):
        s = d.get(k)
        return Side(style=s["style"], color=_color(s.get("color"))) if s else Side()
    return Border(left=side("left"), right=side("right"), top=side("top"), bottom=side("bottom"))


def _align(d):
    return Alignment(horizontal=d.get("h"), vertical=d.get("v"), wrap_text=d.get("wrap", False), indent=d.get("indent", 0))


def _apply_style(ws) -> None:
    styles = _STYLE["styles"]
    built: dict[int, dict] = {}
    for coord, idx in _STYLE["cells"].items():
        if idx not in built:
            st = styles[idx]
            built[idx] = {"font": _font(st["font"]), "fill": _fill(st["fill"]) if "fill" in st else None,
                          "border": _border(st["border"]) if "border" in st else None,
                          "align": _align(st["align"]) if "align" in st else None, "nf": st.get("nf")}
        s = built[idx]
        cell = ws[coord]
        cell.font = s["font"]
        if s["fill"] is not None:
            cell.fill = s["fill"]
        if s["border"] is not None:
            cell.border = s["border"]
        if s["align"] is not None:
            cell.alignment = s["align"]
        if s["nf"]:
            cell.number_format = s["nf"]
    for col, w in _STYLE["col_widths"].items():
        ws.column_dimensions[col].width = w
    for r, h in _STYLE["row_heights"].items():
        ws.row_dimensions[int(r)].height = h
    if _STYLE.get("zoom"):
        ws.sheet_view.zoomScale = _STYLE["zoom"]


def export_xlsx(db: Session) -> bytes:
    data = build(db)
    wb = Workbook()
    ws = wb.active
    ws.title = EXPORT_SHEET_NAME
    for coord, val in _SEED["header"].items():
        ws[coord] = xlsx_safe(val)
    ws["C4"] = "=C2+C3"
    for r in data["rows"]:
        row, vals = r["row"], r["values"]
        for col, val in vals.items():
            if col in ("B", "C") or val is None:
                continue
            ws[f"{col}{row}"] = xlsx_safe(val)
        # 衍生欄以公式寫入（與原檔一致，開啟時由 Excel 重算）；輸入不完整的格保留數值
        if _num(vals.get("N")) is not None and _header_num("C2"):
            ws[f"X{row}"] = f"=N{row}/$C$2"
        if _num(vals.get("O")) is not None and _header_num("C3"):
            ws[f"AB{row}"] = f"=O{row}/$C$3"
        if any(_num(vals.get(c)) is not None for c in DEMAND_COLS):
            ws[f"T{row}"] = f"=MAX(E{row}:H{row})/$C$4*1000"
        if _num(vals.get("U")) is not None and _num(vals.get("V")) is not None:
            ws[f"W{row}"] = f"=U{row}+V{row}"
        if _num(vals.get("Y")) is not None and _num(vals.get("Z")) is not None:
            ws[f"AA{row}"] = f"=Y{row}+Z{row}"
        ws[f"B{row}"] = r["year"]
        ws[f"C{row}"] = r["month"]
    _apply_style(ws)
    ws.sheet_view.showGridLines = False
    wb.calculation.fullCalcOnLoad = True

    ann = wb.create_sheet("年度合計")
    heads = ["年", "月數", "年總電費(R)", "年總度數(M)", "每單位度數電費(R÷M)", "飯店度數(N)", "商場度數(O)",
             "飯店電費(W)", "商場電費(AA)", "全棟DUI(W/m2)", "飯店EUI", "商場EUI"]
    for i, h in enumerate(heads, 1):
        ann.cell(1, i, h)
    for i, a in enumerate(data["annual"], 2):
        vals = [a["year"], a["months"], a.get("R"), a.get("M"), a.get("S"), a.get("N"), a.get("O"),
                a.get("W"), a.get("AA"), a.get("T"), a.get("X"), a.get("AB")]
        for j, v in enumerate(vals, 1):
            ann.cell(i, j, xlsx_safe(v))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── 編輯與儲存（2026-12-09）：表格可編輯，寫入資料庫；匯出一律以資料庫為準 ─────────
EDITABLE = ("D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S",
            "U", "V", "Y", "Z", "AC", "AD")
TEXT_COLS = ("L", "AC", "AD")


def _recalc_derived(data: dict[str, Any]) -> None:
    """依 Excel 公式重算：W＝U＋V、AA＝Y＋Z、T、X、AB。"""
    def both(a, b):
        return _num(data.get(a)) is not None and _num(data.get(b)) is not None
    data["W"] = (_num(data["U"]) + _num(data["V"])) if both("U", "V") else None
    data["AA"] = (_num(data["Y"]) + _num(data["Z"])) if both("Y", "Z") else None
    c2, c3 = _header_num("C2"), _header_num("C3")
    demands = [_num(data.get(c)) for c in DEMAND_COLS]
    demands = [d for d in demands if d is not None]
    data["T"] = (max(demands) / (c2 + c3) * 1000) if demands else None
    data["X"] = (_num(data["N"]) / c2) if _num(data.get("N")) is not None else None
    data["AB"] = (_num(data["O"]) / c3) if _num(data.get("O")) is not None else None


def save_row(db: Session, year: int, month: int, changes: dict[str, Any], user: Optional[str]) -> None:
    """寫入單一月份。第一次編輯 2026 的月份時，先以計算結果為底稿，再套用變更。"""
    rec = db.query(UtilityKpiMonthly).filter(UtilityKpiMonthly.year == year, UtilityKpiMonthly.month == month).first()
    if rec is None:
        base = _calc_row(db, year, month) if year in CALC_YEARS else None
        if base is None:
            raise ValueError(f"{year}/{month:02d} 沒有可編輯的資料（需要該月的電費帳單）")
        data = {k: base.get(k) for k in DATA_COLS}
        data["B"], data["C"] = year, month
        rec = UtilityKpiMonthly(year=year, month=month, data=data, source="Portal 計算底稿")
        db.add(rec)
        db.flush()
    data = dict(rec.data)
    entity_id = f"{year}-{month:02d}"
    for col, raw in changes.items():
        if col not in EDITABLE:
            raise ValueError(f"{col} 欄不可編輯")
        new = (raw if (raw is None or raw == "") else str(raw)) if col in TEXT_COLS else _num(raw) if raw not in (None, "") else None
        if col in TEXT_COLS and new == "":
            new = None
        old = data.get(col)
        if old != new:
            S.audit(db, "kpi", entity_id, col, old, new, None, user)
        data[col] = new
    _recalc_derived(data)
    rec.data = data
    rec.source = "手動編輯"
    db.commit()
