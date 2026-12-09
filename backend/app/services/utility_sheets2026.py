"""2026 水電分析六張表（utility/reports 六個 TAB，2026-12-09 改版：一表一 TAB）。

來源：「2026水電費用統計及請款單.xlsx」
  水費分析-請款附件／電費分析-請款附件／電量分析（電費分析表內 2026年電量分析區段）／
  商場空調度數記錄／電費說明請款附件／代扣率與水電費（2026水電代扣率＋2026水電費）

設計：
- 欄位取自原表 2026 區段表頭；列為 2026 年 1～12 月（原表為橫式，Portal 版改直式）。
- 數值來源（依序）：
    db      資料庫有值（帳單、月度輸入、充電樁、電錶用量）
    manual  資料庫無值，使用者於 Portal 手動輸入（存 utility_monthly_inputs，key＝s26.<tab>.<欄>）
    missing 資料庫與手動皆無 → 顯示「未在資料庫、以手動欄位輸入」
    calc    由同列數值計算（比率、差額）；依賴缺值則留空（顯示 —）
- 不假設任何數字：原表硬編碼數（如 33440*1.05）不搬入，缺的一律走手動。
- 常數存 utility_params（tax_factor 1.05、water_basic_fee 1273、water_kpo_price 25.5、
  ext_price_base_station 7.17、ev_price 6.13），每個月份取「生效月份 ≤ 該月」的版本。
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any, Callable, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.excel_utils import xlsx_safe
from app.models.utility import UtilityClose, UtilityEvDaily, UtilityMeter, UtilityMonthlyInput
from app.services import utility_service as S

PERIODS = [f"2026-{m:02d}" for m in range(1, 13)]
MISSING_TEXT = "未在資料庫、以手動欄位輸入"
KEY_PREFIX = "s26."
ALL_TABS = ("water", "power", "usage", "ac", "note", "rate", "summary")
CONST_LABELS = {
    "tax_factor": "含稅係數（未稅×）",
    "water_basic_fee": "水費基本費（元）",
    "water_kpo_price": "管理部 KPO 公共用水單價（元/度）",
    "ext_price_base_station": "基地台電費單價（元/度）",
    "ev_price": "充電樁電費單價（元/度）",
}


def _col(k: str, h: str, fmt: str = "int", src: Optional[dict] = None, calc: Optional[tuple] = None,
         text: bool = False) -> dict[str, Any]:
    """k＝欄位鍵；calc＝(依賴欄, 依賴參數, 計算函式(d, p))。"""
    return {"k": k, "h": h, "fmt": fmt, "src": src, "calc": calc, "text": text}


def _div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or not b else a / b


def _bill(bt: str, k: str, op: Optional[str] = None, p: Optional[str] = None) -> dict[str, Any]:
    return {"t": "bill", "bt": bt, "k": k, "op": op, "p": p}


def _input(k: str, op: Optional[str] = None, p: Optional[str] = None) -> dict[str, Any]:
    return {"t": "input", "k": k, "op": op, "p": p}


def _meter(code: str, task: str = "building") -> dict[str, Any]:
    return {"t": "meter", "code": code, "task": task}


def _meter_sum(codes: list[str], task: str) -> dict[str, Any]:
    return {"t": "meter_sum", "codes": codes, "task": task}


# 2026 水費（水費分析-請款附件）
WATER_COLS = [
    _col("B", "水費帳單（含稅）", "int", _bill("water", "total")),
    _col("C", "春大直金額（含泰市場）", "int"),
    _col("D", "春大直佔比", "pct", calc=(["C", "B"], [], lambda d, p: _div(d["C"], d["B"]))),
    _col("E", "專櫃金額（不含泰市場）", "int"),
    _col("F", "泰市場扣款金額", "int"),
    _col("G", "專櫃用水比", "pct", calc=(["E", "F", "C"], [], lambda d, p: _div(d["E"] + d["F"], d["C"]))),
    _col("I", "公共用水比", "pct", calc=(["G"], [], lambda d, p: 1 - d["G"])),
    _col("J", "本月業績（含稅）", "int", _input("revenue_actual", "mul", "tax_factor")),
    _col("K", "水費佔業績比", "pct3", calc=(["C", "J"], [], lambda d, p: _div(d["C"], d["J"]))),
    _col("L", "發票張數", "int", _input("invoice_count")),
    _col("M", "水費預算（含稅）", "int", _input("water_budget", "mul", "tax_factor")),
    _col("N", "計費期間", "text", text=True),
]

# 2026 電費（電費分析-請款附件）
POWER_COLS = [
    _col("C", "台電帳單金額（含稅）", "int", _bill("power", "total_amount")),
    _col("D", "基本電費", "int", _bill("power", "basic_fee")),
    _col("E", "流動電費", "int", calc=(["C", "D"], [], lambda d, p: d["C"] - d["D"])),
    _col("F", "春大直金額（含泰市場）", "int"),
    _col("G", "春大直基本電費", "int"),
    _col("H", "春大直流動電費", "int", calc=(["F", "G"], [], lambda d, p: d["F"] - d["G"])),
    _col("I", "基地台度數（中華＋台哥大）", "int", _meter_sum(["CHT", "TWM-RF", "TWM-B1"], "external")),
    _col("J", "充電樁度數", "int", {"t": "ev"}),
    _col("K", "基地台＋充電樁金額", "int",
         calc=(["I", "J"], ["ext_price_base_station", "ev_price"],
               lambda d, p: d["I"] * p["ext_price_base_station"] + d["J"] * p["ev_price"])),
    _col("P", "本月業績（含稅）", "int", _input("revenue_actual", "mul", "tax_factor")),
    _col("Q", "電費業績比", "pct3", calc=(["F", "P"], [], lambda d, p: _div(d["F"], d["P"]))),
    _col("R", "電費預算（含稅）", "int", _input("power_budget", "mul", "tax_factor")),
    _col("S", "發票張數", "int", _input("invoice_count")),
    _col("T", "備註", "text", text=True),
]

# 2026 電量分析（電費分析-請款附件 內「2026年電量分析」區段，列 158～）
USAGE_COLS = [
    _col("C", "台電帳單度數（MOF）", "int", _bill("power", "mof_kwh")),
    _col("D", "春大直總電量", "int"),
    _col("E", "春大直佔比", "pct", calc=(["D", "C"], [], lambda d, p: _div(d["D"], d["C"]))),
    _col("F", "商場電錶度數（ACB1）", "int", _meter("ACB1")),
    _col("G", "專櫃度數（泰市場另計）", "int"),
    _col("H", "專櫃度數", "int"),
    _col("I", "基地台度數（中華＋台哥大）", "int", _meter_sum(["CHT", "TWM-RF", "TWM-B1"], "external")),
    _col("J", "充電樁度數", "int", {"t": "ev"}),
    _col("K", "公區度數（F−G−H−I−J）", "int",
         calc=(["F", "G", "H", "I", "J"], [], lambda d, p: d["F"] - d["G"] - d["H"] - d["I"] - d["J"])),
    _col("N", "空調度數（ACMP1）", "int", _meter("ACMP1")),
    _col("O", "水洗機度數（01L01）", "int", _meter("01L01")),
    _col("P", "空調箱度數", "int"),
    _col("Q", "空調設備度數（N−P）", "int", calc=(["N", "P"], [], lambda d, p: d["N"] - d["P"])),
    _col("S", "泰市場空調度數", "int"),
    _col("T", "專櫃用電比（未含泰市場）", "pct", calc=(["G", "H", "D"], [], lambda d, p: _div(d["G"] + d["H"], d["D"]))),
    _col("U", "公區用電比", "pct", calc=(["K", "D"], [], lambda d, p: _div(d["K"], d["D"]))),
    _col("V", "空調用電比", "pct", calc=(["N", "O", "D"], [], lambda d, p: _div(d["N"] + d["O"], d["D"]))),
]

# 商場空調度數記錄：欄位由 DB 空調箱錶動態產生（見 _tab_cols）
AC_EXTRA_METERS = ("01L01", "03L01")
AC_MANUAL_EQUIPMENT = [
    ("EQ_CH", "冰水主機*3（CH-R1~R3）"), ("EQ_CT", "冷卻水塔*2（CT-R1~R2）"),
    ("EQ_CWP1", "冷卻水泵*4（CWP-R1~R4）"), ("EQ_CWP2", "冷卻水泵*2（CWP-R5~R7）"),
    ("EQ_CHP", "冰水泵*4（CHP-R1~R4）"), ("EQ_SCP", "冰水二次泵*4（SCP-R1~R4）"),
    ("EQ_FAN", "送排風機*9"), ("EQ_AHU", "空調箱*13"),
]

NOTE_COLS = [
    _col("B", "電費說明（請款）", "text", text=True),
    _col("C", "計費期間", "text", text=True),
    _col("D", "備註", "text", text=True),
]

# 代扣率與水電費（2026水電代扣率＋2026水電費）：R_ 為代扣率，S_ 為水電費（兩段併在同一 TAB）
RATESUM_COLS = [
    _col("R_C", "代扣率：帳單總金額（未稅）", "int", _bill("power", "total_amount", "div", "tax_factor")),
    _col("R_D", "代扣率：春大直分擔（A）", "int"),
    _col("R_E", "代扣率：電費預算（未稅）", "int", _input("power_budget")),
    _col("R_F", "代扣率：使用率", "pct", calc=(["R_D", "R_E"], [], lambda d, p: _div(d["R_D"], d["R_E"]))),
    _col("R_G", "代扣率：品牌分擔（含泰市場）", "int"),
    _col("R_H", "代扣率：代扣率", "pct", calc=(["R_G", "R_D"], [], lambda d, p: _div(d["R_G"], d["R_D"]))),
    _col("S_B", "水電費：商場營業額－預算（未稅）", "int", _input("revenue_budget")),
    _col("S_C", "水電費：商場營業額－實際（未稅）", "int", _input("revenue_actual")),
    _col("S_D", "水電費：空調冰水主機收費（未稅）", "int", _input("chiller_fee")),
    _col("S_E", "水電費：水費收費", "int"),
    _col("S_F", "水電費：電費收費", "int"),
    _col("S_G", "水電費：水費預算", "int", _input("water_budget")),
    _col("S_H", "水電費：電費預算", "int", _input("power_budget")),
    _col("S_I", "水電費：專櫃電費收費（營業提供）", "int", _input("tenant_power_fee_reported")),
    _col("S_J", "水電費：專櫃水費收費（營業提供）", "int", _input("tenant_water_fee_reported")),
    _col("S_K", "水電費：發票張數", "int", _input("invoice_count")),
    _col("S_L", "水電費：飯店住房率", "pct", _input("occupancy")),
]

TABS: dict[str, dict[str, Any]] = {
    "water": {"title": "水費分析-請款附件", "consts": ["tax_factor", "water_basic_fee", "water_kpo_price"], "cols": WATER_COLS},
    "power": {"title": "電費分析-請款附件", "consts": ["tax_factor", "ext_price_base_station", "ev_price"], "cols": POWER_COLS},
    "usage": {"title": "電量分析", "consts": [], "cols": USAGE_COLS},
    "ac": {"title": "商場空調度數記錄", "consts": [], "cols": []},
    "note": {"title": "電費說明請款附件", "consts": [], "cols": NOTE_COLS},
    "rate": {"title": "2026水電代扣率", "consts": ["tax_factor"], "cols": RATESUM_COLS[:6]},
    "summary": {"title": "2026水電費", "consts": [], "cols": []},
}


def check_tab(tab: str) -> str:
    if tab not in TABS:
        raise ValueError(f"不認得的報表：{tab}")
    return tab


def _ac_meters(db: Session) -> list[UtilityMeter]:
    ms = (db.query(UtilityMeter)
          .filter(((UtilityMeter.kind == "ac_box") & UtilityMeter.is_active.is_(True))
                  | UtilityMeter.code.in_(AC_EXTRA_METERS))
          .all())
    return sorted(ms, key=lambda m: (m.code in AC_EXTRA_METERS, m.route_seq, m.code))


_SUMMARY_JSON = Path(__file__).with_name("utility_summary2026_items.json")


def _summary_cols() -> list[dict[str, Any]]:
    """2026水電費：原表第 1–116 列（有標籤者），每列一欄；DB 可取得者為 db，其餘為手動。"""
    items = json.loads(_SUMMARY_JSON.read_text(encoding="utf-8"))
    cols: list[dict[str, Any]] = []
    for it in items:
        src = it.get("src")
        calc = None
        if src and src.get("t") == "ref":
            k0 = src["keys"][0]
            calc = ([k0], [], lambda d, p, k0=k0: d[k0])
            src = None
        elif src and src.get("t") == "sum_of":
            keys = src["keys"]
            calc = (keys, [], lambda d, p, keys=keys: sum(d[x] for x in keys))
            src = None
        cols.append(_col(it["k"], it["h"], "text" if it["text"] else "int", src, calc, text=it["text"]))
    return cols


def _tab_cols(db: Session, tab: str) -> list[dict[str, Any]]:
    if tab == "summary":
        return _summary_cols()
    if tab != "ac":
        return TABS[tab]["cols"]
    ms = _ac_meters(db)
    cols = [_col(f"m:{m.code}", f"{m.code}\n{m.name}", "int", _meter(m.code)) for m in ms]
    db_keys = [c["k"] for c in cols]
    cols.append(_col("TOTAL", "合計（資料庫可取得之錶）", "int",
                     calc=(db_keys, [], lambda d, p: sum(d[k] for k in db_keys))))
    cols += [_col(k, f"{label}\n（原表，手動）", "int") for k, label in AC_MANUAL_EQUIPMENT]
    return cols


def _n(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _meter_codes(cols: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for c in cols:
        s = c.get("src") or {}
        if s.get("t") == "meter":
            out.add(s["code"])
        elif s.get("t") == "meter_sum":
            out.update(s["codes"])
    return out


def _manual_map(db: Session, tab: str, periods: list[str]) -> dict[tuple[str, str], tuple[Optional[float], Optional[str]]]:
    prefix = f"{KEY_PREFIX}{tab}."
    rows = (db.query(UtilityMonthlyInput)
            .filter(UtilityMonthlyInput.period.in_(periods), UtilityMonthlyInput.key.like(prefix + "%")).all())
    return {(r.period, r.key[len(prefix):]): (S.f(r.value_num), r.value_text) for r in rows}


def _usage_by_task(db: Session, period: str, meters: dict[str, UtilityMeter], cols: list[dict[str, Any]]) -> dict[str, Optional[float]]:
    """依錶的抄表路線（building／external）取當月用量；每支錶只算一次。"""
    out: dict[str, Optional[float]] = {}
    by_task: dict[str, list[UtilityMeter]] = {}
    for c in cols:
        s = c.get("src") or {}
        if s.get("t") == "meter":
            by_task.setdefault(s.get("task", "building"), []).append(meters[s["code"]])
        elif s.get("t") == "meter_sum":
            for code in s["codes"]:
                by_task.setdefault(s["task"], []).append(meters[code])
    for task, ms in by_task.items():
        uniq = {m.id: m for m in ms}
        out.update(S.meter_usage(db, period, task, list(uniq.values())))
    return out


def _row(db: Session, period: str, cols: list[dict[str, Any]], manual: dict, params: dict[str, Any],
         meters: dict[str, UtilityMeter]) -> dict[str, dict[str, Any]]:
    inputs = S.get_inputs(db, period)
    ev_kwh = S.f(db.query(func.sum(UtilityEvDaily.kwh)).filter(UtilityEvDaily.period == period).scalar())
    bills = {bt: S.get_bill(db, period, bt) for bt in ("power", "water")}
    usage = _usage_by_task(db, period, meters, cols) if meters else {}

    vals: dict[str, dict[str, Any]] = {}
    for col in cols:
        k = col["k"]
        if col["calc"] is not None:
            continue  # 計算欄在下一輪處理（依賴順序）
        if col["text"]:
            mv = manual.get((period, k))
            vals[k] = {"v": mv[1] if mv else None, "s": "manual"}
            continue
        v: Optional[float] = None
        src = col["src"]
        if src:
            t = src["t"]
            if t == "bill":
                v = _n((bills.get(src["bt"]) or {}).get(src["k"]))
            elif t == "input":
                v = inputs.get(src["k"])
            elif t == "ev":
                v = ev_kwh
            elif t == "meter":
                v = usage.get(src["code"])
            elif t == "meter_sum":
                parts = [usage.get(code) for code in src["codes"]]
                v = None if any(x is None for x in parts) else sum(parts)
            if v is not None and src.get("op"):
                pv = params.get(src["p"])
                v = None if pv is None else (v * pv if src["op"] == "mul" else v / pv)
        if v is not None:
            vals[k] = {"v": v, "s": "db"}
            continue
        mv = manual.get((period, k))
        if mv and mv[0] is not None:
            vals[k] = {"v": mv[0], "s": "manual"}
        else:
            vals[k] = {"v": None, "s": "missing"}

    pending = [c for c in cols if c["calc"] is not None]
    while pending:  # 依賴順序：每輪算出依賴已就緒的計算欄，直到全部完成或無進展
        rest = []
        for col in pending:
            deps, pneeds, fn = col["calc"]
            if any(d not in vals for d in deps):
                rest.append(col)
                continue
            if any(vals[d]["v"] is None for d in deps) or any(params.get(p) is None for p in pneeds):
                vals[col["k"]] = {"v": None, "s": "calc"}
                continue
            try:
                v = fn({d: vals[d]["v"] for d in deps}, params)
            except ZeroDivisionError:
                v = None
            vals[col["k"]] = {"v": v, "s": "calc"}
        if len(rest) == len(pending):  # 無進展：依賴不存在，留空
            for col in rest:
                vals[col["k"]] = {"v": None, "s": "calc"}
            break
        pending = rest
    return vals


def _meter_objects(db: Session, tab: str, cols: list[dict[str, Any]]) -> dict[str, UtilityMeter]:
    codes = _meter_codes(cols)
    if tab == "ac":
        return {m.code: m for m in _ac_meters(db)}
    if not codes:
        return {}
    return {m.code: m for m in db.query(UtilityMeter).filter(UtilityMeter.code.in_(codes)).all()}


def periods_of(year: int) -> list[str]:
    if not 2019 <= year <= 2100:
        raise ValueError(f"年度不在範圍內：{year}")
    return [f"{year}-{m:02d}" for m in range(1, 13)]


def build(db: Session, tab: str, year: int = 2026) -> dict[str, Any]:
    check_tab(tab)
    periods = periods_of(year)
    cols = _tab_cols(db, tab)
    manual = _manual_map(db, tab, periods)
    closed = {c.period for c in db.query(UtilityClose).filter(
        UtilityClose.period.in_(periods), UtilityClose.status == "closed")}
    meters = _meter_objects(db, tab, cols)
    rows = []
    for period in periods:
        params = S.get_params(db, period)
        cells = _row(db, period, cols, manual, params, meters)
        rows.append({"period": period, "closed": period in closed, "cells": cells})
    cur = S.get_params(db, periods[-1])
    consts = [{"key": k, "label": CONST_LABELS[k], "value": cur.get(k)} for k in TABS[tab]["consts"]]
    return {
        "tab": tab,
        "title": TABS[tab]["title"].replace("2026", str(year)) if tab == "summary" else TABS[tab]["title"],
        "year": year,
        "consts": consts,
        "missing_text": MISSING_TEXT,
        "columns": [{"k": c["k"], "h": c["h"], "fmt": c["fmt"], "text": c["text"],
                     "manual": c["calc"] is None} for c in cols],
        "rows": rows,
    }


def save_manual(db: Session, tab: str, items: list[dict[str, Any]], user: Optional[str]) -> None:
    """寫入手動欄位（非計算欄）。items：{period, k, value | text}。月結月份由路由層先擋。"""
    check_tab(tab)
    cols = {c["k"]: c for c in _tab_cols(db, tab)}
    for it in items:
        col = cols.get(it["k"])
        if col is None or col["calc"] is not None:
            raise ValueError(f"欄位不可手動輸入：{it['k']}")
        period = it["period"]
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period or ""):
            raise ValueError(f"月份格式需為 YYYY-MM：{period}")
        key = f"{KEY_PREFIX}{tab}.{it['k']}"
        r = db.query(UtilityMonthlyInput).filter(
            UtilityMonthlyInput.period == period, UtilityMonthlyInput.key == key).first()
        if r is None:
            r = UtilityMonthlyInput(period=period, key=key)
            db.add(r)
        if col["text"]:
            old, new = r.value_text, it.get("text")
            if old != new:
                S.audit(db, "s26", f"{tab}:{period}", it["k"], old, new, None, user)
            r.value_text, r.value_num = new, None
        else:
            old, new = S.f(r.value_num), it.get("value")
            if old != new:
                S.audit(db, "s26", f"{tab}:{period}", it["k"], old, new, None, user)
            r.value_num, r.value_text = new, None
        r.source_ref = "Portal 輸入"
        r.updated_by = user
    db.commit()


def _fmt_for(fmt: str) -> Optional[str]:
    return {"int": "#,##0", "pct": "0.0%", "pct3": "0.000%", "dec2": "0.00"}.get(fmt)


def export_xlsx(db: Session, tab: str, year: int = 2026) -> bytes:
    data = build(db, tab, year)
    wb = Workbook()
    ws = wb.active
    ws.title = xlsx_safe(data["title"])[:31]
    ws["A1"] = xlsx_safe(f"{data['title']}（Portal 匯出）")
    ws["A1"].font = Font(bold=True, size=13)
    const_text = "；".join(f"{c['label']} {c['value']}" for c in data["consts"] if c["value"] is not None)
    ws["A2"] = xlsx_safe(f"常數：{const_text}" if const_text else "常數：無")
    ws["A3"] = xlsx_safe(f"說明：「{MISSING_TEXT}」＝資料庫無此值且未手動輸入；計算欄依賴缺值時留空。")
    head = ["月份"] + [c["h"] for c in data["columns"]]
    header_row = 5
    for i, h in enumerate(head, start=1):
        cell = ws.cell(row=header_row, column=i, value=xlsx_safe(h))
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="F5F7FA")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for r_i, row in enumerate(data["rows"], start=header_row + 1):
        ws.cell(row=r_i, column=1, value=row["period"])
        for c_i, col in enumerate(data["columns"], start=2):
            cell_data = row["cells"].get(col["k"], {"v": None, "s": "missing"})
            v, s = cell_data["v"], cell_data["s"]
            if v is None:
                out = xlsx_safe(MISSING_TEXT) if s == "missing" else None
            elif isinstance(v, str):
                out = xlsx_safe(v)
            else:
                out = v
            c = ws.cell(row=r_i, column=c_i, value=out)
            fmt = _fmt_for(col["fmt"])
            if fmt and isinstance(v, (int, float)):
                c.number_format = fmt
    ws.column_dimensions["A"].width = 10
    for i in range(2, len(head) + 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 16
    ws.row_dimensions[header_row].height = 42
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
