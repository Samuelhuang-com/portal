"""水電統計及請款附件（utility/reports 五個 TAB，2026-12-31）。

- 資料：utility_report_cells 逐格保存五張工作表的值與公式；歷年由附件匯入，畫面與匯出只讀這張表。
- 2026 年：抄表、帳單、每月輸入、充電樁、單價、參數存檔後，由 _on_flush／_on_commit 排入佇列，
  背景以計算引擎（已月結者用月結快照）寫入對應的格，再重算公式。讀取前若佇列未空會先做完。
- 版型：utility_report_template.xlsx（附件去掉圖片）；匯出時把資料庫的值與公式寫回版型。
- 寫入規則：Portal 沒有值、或專櫃電讀數異常時保留原值並在 note 說明；Portal 與原值相符時不動原公式。
- 2027 年起：某年第一次有抄表、帳單或每月輸入時，由 2026 年區段產生該年的版型與公式（見「新年度」段）。
- policy="edited"（均溫、預算、營業額、住房率、飯店營收）：附件為準，之後 Portal 改了那個值才寫入。
"""
from __future__ import annotations

import io
import logging
import os
import re
import statistics
import threading
import xml.etree.ElementTree as ET
import zipfile
from copy import copy
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook
from openpyxl.styles.colors import COLOR_INDEX
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.views import Selection
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import utility as M
from app.models.utility import UtilityReportCell as Cell
from app.services import utility_service as S

log = logging.getLogger(__name__)

TEMPLATE_PATH = Path(__file__).with_name("utility_report_template.xlsx")
YEAR = 2026
PERIODS = [f"{YEAR}-{m:02d}" for m in range(1, 13)]
# 代號 → 附件工作表名稱（後兩張的名稱尾端有空格，匯出時保留）
SHEETS = {
    "water": "水費分析-請款附件",
    "power": "電費分析-請款附件",
    "ac": "商場空調度數記錄",
    "rate": "2026水電代扣率 ",
    "summary": "2026水電費 ",
}
AC_COLS = "EFGHIJKLMNOP"
SUM_COLS = "BCDEFGHIJKLM"

# ── 附件公式修正（2026-12-31 Samuel 同意：匯出改成正確公式並列出） ────────────────────────
FORMULA_FIXES: list[tuple[str, str, str, str]] = []   # (sheet, cell, formula, 原因)


def _fix(sheet: str, cells: list[str], make, why: str) -> None:
    FORMULA_FIXES.extend((sheet, c, make(re.match(r"[A-Z]+", c)[0], int(re.search(r"\d+", c)[0])), why) for c in cells)


_fix("power", [f"AB{r}" for r in range(72, 82)], lambda c, r: f"=(N{r + 91}+O{r + 91}+S{r + 91})*U{r}/1.05", "引用的度數錯位兩個月")
_fix("power", [f"AC{r}" for r in range(72, 82)], lambda c, r: f"=(G{r + 91}+H{r + 91}+M{r + 91})*U{r}/1.05", "引用的度數錯位兩個月")
_fix("power", [f"AB{r}" for r in range(54, 65)], lambda c, r: f"=(N{r + 90}+O{r + 90}+S{r + 90})*U{r}/1.05", "2025 年引用的度數錯位一個月")
_fix("power", [f"AC{r}" for r in range(54, 65)], lambda c, r: f"=(G{r + 90}+H{r + 90}+M{r + 90})*U{r}/1.05", "2025 年引用的度數錯位一個月")
# 泰市場 2024 年 3 月才有資料，2025、2026 年 1、2 月沿用 2024 年公式而漏加（2024 年不動）
_fix("power", ["V143", "V144", "V161", "V162"], lambda c, r: f"=(N{r}+O{r}+S{r})/D{r}", "空調用電比漏加泰市場")
_fix("water", ["G53", "G54", "G70", "G71"], lambda c, r: f"=(E{r}+F{r})/C{r}", "專櫃用水比漏加泰市場")
_fix("summary", ["B11"], lambda c, r: f"={c}9-{c}14", "寫死數字，改回公式")
_fix("summary", ["L26", "M26"], lambda c, r: f"={c}17+{c}18+{c}24+{c}25", "公式含 #REF!")
_fix("summary", ["G41", "I41"], lambda c, r: f"={c}40*0.1", "寫死數字，改回公式")
_fix("summary", ["I42"], lambda c, r: f"={c}40*0.9", "寫死數字，改回公式")
_fix("summary", ["H45"], lambda c, r: f"={c}71-{c}63", "寫死數字，改回公式")
_fix("summary", ["B52", "C52", "D52", "E52"], lambda c, r: f"={c}39", "寫死數字，改回公式")
_fix("summary", ["H58"], lambda c, r: f"={c}63+{c}64+{c}68", "寫死數字，改回公式")
_fix("summary", ["B64", "F64"], lambda c, r: f"={c}60*{c}61", "多扣電子帳單或尾差（第 58 列已扣過）")
_fix("summary", [f"{c}65" for c in SUM_COLS[3:]], lambda c, r: f"={c}75*{c}61*0.65", "誤引用 2024 年公區度數（第 94 列）")
_fix("summary", ["I75", "J75"], lambda c, r: f"={c}82", "寫死數字，改回公式")
_fix("rate", ["AD9"], lambda c, r: "=SUM(AD3:AD8)", "合計漏加 1 月")
# 發票張數（2026-12-31 Samuel）：附件「電費分析」2025、2026 年照抄 2024 年。2025 年改用「水費分析」同月數字，2026 年起帶 Portal（SPECS）
INVOICES_2025 = ("21918+1497", "18971+1385", "23575+1565", "20977+1515", "23660+1648", "21999+1381",
                 "23010+786", "26528+1799", "23786+1844", "23566+1186", "23468+1299", "24265+1441")
_fix("power", [f"Y{r}" for r in range(53, 65)], lambda c, r: f"={INVOICES_2025[r - 53]}", "發票張數照抄 2024 年，改用水費分析 2025 年數字")
CLEARED = {("power", f"Z{r}") for r in (*range(55, 62), *range(72, 79))}   # 同為照抄 2024 年的泰市場發票張數，清空
_FIX_MAP = {(s, c): (f, why) for s, c, f, why in FORMULA_FIXES}


def days_formula(row: int, year: int) -> str:
    """計費天數：由 K 欄「5/30~6/30計費」的起訖日相減加 1；迄日跨年時以 MOD 處理。"""
    k = f"K{row}"
    end = f'MID({k},FIND("~",{k})+1,FIND("計費",{k})-FIND("~",{k})-1)'
    start = f'LEFT({k},FIND("~",{k})-1)'
    return f'=IFERROR(MOD(DATEVALUE("{year}/"&{end})-DATEVALUE("{year}/"&{start}),365)+1&"天","")'


# 水費分析 M 欄計費天數（2026-12-31 Samuel：由計費期間算出，不寫死）
DAY_CELLS = {f"M{r}": (r, y) for y, rows in ((2024, range(126, 129)), (2025, range(135, 146)), (2026, range(151, 163))) for r in rows}


def _day_cell(cell: str) -> Optional[tuple[int, int]]:
    if cell[0] != "M" or cell in DAY_CELLS:
        return DAY_CELLS.get(cell)
    _, a, year = _home("water", cell)
    return (split(cell)[0], year) if year > YEAR and a in DAY_CELLS else None


_BILL_RANGE = re.compile(r"\s*(\d+)/(\d+)~(\d+)/(\d+)計費")


def bill_days(text: Any, year: int) -> str:
    m = _BILL_RANGE.match(text) if isinstance(text, str) else None
    if not m:
        return ""
    a, b, c, d = map(int, m.groups())
    try:
        return f"{(date(year, c, d) - date(year, a, b)).days % 365 + 1}天"
    except ValueError:
        return ""


def guard(formula: str) -> str:
    """引用其他格的公式一律包 IFERROR，算不出來時顯示空白（2026-12-31 Samuel）。"""
    if formula.startswith("=IFERROR(") or not (_TOKEN.search(formula) or "#REF!" in formula):
        return formula
    return f'=IFERROR({formula[1:].strip()},"")'


# ── 2026 輸入格 ↔ Portal 值 ───────────────────────────────────────────────────────────────
class Spec:
    """num：Portal 值的算式（v＝portal_values 的 dict）；tpl：寫入的公式樣式，None＝寫數字。"""

    def __init__(self, sheet: str, cell: str, period: str, expr: str, tpl: bool = True, policy: str = "portal", tol: float = 0.5):
        self.sheet, self.cell, self.period, self.expr, self.tpl, self.policy, self.tol = sheet, cell, period, expr, tpl, policy, tol
        self.names = re.findall(r"\{(\w+)\}", expr)

    def content(self, v: dict[str, Optional[float]]) -> Optional[str]:
        if any(v.get(n) is None for n in self.names):
            return None
        return self.expr.format(**{n: _lit(v[n]) for n in self.names})


def _lit(x: float) -> str:
    x = round(float(x), 6)
    return str(int(x)) if x == int(x) else repr(x)


def _specs() -> dict[tuple[str, str], Spec]:
    out: dict[tuple[str, str], Spec] = {}

    def add(sheet, cell, m, expr, **kw):
        out[(sheet, cell)] = Spec(sheet, cell, PERIODS[m - 1], expr, **kw)

    ed = {"policy": "edited"}
    for m in range(1, 13):
        r = 69 + m
        for c, e, kw in (
            ("B", "{w_total}", {}), ("C", "={claim_mall}+{claim_thai}", {}),
            ("E", "=({tw_fee}-{tw_thai_fee})*1.05", {}), ("F", "={tw_thai_fee}*1.05", {}),
            ("J", "={revenue}*1.05", ed), ("N", "{invoices}", {}), ("P", "={water_budget}*1.05", ed),
        ):
            add("water", f"{c}{r}", m, e, **kw)
        for c, e in (("B", "{w_kwh}"), ("C", "{w_mall_kwh}"), ("E", "{tw_kwh}"), ("F", "{w_thai_kwh}")):
            add("water", f"{c}{150 + m}", m, e)
        for c, e, kw in (
            ("C", "{p_total}", {}), ("D", "{p_basic}", {"tol": 0.6}), ("F", "{fee_mall}", {"tol": 1.5}), ("G", "{fee_mall_basic}", {"tol": 0.6}),
            ("K", "=({chiller}+{tp_fee})*1.05", {}), ("O", "=({thai_ac_fee}+{thai_power_fee})*1.05", {"tol": 1.0}),
            ("P", "={revenue}*1.05", ed), ("R", "={power_budget}*1.05", {**ed, "tol": 1.0}), ("T", "{avg_price}", {"tol": 0.0005}),
            ("Y", "{invoices}", {}),
        ):
            add("power", f"{c}{r}", m, e, **kw)
        r = 160 + m
        for c, e in (
            ("C", "{mof_kwh}"), ("D", "{mall_kwh}"), ("F", "={acb1}-{pub_hotel}"), ("G", "{tenant_mgl}"), ("H", "{tenant_mel}"),
            ("I", "={cht}+{twm}"), ("J", "{ev_kwh}"), ("M", "{thai_raw_kwh}"), ("N", "{acmp1}"), ("O", "={wash}+{esp}"),
            ("P", "{ac_box}"), ("S", "{acmp2_thai}"),
        ):
            add("power", f"{c}{r}", m, e, tol=1.0 if c == "D" else 0.51)
        c = AC_COLS[m - 1]
        add("ac", f"{c}48", m, "{avg_temp}", policy="edited", tol=0.05)
        add("ac", f"{c}50", m, "={acmp1}-" + f"{c}57")
        add("ac", f"{c}57", m, "{ac_box}")
        add("ac", f"{c}58", m, "{esp}")
        add("ac", f"{c}59", m, "{wash}")
        add("rate", f"C{2 + m}", m, "={p_total}/1.05")
        add("rate", f"D{2 + m}", m, "={fee_mall}/1.05", tol=1.5)
        add("rate", f"E{2 + m}", m, "{power_budget}", policy="edited")
        add("rate", f"G{2 + m}", m, "={chiller}+{tp_fee}")
        add("rate", f"C{18 + m}", m, "={w_total}/1.05")
        add("rate", f"D{18 + m}", m, "=({claim_mall}+{claim_thai})/1.05", tol=1.0)
        add("rate", f"E{18 + m}", m, "{water_budget}", policy="edited")
        add("rate", f"G{18 + m}", m, "=({tw_fee}-{tw_thai_fee})+{tw_thai_fee}", tol=1.0)
        c = SUM_COLS[m - 1]
        for row, e, kw in (
            (1, "{revenue_budget}", ed), (2, "{revenue}", ed), (3, "{chiller}", {}), (4, "{tw_fee}", {}), (5, "{tp_fee}", {}),
            (6, "{water_budget}", ed), (8, "{w_total}", {}), (9, "{w_kwh}", {}), (10, "{occupancy}", {**ed, "tol": 0.0005}),
            (15, "{w_mall_kwh}", {}), (16, "{w_thai_kwh}", {}), (17, "={w_mall_use}+{w_thai_use}", {"tol": 2.5}),
            (31, "{power_budget}", ed), (33, "{avg_temp}", {**ed, "tol": 0.05}), (34, "{acb3}", {}), (35, "{thai_kwh}", {}),
            (36, "{ahr4}", {}), (37, "{harf4}", {"tol": 1.0}), (39, "{pub_hotel}", {}), (40, "{acmp2}", {}), (48, "{hotel_revenue}", ed),
            (49, "{occupancy}", {**ed, "tol": 0.0005}), (51, "{acb1}", {}), (53, "{acmp1}", {}), (54, "{wash}", {}), (55, "{esp}", {}),
            (61, "{avg_price}", {"tol": 0.0005}), (62, "{avg_price_basic}", {"tol": 0.006}), (63, "{fee_mall_basic}", {"tol": 0.6}),
            (67, "{pf_adjust}", {}), (69, "{price_adjust}", {}), (76, "{b1tel}", {}), (77, "{b4fp}", {}), (78, "{b4cw}", {}),
            (79, "{b4cp}", {}), (80, "{b4rw}", {}), (81, "{b1cs}", {}),
        ):
            add("summary", f"{c}{row}", m, e, **kw)
    return out


SPECS = _specs()
# 空調表右側的最低／最高／夏季平均：附件為寫死數字，依同列月份值重算
STATS = {"R49": ("min", 48), "S49": ("max", 48), "U49": ("summer", 48), "R50": ("min", 60), "S50": ("max", 60), "U50": ("summer", 60)}
ALL = "*"   # 佇列中代表所有年度


# ── 新年度（2027 年起，2026-12-31 Samuel：版型與公式沿用 2026 年，與前一年比較） ───────────────
# 水費、電費、空調：在同一張工作表下方接新區段；代扣率、水電費：每年一張工作表，代號為 rate_2027 這種格式。
# 2026 年各月寫法不一致的公式，新年度一律採 12 月的寫法。
STACKS: dict[str, tuple[tuple[int, int, int, int], ...]] = {   # sheet → (2026 起列, 迄列, 2027 位移, 之後每年位移)
    "water": ((67, 82, 100, 36), (149, 164, 36, 36)),
    "power": ((67, 82, 110, 38), (157, 173, 38, 38)),
    "ac": ((48, 60, 15, 15),),
}
_MONTH_ROWS = {"water": (70, 151), "power": (70, 161)}   # 各區段 1 月的列
_YEARLY = ("rate", "summary")
_YEARLY_TITLE = {"rate": "{y}水電代扣率 ", "summary": "{y}水電費 "}


def sheet_key(base: str, year: int) -> str:
    return f"{base}_{year}" if base in _YEARLY and year > YEAR else base


def _parse_key(sheet: str) -> tuple[str, int]:
    base, _, y = sheet.partition("_")
    return base, int(y) if y else YEAR


def sheet_title(sheet: str) -> str:
    base, y = _parse_key(sheet)
    return _YEARLY_TITLE[base].format(y=y) if y > YEAR else SHEETS[base]


def _shift(block: tuple[int, int, int, int], year: int) -> int:
    return 0 if year == YEAR else block[2] + block[3] * (year - YEAR - 1)


@lru_cache(maxsize=100000)
def _home(sheet: str, cell: str) -> tuple[str, str, int]:
    """任何年度的格 → (工作表, 對應的 2026 年格, 年度)；歷年附件的格原樣回傳、年度為 2026。"""
    base, year = _parse_key(sheet)
    if base in _YEARLY:
        return base, cell, year
    r, c = split(cell)
    for b in STACKS[base]:
        k = (r - b[0] - b[2]) // b[3]
        if k >= 0 and r - b[2] - b[3] * k <= b[1]:
            return base, f"{get_column_letter(c)}{r - b[2] - b[3] * k}", YEAR + 1 + k
    return base, cell, YEAR


def _move_rows(text: str, fn) -> str:
    """公式中每個儲存格參照的列號改成 fn(列號)。"""
    return re.sub(r"(\$?[A-Z]{1,3}\$?)(\d+)(?![\d(])", lambda m: f"{m[1]}{fn(int(m[2]))}", text)


def _row_in(sheet: str, year: int):
    """2026 年區段的列 → 該年度的列。"""
    def fn(q: int) -> int:
        for b in STACKS[sheet]:
            if b[0] <= q <= b[1]:
                return q + _shift(b, year)
        return q
    return fn


def _month_formula(sheet: str, text: str, month: int, year: int) -> str:
    """2026 年 12 月的公式 → 該年某月；1 月的「上月」指向前一年 12 月。"""
    def fn(q: int) -> int:
        for first in _MONTH_ROWS[sheet]:
            if first <= q <= first + 11:
                m = q - first - 11 + month
                return _row_in(sheet, year)(first + m - 1) if m >= 1 else _row_in(sheet, year - 1)(first + 11)
        return _row_in(sheet, year)(q)
    return _move_rows(text, fn)


@lru_cache(maxsize=None)
def year_specs(year: int) -> dict[tuple[str, str], Spec]:
    """該年度的 Portal 輸入格。"""
    if year == YEAR:
        return SPECS
    out: dict[tuple[str, str], Spec] = {}
    for (sheet, cell), sp in SPECS.items():
        key, at, expr = sheet_key(sheet, year), cell, sp.expr
        if sheet in STACKS:
            at, expr = _move_rows(cell, _row_in(sheet, year)), _move_rows(expr, _row_in(sheet, year))
        out[(key, at)] = Spec(key, at, f"{year}{sp.period[4:]}", expr, policy=sp.policy, tol=sp.tol)
    for m in range(1, 13):   # 基本電費：2026 年為手填常數，新年度用台電帳單的基本電費
        key, at = sheet_key("summary", year), f"{SUM_COLS[m - 1]}{71 if 6 <= m <= 9 else 72}"
        out[(key, at)] = Spec(key, at, f"{year}-{m:02d}", "{p_basic}", tol=0.6)
    return out


# 前一年資料：(基本表, 新年度的列, 前一年表的列)；代扣率為 J/K 欄 ← C/D 欄
_CARRY_SUMMARY = [(83, 74), *((r, r - 9) for r in range(85, 91)), (93, 83), (94, 84), *((r, r - 10) for r in range(95, 101)),
                  (103, 94), *((r, r - 9) for r in range(104, 110))]


def carry_cells(base: str) -> list[tuple[str, str]]:
    if base == "rate":
        return [(f"{a}{r}", f"{b}{r}") for a, b in (("J", "C"), ("K", "D")) for r in (*range(3, 15), *range(19, 31))]
    return [(f"{c}{a}", f"{c}{b}") for a, b in _CARRY_SUMMARY for c in SUM_COLS]


def _year_formulas(year: int) -> dict[tuple[str, str], str]:
    """新年度統一寫法（2026 年各月不一致、或寫死月數的公式）。"""
    out: dict[tuple[str, str], str] = {}
    a, b = (_row_in("power", year)(r) for r in (70, 161))
    for i in range(12):   # KPO 三欄：附件 2026 年誤引用 2023 年的比率欄，新年度用當年平均單價
        out[("power", f"X{b + i}")] = f"=K{b + i}*U{a + i}"
        out[("power", f"Y{b + i}")] = f"=(N{b + i}+O{b + i}+S{b + i})*U{a + i}"
        out[("power", f"Z{b + i}")] = f"=(G{b + i}+H{b + i})*U{a + i}"
    k = sheet_key("summary", year)
    for c in SUM_COLS:
        out.update({(k, f"{c}{r}"): f for r, f in (
            (11, f"={c}9-{c}14"), (29, f"=({c}17+{c}24+{c}25)/{c}14"), (45, f"={c}71+{c}72-{c}63"), (47, f"={c}44+{c}45+{c}46"),
            (57, f"={c}41"), (66, f"={c}60*{c}61+{c}63+{c}68"), (84, f"={c}91"))})
    for r in (*range(75, 82), *range(84, 91), *range(94, 101), *range(103, 110)):
        out[(k, f"N{r}")] = f"=SUM(B{r}:M{r})"
        out[(k, f"O{r}")] = f"=AVERAGE(B{r}:M{r})"
    out[(k, "P81")], out[(k, "P90")] = "=AVERAGE(L81:M81)", "=AVERAGE(L90:M90)"
    return out


def _year_text(base: str, cell: str, text: str, year: int) -> str:
    k = year - YEAR
    if base == "rate":
        return re.sub(r"^(11[45])年", lambda m: f"{int(m[1]) + k}年", text)
    if base == "summary":
        return re.sub(r"^20(?:2[3-6])(?=商場|Y|電費|年$|平均|\s+B4)", lambda m: str(int(m[0]) + k), text)
    if base == "power" and cell == "X158":
        return re.sub(r"^\d{4}", str(year), text)
    return text.replace(str(YEAR), str(year))


def year_rows(year: int) -> list[dict[str, Any]]:
    """新年度的版型文字與公式（不含 Portal 值），一格一列。"""
    wb = load_workbook(TEMPLATE_PATH)
    specs, fixed = year_specs(year), _year_formulas(year)
    out: dict[tuple[str, str], tuple[Optional[str], Optional[float], Optional[str]]] = {}
    for base, title in SHEETS.items():
        key = sheet_key(base, year)
        carried = {a for a, _ in carry_cells(base)} if base in _YEARLY else set()
        blocks = [(b[0], b[1]) for b in STACKS.get(base, ((1, wb[title].max_row, 0, 0),))]
        for lo, hi in blocks:
            for row in wb[title].iter_rows(min_row=lo, max_row=hi, max_col=60):
                for c in row:
                    a, r, col, month = c.coordinate, c.row, get_column_letter(c.column), None
                    at = _move_rows(a, _row_in(base, year)) if base in STACKS else a
                    first = next((f for f in _MONTH_ROWS.get(base, ()) if f <= r <= f + 11), None)
                    v = _FIX_MAP.get((base, a), (c.value,))[0]
                    if first is not None:
                        month = r - first + 1
                        last = f"{col}{first + 11}"
                        tail = _FIX_MAP.get((base, last), (wb[title][last].value,))[0]
                        if isinstance(tail, str) and tail.startswith("=") and _TOKEN.search(tail):
                            v = _month_formula(base, tail, month, year)
                        elif isinstance(v, str) or (base == "power" and col == "Y"):
                            v = None   # 抄表日、計費期間、發票等逐月資料，不沿用 2026 年
                        if (base, col) == ("water", "M") and first == 151:
                            v = days_formula(split(at)[0], year)
                    elif isinstance(v, str) and v.startswith("="):
                        v = _move_rows(v, _row_in(base, year)) if base in STACKS else v
                    elif isinstance(v, str):
                        v = _year_text(base, a, v, year)
                    if (key, at) in fixed:
                        v = fixed[(key, at)]
                    elif (key, at) in specs or a in carried:
                        v = None
                    elif base == "power" and a == "A158":
                        v = year
                    elif base == "ac" and a in ("R49", "S49", "T49", "U49", "R50", "S50", "U50"):
                        v = None
                    elif base == "summary" and (r in (30, 46, 70, 71, 72) and col in SUM_COLS or a in ("Q81", "Q90")):
                        v = None
                    if v is None:
                        continue
                    if isinstance(v, str) and v.startswith("="):
                        out[(key, at)] = (guard(v), None, None)
                    elif isinstance(v, (int, float)):
                        out[(key, at)] = (None, float(v), None)
                    else:
                        out[(key, at)] = (None, None, str(v))
    for k in specs:   # 先建立空白的 Portal 格，月份存在代表該年度已建立
        out.setdefault(k, (None, None, None))
    return [{"sheet": s, "cell": a, "formula": f, "value_num": n, "value_text": t,
             "period": specs[(s, a)].period if (s, a) in specs else None, "source": "attachment", "note": None}
            for (s, a), (f, n, t) in out.items()]


def active_years(db: Session) -> list[int]:
    q = db.query(func.substr(Cell.period, 1, 4)).filter(Cell.period.isnot(None)).distinct()
    return sorted({YEAR} | {int(y) for (y,) in q})


def _has_data(db: Session, year: int) -> bool:
    return any(db.query(m.id).filter(m.period.like(f"{year}-%")).first() is not None
               for m in (M.UtilitySession, M.UtilityBill, M.UtilityMonthlyInput, M.UtilityEvDaily))


def ensure_years(db: Session, periods: set[str]) -> list[int]:
    """需要時建立新年度（該年已有抄表、帳單或輸入資料）；回傳已建立的年度。"""
    have = active_years(db)
    top = max((int(p[:4]) for p in periods if p != ALL), default=YEAR)
    top = max((y for y in range(max(have) + 1, top + 1) if _has_data(db, y)), default=max(have))
    for y in range(max(have) + 1, top + 1):
        db.add_all(Cell(**row) for row in year_rows(y))
        db.flush()
        have.append(y)
    return have


def sheet_keys(years: list[int]) -> list[str]:
    return [*STACKS, *(sheet_key(b, y) for y in years for b in _YEARLY)]


def current_year(db: Session) -> int:
    """畫面預設年度：已有資料的最新年度，但不早於該年元旦（年底先輸入明年預算時仍顯示今年）。"""
    return max(y for y in active_years(db) if y <= max(YEAR, date.today().year))


def _tenant_anomalies(db: Session, year: int = YEAR) -> dict[tuple[str, str], list[str]]:
    """專櫃電（不含泰市場）讀數異常的月份：{(period, MGL|MEL): [錶名]}。用量為負、超過 6 萬度，或超過該錶全年中位數 5 倍（且逾 1 萬度）。"""
    use: dict[tuple[str, str], dict[str, float]] = {}
    for p in (f"{y}-{m:02d}" for y in range(max(YEAR, year - 1), year + 1) for m in range(1, 13)):   # 新年度月份少，連同前一年取中位數
        try:
            segs = S.build_calc_input(db, p).tenant_segments
        except Exception:  # 該月沒有任何抄表場次
            continue
        for g in segs:
            if not g.is_thai:
                d = use.setdefault((g.phase, g.meter_code), {})
                d[p] = d.get(p, 0.0) + float(g.usage or 0.0)
    out: dict[tuple[str, str], list[str]] = {}
    for (phase, code), d in use.items():
        pos = [v for v in d.values() if 0 < v < 60000]
        med = statistics.median(pos) if pos else 0.0
        for p, v in d.items():
            if v < 0 or v > 60000 or (v > 10000 and med and v > 5 * med):
                out.setdefault((p, phase), []).append(f"{code.split(':')[1]}（{v:,.0f} 度）")
    return out


def portal_values(db: Session, period: str) -> dict[str, Optional[float]]:
    """一個月的 Portal 值；來源資料未輸入時為 None，不當成 0。

    台電／台水帳單輸入前，該月電／水的格一律不寫：只有期中抄表時，公區度數等公式會算出負數。"""
    c = db.query(M.UtilityClose).filter(M.UtilityClose.period == period, M.UtilityClose.status == "closed").first()
    if c and c.result:
        node = {k: v.get("value") for k, v in c.result.items()}
    else:
        node = {k: n.value for k, n in S.run_calc(db, period).items()}
    inp = {r.key: S.f(r.value_num) for r in db.query(M.UtilityMonthlyInput).filter(M.UtilityMonthlyInput.period == period)}
    power, water = S.get_bill(db, period, "power") or {}, S.get_bill(db, period, "water") or {}
    has_power = any((t.get("kwh") or 0) for t in power.get("tou") or [])
    has_water = bool(water.get("total"))

    def n(key: str, ok: bool = True) -> Optional[float]:
        v = node.get(key)
        return float(v) if ok and isinstance(v, (int, float)) and v != 0 else None

    def b(bill: dict, key: str) -> Optional[float]:
        v = S.f(bill.get(key))
        return v if v else None

    ratio = n("cal2.thai") / n("cal2.thai_raw") if has_power and n("cal2.thai") and n("cal2.thai_raw") else None
    occ = inp.get("occupancy")
    v: dict[str, Optional[float]] = {
        "w_total": b(water, "total"), "w_kwh": b(water, "kwh"),
        "claim_mall": n("claim.water_mall", has_water), "claim_thai": n("claim.water_thai", has_water),
        "w_mall_kwh": n("w.mall_kwh", has_water), "w_thai_kwh": n("w.thai_kwh", has_water),
        "w_mall_use": n("w.mall_use_fee", has_water),
        "tw_kwh": n("tw.kwh", has_water), "tw_thai_fee": n("tw.thai_charge", has_water),
        "tw_fee": inp.get("tenant_water_fee_reported"), "tp_fee": inp.get("tenant_power_fee_reported"), "chiller": inp.get("chiller_fee"),
        "thai_ac_fee": inp.get("thai_other_fee"), "thai_power_fee": n("tenant.thai_fee", has_power),
        "p_total": b(power, "total_amount"), "p_basic": b(power, "basic_fee"), "mof_kwh": n("bill.mof_kwh", has_power),
        "fee_mall": n("fee.mall", has_power), "fee_mall_basic": n("fee.mall_basic", has_power),
        "avg_price": n("bill.avg_price", has_power), "avg_price_basic": n("an.avg_price_with_basic", has_power),
        "pf_adjust": n("bill.pf_adjust", has_power), "price_adjust": n("bill.price_adjust", has_power),
        "mall_kwh": n("b.mall_kwh", has_power), "acb1": n("b.acb1", has_power), "acb3": n("b.acb3", has_power),
        "acmp1": n("b.acmp1", has_power), "acmp2": n("b.acmp2", has_power), "acmp2_thai": n("b.acmp2_thai", has_power),
        "wash": n("b.wash", has_power), "esp": n("b.esp", has_power), "thai_kwh": n("b.thai", has_power),
        "pub_hotel": n("b.pub_hotel", has_power), "tenant_mgl": n("tenant.mgl", has_power), "tenant_mel": n("tenant.mel", has_power),
        "thai_raw_kwh": n("tenant.thai_kwh", has_power), "cht": n("ext.cht_kwh", has_power), "twm": n("ext.twm_kwh", has_power),
        "ev_kwh": n("ev.kwh", has_power), "ac_box": n("ac.box_total", has_power),
        "revenue": inp.get("revenue_actual"), "revenue_budget": inp.get("revenue_budget"), "hotel_revenue": inp.get("hotel_revenue"),
        "power_budget": inp.get("power_budget"), "water_budget": inp.get("water_budget"), "invoices": inp.get("invoice_count"),
        "avg_temp": inp.get("avg_temp"), "occupancy": None if occ is None else (occ / 100 if occ > 1.5 else occ),
        **{k.lower(): n(f"usage.{k}", has_power) for k in ("B1TEL", "B4FP", "B4CW", "B4CP", "B4RW", "B1CS")},
    }
    for key, code in (("ahr4", "4AHR"), ("harf4", "4HARF")):
        u = n(f"usage.{code}")
        v[key] = None if u is None or ratio is None else round(u * ratio)
    v["w_thai_use"] = None if v["claim_thai"] is None or v["w_thai_kwh"] is None else v["claim_thai"] - 5.5 * v["w_thai_kwh"]
    for k in ("w_mall_use", "w_thai_use"):
        v[k] = None if v[k] is None else round(v[k])
    return v


# ── 公式計算（只需四則、百分比、SUM、AVERAGE、MIN、MAX；五張表都沒有跨表引用） ─────────────────
class XlError(Exception):
    pass


_TOKEN = re.compile(r"\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)|\$?([A-Z]{1,3})\$?(\d+)(?!\()")
_CELL_RE = re.compile(r"([A-Z]+)(\d+)")


def split(cell: str) -> tuple[int, int]:
    m = _CELL_RE.fullmatch(cell)
    return int(m[2]), column_index_from_string(m[1])


@lru_cache(maxsize=20000)
def _compiled(formula: str):
    if "#REF!" in formula:
        raise XlError("#REF!")
    s = _TOKEN.sub(lambda m: f"R({m[2]},{column_index_from_string(m[1])},{m[4]},{column_index_from_string(m[3])})" if m[1]
                   else f'C("{m[5]}{m[6]}")', formula[1:].strip())
    s = re.sub(r"(\d+(?:\.\d+)?)%", r"(\1/100)", s)
    return compile(s.lstrip("+"), "<cell>", "eval")


class Evaluator:
    """cells：儲存格 → (公式, 數字, 文字)。"""

    def __init__(self, cells: dict[str, tuple[Optional[str], Optional[float], Optional[str]]], sheet: str = ""):
        self.cells, self.cache, self.busy, self.sheet = cells, {}, set(), sheet
        fns = {"SUM": lambda *a: sum(self._nums(a)), "MIN": lambda *a: min(self._nums(a), default=0),
               "MAX": lambda *a: max(self._nums(a), default=0), "AVERAGE": self._avg}
        self.ns = {"__builtins__": {}, "C": self._c, "R": self._r, **fns}

    def _avg(self, *a):
        x = self._nums(a)
        if not x:
            raise XlError("#DIV/0!")
        return sum(x) / len(x)

    def _nums(self, args) -> list[float]:
        return [x for a in args for x in (a if isinstance(a, list) else [a]) if isinstance(x, (int, float))]

    def _c(self, cell: str) -> float:
        v = self.value(cell)
        if v is None:
            return 0.0
        if isinstance(v, str):
            raise XlError(v if v.startswith("#") else "#VALUE!")
        return v

    def _r(self, r1, c1, r2, c2) -> list:
        out = []
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                v = self.value(f"{get_column_letter(c)}{r}")
                if isinstance(v, str) and v.startswith("#"):
                    raise XlError(v)
                out.append(v)
        return out

    def value(self, cell: str) -> Any:
        if cell in self.cache:
            return self.cache[cell]
        c = self.cells.get(cell)
        if c is None:
            return None
        f, num, text = c
        if not f:
            return num if num is not None else text
        if self.sheet == "water" and (day := _day_cell(cell)):
            return bill_days(self.value(f"K{day[0]}"), day[1])
        safe = f.startswith("=IFERROR(") and f.endswith(',"")')
        if safe:
            f = "=" + f[len("=IFERROR("):-len(',"")')]
        if cell in self.busy:
            return "#REF!"
        self.busy.add(cell)
        try:
            v = float(eval(_compiled(f), self.ns))  # noqa: S307 — 公式只來自版型與本檔的 SPECS，不接受使用者輸入
        except XlError as e:
            v = str(e)
        except ZeroDivisionError:
            v = "#DIV/0!"
        finally:
            self.busy.discard(cell)
        if safe and isinstance(v, str):
            v = ""
        self.cache[cell] = v
        return v


def _tuple(c: Cell) -> tuple[Optional[str], Optional[float], Optional[str]]:
    return c.formula, c.value_num, c.value_text


# ── 匯入附件（migration 使用） ───────────────────────────────────────────────────────────
def seed_rows() -> list[dict[str, Any]]:
    """版型 → 每格一列（套用 FORMULA_FIXES，公式已算出值）。"""
    wb = load_workbook(TEMPLATE_PATH)
    rows: list[dict[str, Any]] = []
    for key, title in SHEETS.items():
        cells: dict[str, tuple] = {}
        for row in wb[title].iter_rows():
            for c in row:
                v = c.value
                if (key, c.coordinate) in _FIX_MAP:
                    v = _FIX_MAP[(key, c.coordinate)][0]
                if key == "water" and c.coordinate in DAY_CELLS:
                    v = days_formula(*DAY_CELLS[c.coordinate])
                if (key, c.coordinate) in CLEARED:   # 留一列空白，匯出時才會清掉版型上的文字
                    cells[c.coordinate] = (None, None, None)
                    continue
                if v is None:
                    continue
                if isinstance(v, str) and v.startswith("="):
                    cells[c.coordinate] = (guard(v), None, None)
                elif isinstance(v, (int, float)):
                    cells[c.coordinate] = (None, float(v), None)
                else:
                    cells[c.coordinate] = (None, None, str(v))
        ev = Evaluator(cells, key)
        for coord, (f, num, text) in cells.items():
            if f:
                v = ev.value(coord)
                num, text = (None, v) if isinstance(v, str) else (v, None)
            sp = SPECS.get((key, coord))
            rows.append({"sheet": key, "cell": coord, "formula": f, "value_num": num, "value_text": text,
                         "period": sp.period if sp else None, "source": "attachment",
                         "note": f"附件公式已修正：{_FIX_MAP[(key, coord)][1]}" if (key, coord) in _FIX_MAP else None})
    return rows


_ORIG = "原附件值"


# ── 寫入 Portal 值 ────────────────────────────────────────────────────────────────────────────
def sync(db: Session, periods: Optional[set[str]] = None) -> int:
    """把指定月份的 Portal 值寫入報表資料庫並重算公式；回傳異動格數。呼叫端負責 commit。"""
    if db.query(Cell.id).first() is None:
        return 0
    periods = {ALL} if periods is None else periods
    years = ensure_years(db, periods)
    want = [f"{y}-{m:02d}" for y in years for m in range(1, 13) if ALL in periods or f"{y}-{m:02d}" in periods]
    if not want:
        return 0
    cells = {(c.sheet, c.cell): c for c in db.query(Cell)}
    keys = sheet_keys(years)
    touched = sorted({int(p[:4]) for p in want})
    bad = {k: v for y in touched for k, v in _tenant_anomalies(db, y).items()}
    values = {p: portal_values(db, p) for p in want}
    evs = {k: Evaluator({c.cell: _tuple(c) for c in cells.values() if c.sheet == k}, k) for k in keys}
    changed: set[tuple[str, str]] = set()

    def put(c: Cell, **kw) -> None:
        for k, v in kw.items():
            if getattr(c, k) != v:
                setattr(c, k, v)
                changed.add((c.sheet, c.cell))

    for key, sp in ((k, x) for y in touched for k, x in year_specs(y).items()):
        if sp.period not in values:
            continue
        c = cells.get(key)
        if c is not None and c.formula and key != ("ac", sp.cell) and _CELL_RE.search(c.formula):
            continue  # 附件本來就用公式引用其他格，由公式計算
        v = values[sp.period]
        phase = {"tenant_mgl": "MGL", "tenant_mel": "MEL"}.get(sp.names[0])
        odd = "、".join(bad.get((sp.period, phase), [])) if phase else ""
        if odd and sp.period[:4] == str(YEAR):
            if c is not None:
                put(c, note=f"Portal 專櫃讀數異常，保留原值：{odd}"[:300])
            continue
        content = sp.content(v)
        if content is None:
            if c is not None and c.source != "manual" and (c.value_num is not None or c.formula):
                put(c, note="Portal 尚無此月資料，保留原值")
            continue
        probe = Evaluator({**evs[sp.sheet].cells, "ZZ1": (content if content.startswith("=") else "=" + content, None, None)})
        new = probe.value("ZZ1")
        if isinstance(new, str):
            continue
        if c is None:
            c = Cell(sheet=sp.sheet, cell=sp.cell, period=sp.period, source="attachment")
            db.add(c)
            cells[key] = c
        old = evs[sp.sheet].value(sp.cell)
        empty = old is None or isinstance(old, str)
        if sp.policy == "edited" and not empty and c.source == "attachment":
            seen = c.portal_num
            if seen is None or abs(seen - new) < 1e-9:
                put(c, portal_num=new, note=f"附件值；Portal 目前為 {new:,.4g}" if sp.sheet == "ac" and abs(old - new) > sp.tol
                    else (f"附件值；Portal 目前為 {new:,.2f}" if abs(old - new) > sp.tol else None))
                continue
        if not empty and abs(old - new) <= sp.tol:   # 相符：保留附件的公式寫法
            put(c, portal_num=new, source="portal", note=f"Portal 專櫃讀數異常，請確認：{odd}"[:300] if odd
                else c.note if (c.note or "").startswith(_ORIG) else None)
            continue
        if odd:   # 新年度沒有附件值可保留，照寫 Portal 值並提醒
            note = f"Portal 專櫃讀數異常，請確認：{odd}"[:300]
        elif (c.note or "").startswith(_ORIG):
            note = c.note
        else:
            note = None if empty or c.source != "attachment" else f"{_ORIG} {old:,.6g}" if abs(old) < 1000 else f"{_ORIG} {old:,.2f}"
        if content.startswith("="):
            put(c, formula=guard(content), value_num=new, value_text=None)
        else:
            put(c, formula=None, value_num=new, value_text=None)
        put(c, portal_num=new, source="portal", note=note)

    for p in want:   # 水費計費期間：台水帳單的起訖日；手動輸入過的不覆寫
        year, month = int(p[:4]), int(p[5:])
        if year > YEAR:
            _put_dates(db, cells, put, year, month)
            continue
        key = ("water", f"K{150 + month}")
        c = cells.get(key)
        bill = S.get_bill(db, p, "water") or {}
        try:
            a, b = date.fromisoformat(bill.get("bill_from") or ""), date.fromisoformat(bill.get("bill_to") or "")
        except ValueError:
            continue
        if c is not None and c.source == "manual":
            continue
        m = _BILL_RANGE.match(c.value_text or "") if c is not None else None
        if m and tuple(map(int, m.groups())) == (a.month, a.day, b.month, b.day):
            continue
        if c is None:
            c = Cell(sheet=key[0], cell=key[1], period=p, source="attachment")
            db.add(c)
            cells[key] = c
        old = c.value_text if c.source == "attachment" else None
        put(c, value_text=f"{a.month}/{a.day}~{b.month}/{b.day}計費", source="portal", **({"note": f"{_ORIG} {old}"} if old else {}))

    by_sheet = {k: {c.cell: c for c in cells.values() if c.sheet == k} for k in keys}
    for k, cs in by_sheet.items():
        base, year = _parse_key(k)
        if year > YEAR:   # 去年同期：前一年的表已在本迴圈先算好
            prev = sheet_key(base, year - 1)
            for a, src in carry_cells(base):
                p = by_sheet[prev].get(src)
                x = p.value_num if p is not None else None
                if a not in cs:
                    if x is None:
                        continue
                    cs[a] = cells[(k, a)] = Cell(sheet=k, cell=a, source="portal")
                    db.add(cs[a])
                put(cs[a], value_num=x, source="portal", note=f"取自「{sheet_title(prev).strip()}」{src}")
        ev = Evaluator({a: _tuple(c) for a, c in cs.items()}, k)
        if k == "ac":
            for a, (kind, row) in ((_move_rows(a, _row_in("ac", y)), (s[0], _row_in("ac", y)(s[1]))) for y in years for a, s in STATS.items()):
                if a not in cs:
                    cs[a] = cells[(k, a)] = Cell(sheet=k, cell=a, source="portal")
                    db.add(cs[a])
                cols = "JKLM" if kind == "summer" else AC_COLS
                xs = [x for x in (ev.value(f"{c}{row}") for c in cols) if isinstance(x, (int, float)) and x > 0]
                if xs and a in cs and (kind != "summer" or len(xs) == 4):
                    x = {"min": min, "max": max, "summer": lambda q: sum(q) / 4}[kind](xs)
                    if cs[a].value_num is None or abs(cs[a].value_num - x) > 0.51 * (0.01 if x < 100 else 1):
                        put(cs[a], value_num=round(x, 2), source="portal")
        for a, c in cs.items():
            if c.formula:
                v = ev.value(a)
                if isinstance(v, str):
                    put(c, value_num=None, value_text=v)
                elif c.value_num is None or abs(c.value_num - v) > 1e-9:
                    put(c, value_num=v, value_text=None)
    return len(changed)


def _put_dates(db: Session, cells: dict, put, year: int, month: int) -> None:
    """新年度的計費期間與抄錶日：取自台水帳單起訖日與專櫃抄表日；手動輸入過的不覆寫。"""
    row = _row_in("water", year)
    p = f"{year}-{month:02d}"
    text: dict[tuple[str, str], str] = {}
    bill = S.get_bill(db, p, "water") or {}
    try:
        a, b = date.fromisoformat(bill.get("bill_from") or ""), date.fromisoformat(bill.get("bill_to") or "")
        t = f"{a.month}/{a.day}~{b.month}/{b.day}計費"
        text[("water", f"Q{row(69 + month)}")] = text[("water", f"K{row(150 + month)}")] = t
    except ValueError:
        pass
    for sheet, col, first in (("water", "J", 151), ("power", "W", 161)):
        d = db.query(M.UtilitySession.read_date).filter(
            M.UtilitySession.period == p, M.UtilitySession.task_type == f"tenant_{sheet}", M.UtilitySession.is_month_end.is_(True)).first()
        if d:
            text[(sheet, f"{col}{_row_in(sheet, year)(first - 1 + month)}")] = f"{d[0].month}/{d[0].day}抄錶"
    for key, t in text.items():
        c = cells.get(key)
        if c is None:
            c = cells[key] = Cell(sheet=key[0], cell=key[1], period=p, source="portal")
            db.add(c)
        if c.source != "manual":
            put(c, value_text=t, source="portal")


# ── 存檔後自動寫入：佇列＋背景執行緒 ─────────────────────────────────────────────────────
_pending: set[str] = set()
_mutex = threading.Lock()        # 保護 _pending
_run_lock = threading.Lock()     # 同一時間只有一個同步
_timer: Optional[threading.Timer] = None
_KEY = "utility_report_periods"
_PERIOD_MODELS = (M.UtilityBill, M.UtilityMonthlyInput, M.UtilityEvDaily, M.UtilityClose, M.UtilitySession)
_YEAR_MODELS = (M.UtilityMeter, M.UtilityParam, M.UtilityTenantPrice, M.UtilityTenantWaterPrice)


def _with_next(period: Optional[str]) -> set[str]:
    """抄表影響當月與次月（用量＝本月讀數－上月讀數）。"""
    if not period:
        return set()
    y, m = int(period[:4]), int(period[5:7])
    return {p for p in (period, f"{y + m // 12}-{m % 12 + 1:02d}") if p >= PERIODS[0]}


@event.listens_for(Session, "after_flush")
def _on_flush(session: Session, _ctx) -> None:
    hit: set[str] = set()
    for o in [*session.new, *session.dirty, *session.deleted]:
        if isinstance(o, _PERIOD_MODELS):
            hit |= _with_next(o.period)
        elif isinstance(o, M.UtilityReading):
            p = session.connection().execute(select(M.UtilitySession.period).where(M.UtilitySession.id == o.session_id)).scalar()
            hit |= _with_next(p)
        elif isinstance(o, _YEAR_MODELS):
            hit.add(ALL)
    if hit:
        session.info.setdefault(_KEY, set()).update(hit)


@event.listens_for(Session, "after_commit")
def _on_commit(session: Session) -> None:
    hit = session.info.pop(_KEY, None)
    if hit:
        enqueue(hit)


@event.listens_for(Session, "after_rollback")
def _on_rollback(session: Session) -> None:
    session.info.pop(_KEY, None)


def enqueue(periods: set[str]) -> None:
    """排入佇列，1.5 秒內的連續存檔合併成一次寫入。"""
    global _timer
    with _mutex:
        _pending.update(periods)
        if _timer is not None:
            _timer.cancel()
        _timer = threading.Timer(1.5, _drain_quietly)
        _timer.daemon = True
        _timer.start()


def _drain_quietly() -> None:
    try:
        drain()
    except Exception:
        log.exception("水電報表資料庫寫入失敗，下次開啟報表時會重試")


def drain() -> None:
    """做完佇列中的月份；失敗時放回佇列。"""
    with _run_lock:
        with _mutex:
            todo = set(_pending)
            _pending.clear()
        if not todo:
            return
        db = SessionLocal()
        try:
            if db.query(Cell.id).filter(Cell.source == "portal").first() is None:
                todo = {ALL}   # 匯入附件後的第一次寫入要涵蓋全年，不能只寫剛存檔的月份
            sync(db, todo)
            db.commit()
        except Exception:
            db.rollback()
            with _mutex:
                _pending.update(todo)
            raise
        finally:
            db.close()


def ensure_ready(db: Session) -> None:
    """讀取前呼叫：第一次使用先寫入 2026 全年；之後只處理尚未做完的佇列。"""
    if db.query(Cell.id).filter(Cell.source == "portal").first() is None:
        with _mutex:
            _pending.add(ALL)
    if _pending:
        drain()
        db.expire_all()


# ── 畫面 ────────────────────────────────────────────────────────────────────────────────
def check_sheet(sheet: str) -> str:
    if sheet not in SHEETS and not re.fullmatch(r"(rate|summary)_20[2-9]\d", sheet):
        raise ValueError(f"不認得的報表：{sheet}")
    return sheet


def _theme(wb) -> list[str]:
    root = ET.fromstring(wb.loaded_theme)
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    cols = []
    for el in root.find(f".//{ns}clrScheme"):
        ch = el[0]
        cols.append(ch.get("lastClr") or ch.get("val"))
    return [cols[1], cols[0], cols[3], cols[2], *cols[4:]]   # Excel 的主題色序：lt1、dk1、lt2、dk2、accent1…


def _rgb(color, theme: list[str]) -> Optional[str]:
    if color is None:
        return None
    if color.type == "rgb" and isinstance(color.rgb, str):
        base = color.rgb[-6:]
    elif color.type == "theme" and color.theme < len(theme):
        base = theme[color.theme]
    elif color.type == "indexed" and color.indexed < len(COLOR_INDEX):
        base = COLOR_INDEX[color.indexed][-6:]
    else:
        return None
    t = color.tint or 0.0
    ch = [int(base[i:i + 2], 16) for i in (0, 2, 4)]
    ch = [round(x * (1 + t)) if t < 0 else round(x + (255 - x) * t) for x in ch]
    return "#" + "".join(f"{min(255, max(0, x)):02x}" for x in ch)


def _extend(wb, base: str, years: list[int]) -> dict[str, Any]:
    """版型工作簿加上新年度：接續型複製 2026 年區段，年度型複製整張工作表。回傳 新格 → 2026 年格的原值（保留多色文字用）。"""
    src: dict[str, Any] = {}
    ws = wb[SHEETS[base]]
    for y in (y for y in years if y > YEAR):
        if base in _YEARLY:
            new = wb.copy_worksheet(ws)
            new.title = sheet_title(sheet_key(base, y))
            new.print_area = str(ws.print_area).split("!")[-1].replace("$", "")
            for row in new.iter_rows():
                for c in row:
                    if c.comment and c.coordinate != "A61":   # 其餘註解是 2026 年個別月份的說明
                        c.comment = None
            continue
        rows, merges = _row_in(base, y), [m for m in ws.merged_cells.ranges]
        for lo, hi, *_ in STACKS[base]:
            for r in range(lo, hi + 1):
                if ws.row_dimensions[r].height:
                    ws.row_dimensions[rows(r)].height = ws.row_dimensions[r].height
                for c in range(1, 61):
                    a, b = ws.cell(r, c), ws.cell(rows(r), c)
                    if a.has_style:
                        b._style = copy(a._style)
                    if a.value is not None:
                        src[b.coordinate] = a.value
            for m in merges:
                if lo <= m.min_row <= hi:
                    ws.merge_cells(start_row=rows(m.min_row), end_row=rows(m.max_row), start_column=m.min_col, end_column=m.max_col)
        ws.freeze_panes = None   # 附件的凍結窗格會擋住下方的新年度
        ws.sheet_view.selection = [Selection()]   # 凍結時的多窗格選取要一併清掉，否則 Excel 打不開
        first, last = STACKS[base][0][0], STACKS[base][-1][1]
        ws.print_area = {"water": "A{}:P{}", "power": "A{}:V{}", "ac": "B{}:U{}"}[base].format(rows(first), rows(last))
    return src


@lru_cache(maxsize=None)
def layout(sheet: str, last_year: int = YEAR) -> dict[str, Any]:
    """版型：欄寬、列高、合併、隱藏列欄與每格樣式（取自附件；新年度沿用 2026 年）。"""
    wb = load_workbook(TEMPLATE_PATH)
    base, year = _parse_key(sheet)
    years = list(range(YEAR, last_year + 1))
    extra = _extend(wb, base, years) if base in STACKS else {}
    ws = wb[SHEETS[base]]
    theme = _theme(wb)
    used = [(c.row, c.column) for row in ws.iter_rows(max_col=60) for c in row if c.value is not None]
    used += [split(a) for a in extra]
    for (s, a) in SPECS:
        if s == base:
            used.append(split(a))
    max_row, max_col = max(r for r, _ in used), max(c for _, c in used)
    styles: list[dict] = []
    index: dict[str, int] = {}
    cells: dict[str, int] = {}
    for row in ws.iter_rows(max_row=max_row, max_col=max_col):
        for c in row:
            if not c.has_style:
                continue
            st: dict[str, Any] = {}
            if c.fill.fill_type == "solid" and (bg := _rgb(c.fill.fgColor, theme)):
                st["bg"] = bg
            if (fc := _rgb(c.font.color, theme)) and fc != "#000000":
                st["color"] = fc
            if c.font.b:
                st["b"] = 1
            if c.font.sz:
                st["sz"] = c.font.sz
            if c.alignment.horizontal:
                st["h"] = c.alignment.horizontal
            if c.alignment.vertical:
                st["va"] = c.alignment.vertical
            if c.alignment.wrap_text:
                st["wrap"] = 1
            if c.number_format != "General":
                st["nf"] = c.number_format
            for side in ("top", "right", "bottom", "left"):
                sd = getattr(c.border, side)
                if sd is not None and sd.style:
                    st["bb" if side == "bottom" else side[0]] = 2 if sd.style in ("medium", "thick", "double") else 1
            k = repr(sorted(st.items()))
            if k not in index:
                index[k] = len(styles)
                styles.append(st)
            cells[c.coordinate] = index[k]
    widths, hidden_cols = {}, []
    default = ws.sheet_format.defaultColWidth or 9
    for d in ws.column_dimensions.values():
        for i in range(d.min or 0, min(d.max or 0, max_col) + 1):
            widths[i] = d.width if d.customWidth or d.width else default
            if d.hidden:
                hidden_cols.append(i)
    return {
        "max_row": max_row, "max_col": max_col,
        "widths": [round(widths.get(i, default) * 7 + 5) for i in range(1, max_col + 1)],
        "heights": {str(r): round(d.height * 4 / 3) for r, d in ws.row_dimensions.items() if d.height and r <= max_row},
        "hidden_rows": [r for r, d in ws.row_dimensions.items() if d.hidden and r <= max_row], "hidden_cols": sorted(hidden_cols),
        "merges": [[m.min_row, m.min_col, m.max_row, m.max_col] for m in ws.merged_cells.ranges if m.min_row <= max_row and m.min_col <= max_col],
        "styles": styles, "cells": cells,
    }


def _editable_region(sheet: str, cell: str) -> Optional[str]:
    """2026 年起、沒有 Portal 來源、可手動輸入的格 → 月份；其他格回傳 None。"""
    base, home, year = _home(sheet, cell)
    if year > YEAR:
        if (sheet, cell) in year_specs(year):
            return None
        p = _editable_region(base, home)
        return p and f"{year}{p[4:]}"
    r, c = split(cell)
    col = get_column_letter(c)
    if (sheet, cell) in SPECS:
        return None
    if sheet == "water" and 70 <= r <= 81 and col == "Q":
        return PERIODS[r - 70]
    if sheet == "water" and 151 <= r <= 162 and col in ("J", "K", "M"):
        return PERIODS[r - 151]
    if sheet == "power" and 70 <= r <= 81 and col in ("W", "Z"):
        return PERIODS[r - 70]
    if sheet == "power" and 161 <= r <= 172 and col == "W":
        return PERIODS[r - 161]
    if sheet == "ac" and cell == "T49":
        return PERIODS[-1]
    if sheet == "summary" and r in (18, 19, 30, 46, 68, 70, 71, 72) and col in SUM_COLS:
        return PERIODS[SUM_COLS.index(col)]
    return None


def build(db: Session, sheet: str) -> dict[str, Any]:
    ensure_ready(db)
    years = active_years(db)
    if sheet not in sheet_keys(years):
        raise ValueError(f"尚無此年度的報表：{sheet}")
    cells = db.query(Cell).filter(Cell.sheet == sheet).all()
    lay = layout(sheet, max(years))
    out, updated = {}, None
    for c in cells:
        r, col = split(c.cell)
        if col > lay["max_col"] or r > lay["max_row"]:
            continue
        d: dict[str, Any] = {"v": c.value_num if c.value_num is not None else c.value_text}
        if c.formula:
            d["f"] = c.formula
        if c.source != "attachment":
            d["s"] = c.source
        if c.note:
            d["n"] = c.note
        out[c.cell] = d
        if c.source != "attachment" and c.updated_at and (updated is None or c.updated_at > updated):
            updated = c.updated_at
    editable = [f"{get_column_letter(c)}{r}" for r in range(1, lay["max_row"] + 1) for c in range(1, lay["max_col"] + 1)
                if _editable_region(sheet, f"{get_column_letter(c)}{r}")
                and not (out.get(f"{get_column_letter(c)}{r}") or {}).get("f")
                and (out.get(f"{get_column_letter(c)}{r}") or {}).get("s") != "portal"]
    sections = [{"row": split(a)[0], "label": str(d["v"]).strip()} for a, d in out.items()
                if isinstance(d["v"], str) and re.match(r"20\d\d年.{0,8}(分析|温度)$", d["v"].strip())]
    return {
        "sheet": sheet, "title": sheet_title(sheet).strip(), "layout": lay, "cells": out, "editable": editable,
        "sections": sorted(sections, key=lambda x: x["row"]), "updated_at": updated,
        "fixes": [{"cell": c, "formula": guard(f), "why": w} for s, c, f, w in FORMULA_FIXES if s == sheet],
    }


def save_manual(db: Session, sheet: str, cell: str, value: Any, user: Optional[str]) -> str:
    """手動輸入沒有 Portal 來源的 2026 格；只接受數字或文字，不接受公式。回傳月份供呼叫端檢查月結。"""
    period = _editable_region(sheet, cell)
    if period is None:
        raise ValueError("這一格由 Portal 資料或公式產生，不能手動輸入")
    if isinstance(value, str):
        value = value.strip()
        if value[:1] in "=+@" and value:
            raise ValueError("不能輸入公式")
        try:
            value = float(value.replace(",", "")) if value else None
        except ValueError:
            pass
    c = db.query(Cell).filter(Cell.sheet == sheet, Cell.cell == cell).first()
    if c is None:
        c = Cell(sheet=sheet, cell=cell, period=period)
        db.add(c)
    elif c.formula:
        raise ValueError("這一格是公式，不能手動輸入")
    elif c.source == "portal":
        raise ValueError("這一格由 Portal 資料產生，不能手動輸入")
    if sheet not in sheet_keys(active_years(db)):
        raise ValueError("尚無此年度的報表")
    old = c.value_num if c.value_num is not None else c.value_text
    c.value_num = value if isinstance(value, float) else None
    c.value_text = value if isinstance(value, str) else None
    c.source, c.updated_by = "manual", user
    db.add(M.UtilityAuditLog(entity="report_cell", entity_id=f"{sheet}!{cell}", field=period,
                             old_value=None if old is None else str(old), new_value=None if value is None else str(value), user_name=user))
    db.flush()
    sync(db, {period})
    return period


def keep_spaces(content: bytes, charts_from: str | os.PathLike = TEMPLATE_PATH, chart_sheets: tuple[str, ...] = ()) -> bytes:
    """補回 openpyxl 存檔時漏掉的兩件事：

    - 多色文字的 xml:space="preserve"：遇到只有換行的片段，少了它 Excel 會無法開檔。
    - 圖表原始定義：openpyxl 會丟掉圖表下方的資料表，改用 charts_from 檔內的原圖表；
      chart_sheets 為依序含有整組圖表的工作表名稱，圖表參照改指向各自的工作表。
    """
    with zipfile.ZipFile(charts_from) as z:
        origin = [z.read(n) for n in sorted(n for n in z.namelist() if n.startswith("xl/charts/chart"))]
    charts = {}
    for i, title in enumerate(chart_sheets or (SHEETS["summary"],)):
        for j, data in enumerate(origin):
            charts[f"xl/charts/chart{i * len(origin) + j + 1}.xml"] = data.replace(f"'{SHEETS['summary']}'!".encode(), f"'{title}'!".encode())
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for i in src.infolist():
            data = charts.get(i.filename) or src.read(i.filename)
            if i.filename.startswith("xl/worksheets/sheet"):
                data = data.replace(b"<t>", b'<t xml:space="preserve">')
            dst.writestr(i, data)
    return out.getvalue()


# ── 匯出 ────────────────────────────────────────────────────────────────────────────────
def export_xlsx(db: Session, sheet: str) -> bytes:
    """附件版型（欄寬、合併、顏色、格式、圖表、註解）＋資料庫的值與公式；不含圖片。代扣率、水電費每年一張工作表。"""
    ensure_ready(db)
    years = active_years(db)
    if sheet not in sheet_keys(years):
        raise ValueError(f"尚無此年度的報表：{sheet}")
    base = _parse_key(sheet)[0]
    wb = load_workbook(TEMPLATE_PATH, rich_text=True)
    for key, title in SHEETS.items():
        if key != base:
            del wb[title]
    src = _extend(wb, base, years)
    keys = [sheet_key(base, y) for y in years] if base in _YEARLY else [base]
    if base == "summary":
        for key in keys[1:]:
            for ch in load_workbook(TEMPLATE_PATH)[SHEETS[base]]._charts:
                wb[sheet_title(key)].add_chart(ch)
    for key in keys:
        ws = wb[sheet_title(key)]
        if key != base:   # 複製來的 2026 年內容先清掉，只留資料庫有的格
            src = {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}
            for a in src:
                ws[a].value = None
        for c in db.query(Cell).filter(Cell.sheet == key):
            x = ws[c.cell]
            if c.formula:
                x.value = c.formula
            elif c.value_num is not None:
                v = c.value_num
                x.value = int(v) if v == int(v) else v
            elif c.value_text is None:
                x.value = None
            elif str(src.get(c.cell) or "") == c.value_text:   # 新年度與 2026 年文字相同：沿用多色文字
                x.value = src[c.cell]
            elif str(x.value or "") != c.value_text:   # 相同時不覆寫，保留儲存格內的多色文字
                x.value = c.value_text
                x.data_type = "s"
        ws.sheet_view.tabSelected = key == sheet
    wb.active = keys.index(sheet)
    wb.calculation.fullCalcOnLoad = True
    buf = io.BytesIO()
    wb.save(buf)
    return keep_spaces(buf.getvalue(), chart_sheets=tuple(sheet_title(k) for k in keys) if base == "summary" else ())
