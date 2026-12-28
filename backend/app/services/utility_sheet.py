"""
電錶記錄及費用計算 — 仿現行 Excel（2026年10月啟用新版電錶記錄及費用計算）兩張工作表。

- 版型、文字、公式：utility_sheet_template.json（由 Excel 匯出；貼圖不含；#REF! 已改為正確參照）。
- 數值：輸入格由 Portal 的抄表（/matrix）、計算節點（/calc）、帳單提供；其餘格照 Excel 公式計算。
- 這裡只實作 Excel 用到的函數：SUM、AVERAGE、MAX、IF、ROUND。ROUND 用 Excel 的四捨五入（遠離零）。
"""
from __future__ import annotations

import calendar
import json
import re
from pathlib import Path
from typing import Any, Callable, Optional

from app.services.utility_calc_service import mof_kwh_for_bill, xround

TEMPLATE_PATH = Path(__file__).with_name("utility_sheet_template.json")
SHEET_A = "202610抄錶ACB123"
SHEET_B = "202610分攤計價表"
TOKEN_RE = re.compile(r'("[^"]*")|\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)|\$?([A-Z]{1,3})\$?(\d+)')

_template: Optional[dict[str, dict[str, dict]]] = None


CT_RATIO_CELL = "C8"  # 抄錶表「*2000」倍率：改為可設定的參數格（Portal 參數 ct_ratio）


class Missing(Exception):
    """引用到缺少的抄表值：依賴它的公式格顯示「缺讀值」，不再算成 0 或 #VALUE!。"""


def template() -> dict[str, dict[str, dict]]:
    global _template
    if _template is None:
        tpl = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
        a = tpl[SHEET_A]
        # 所有寫死的 *2000 改為參照倍率格 $C$8；I8 與 C8 同值
        for c in a.values():
            if "f" in c and "*2000" in c["f"]:
                c["f"] = c["f"].replace("*2000", f"*${CT_RATIO_CELL[0]}${CT_RATIO_CELL[1:]}")
        a[CT_RATIO_CELL] = {"n": 2000}
        a["I8"] = {"f": f"=${CT_RATIO_CELL[0]}${CT_RATIO_CELL[1:]}"}
        # H26 MOF度數(台電)：不再用寫死的數字，改為 Portal 帳單 tou 度數加總（見 render）
        a["H26"] = {"n": 0}
        _template = tpl
    return _template


def _num(x: Any) -> Optional[float]:
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    return None


def _translate(formula: str) -> str:
    """Excel 公式 → Python 運算式：參照改成 C()／R()，百分比改成除以 100。"""
    s = formula[1:] if formula.startswith("=") else formula
    s = s.lstrip("+")

    def sub(m: re.Match) -> str:
        if m.group(1):
            return m.group(1)
        if m.group(2):
            return f'R("{m.group(2)}{m.group(3)}","{m.group(4)}{m.group(5)}")'
        return f'C("{m.group(6)}{m.group(7)}")'

    s = TOKEN_RE.sub(sub, s)
    s = re.sub(r"(\d+(?:\.\d+)?)%", r"(\1/100)", s)
    s = s.replace("<>", "!=")
    return s


def _col_to_n(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def _n_to_col(n: int) -> str:
    s = ""
    while n:
        n, m = divmod(n - 1, 26)
        s = chr(65 + m) + s
    return s


def _range_cells(a: str, b: str) -> list[str]:
    ca, ra = re.match(r"([A-Z]+)(\d+)", a).groups()
    cb, rb = re.match(r"([A-Z]+)(\d+)", b).groups()
    out = []
    for r in range(int(ra), int(rb) + 1):
        for c in range(_col_to_n(ca), _col_to_n(cb) + 1):
            out.append(f"{_n_to_col(c)}{r}")
    return out


class Sheet:
    """單一工作表的計算器。inputs：儲存格 → Portal 值（覆蓋模板中的常數）。"""

    def __init__(self, name: str, inputs: dict[str, Any], blank_inputs: Optional[set[str]] = None,
                 formulas: Optional[dict[str, str]] = None):
        self.name = name
        self.tpl = template()[name]
        if formulas:  # 依期間改寫的公式（不改到快取的模板）
            self.tpl = {**self.tpl, **{k: {"f": v} for k, v in formulas.items()}}
        self.inputs = inputs
        self.blank_inputs: set[str] = set(blank_inputs or ())  # 應有但缺的抄表格（Portal 沒有該筆）
        self.cache: dict[str, Any] = {}
        self.visiting: set[str] = set()
        self.errors: dict[str, str] = {}
        self.missing_inputs: set[str] = set()

    def val(self, cell: str) -> Any:
        if cell in self.cache:
            return self.cache[cell]
        if cell in self.visiting:
            return None  # 循環參照
        self.visiting.add(cell)
        try:
            v = self._compute(cell)
        finally:
            self.visiting.discard(cell)
        self.cache[cell] = v
        return v

    def _compute(self, cell: str) -> Any:
        c = self.tpl.get(cell)
        if cell in self.blank_inputs:
            return None
        if cell in self.inputs:
            return self.inputs[cell]
        if c is None:
            return None
        if "f" in c:
            try:
                expr = _translate(c["f"])
                return eval(expr, {"__builtins__": {}}, self._namespace())  # noqa: S307 — 運算式由模板產生
            except Missing:
                self.errors[cell] = "缺讀值"  # 依賴的抄表格缺值：留空並標示，不產生錯誤數字
                return None
            except Exception as e:  # 其他無法計算的情況（例如除以零）→ 空白並記錄原因
                self.errors[cell] = f"計算錯誤：{e}"
                return None
        if "t" in c:
            return c["t"]
        if "n" in c:
            self.missing_inputs.add(cell)  # 模板中的數字常數但 Portal 沒有對應值
            return None
        return None

    def _check(self, cell: str) -> Any:
        """取值；缺值或依賴的格出錯時丟出 Missing，讓上層公式整格留空。"""
        v = self.val(cell)
        if cell in self.blank_inputs or cell in self.missing_inputs or cell in self.errors:
            raise Missing(cell)
        return v

    def C(self, cell: str) -> Any:
        v = self._check(cell)
        return 0.0 if v is None else v

    def R(self, a: str, b: str) -> list[Any]:
        # 範圍加總不做部分加總：區間內有缺值就整段留空，避免少算卻看不出來
        return [self._check(x) for x in _range_cells(a, b)]

    def _namespace(self) -> dict[str, Any]:
        def nums(args: list[Any]) -> list[float]:
            out: list[float] = []
            for a in args:
                if isinstance(a, list):
                    out += [float(x) for x in a if _num(x) is not None]
                elif _num(a) is not None:
                    out.append(float(a))
            return out

        def SUM(*args: Any) -> float:
            return sum(nums(list(args)))

        def AVERAGE(*args: Any) -> float:
            xs = nums(list(args))
            return sum(xs) / len(xs) if xs else 0.0

        def MAX(*args: Any) -> float:
            xs = nums(list(args))
            return max(xs) if xs else 0.0

        def ROUND(x: Any, n: Any = 0) -> float:
            return xround(float(x or 0), int(n))

        def IF(cond: Any, a: Any = True, b: Any = False) -> Any:
            return a if cond else b

        return {"C": self.C, "R": self.R, "SUM": SUM, "AVERAGE": AVERAGE, "MAX": MAX, "ROUND": ROUND, "IF": IF}

    def all_values(self) -> dict[str, Any]:
        """計算所有模板中有公式、文字或輸入值的格。"""
        out: dict[str, Any] = {}
        for cell in self.tpl:
            out[cell] = self.val(cell)
        return out


_DATE_RE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})")


def _day(date_str: str) -> Optional[tuple[int, int, int]]:
    m = _DATE_RE.search(date_str or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def assign_slots(rows: list[dict]) -> tuple[dict[int, dict], list[dict]]:
    """依「日期」而非列序把抄表日放進 Excel 的四列（12～15）。

    - 第 15 列（月底）：本月最後一筆抄表（且不是 25 日）。
    - 第 14 列（25 日）：日期為 25 日的那筆。
    - 第 12、13 列：其餘抄表日依日期升冪放入；放不下的回傳為 unplaced。
    沒有對應抄表的列留空（之後以「缺讀值」標示），不再遞補。
    """
    dated = sorted(((d, r) for r in rows if (d := _day(r.get("date"))) is not None), key=lambda x: x[0])
    slots: dict[int, dict] = {}
    used: set[int] = set()
    if dated:
        end_idx = len(dated) - 1
        if dated[end_idx][0][2] != 25:
            slots[15] = dated[end_idx][1]
            used.add(end_idx)
    for i, (d, r) in enumerate(dated):
        if i not in used and d[2] == 25:
            slots[14] = r
            used.add(i)
            break
    rest = [r for i, (_, r) in enumerate(dated) if i not in used]
    for row_no, r in zip((12, 13), rest):
        slots[row_no] = r
    unplaced = rest[2:]
    return slots, unplaced


def build_inputs_a(matrix: dict, code_by_col: dict[str, str]) -> tuple[dict[str, Any], set[str], list[dict]]:
    """抄錶工作表：第 11 列為上月月底（matrix.start），第 12～15 列依日期放入抄表日（assign_slots）。

    回傳 (inputs, blank_inputs, unplaced)。blank_inputs 為應有但 Portal 缺的格。
    """
    meter_code = {m["id"]: m["code"] for m in matrix["meters"]}
    start = matrix.get("start") or {"cells": {}}
    inputs: dict[str, Any] = {}
    blanks: set[str] = set()
    start_face = {meter_code[int(k)]: v.get("face") for k, v in start["cells"].items() if int(k) in meter_code}
    for col, code in code_by_col.items():
        if start_face.get(code) is not None:
            inputs[f"{col}11"] = start_face[code]
        else:
            blanks.add(f"{col}11")
    slots, unplaced = assign_slots(matrix.get("rows", []))
    for r in (12, 13, 14, 15):
        row = slots.get(r)
        if row is None:
            blanks.add(f"A{r}")
            blanks.update(f"{col}{r}" for col in code_by_col)
            continue
        inputs[f"A{r}"] = row["date"]
        for col, code in code_by_col.items():
            cell = row["cells"].get(str(_meter_id(matrix, code)))
            if cell is not None and cell.get("face") is not None:
                inputs[f"{col}{r}"] = cell.get("face")
            else:
                blanks.add(f"{col}{r}")
    return inputs, blanks, unplaced


def _meter_id(matrix: dict, code: str) -> Optional[int]:
    for m in matrix["meters"]:
        if m["code"] == code:
            return m["id"]
    return None


def code_columns_a() -> dict[str, str]:
    """Excel 第 10 列的代碼 → Portal 錶號；「泰市場另接」對應 THAI-EXT。"""
    row10 = template()[SHEET_A]
    out: dict[str, str] = {}
    for cell, c in row10.items():
        m = re.match(r"([A-Z]+)10$", cell)
        if m and "t" in c and _col_to_n(m[1]) > 2:
            code = {"泰市場另接": "THAI-EXT", "MOF": "MOF"}.get(c["t"], c["t"])
            if re.fullmatch(r"[0-9A-Za-z\-]+", code):
                out[m[1]] = code
    # 水錶欄（第 9 列標題、第 10 列沒有代碼）：總水錶、商場水錶、飯店水錶、泰市場
    out.update({"BA": "W-TOTAL", "BC": "W-MALL", "BE": "W-HOTEL", "BG": "W-THAI"})
    return out


def build_inputs_b(nodes: dict[str, Any], bill_power: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """分攤計價表：輸入格全部取自 Portal（帳單、計算節點）。nodes 為 key → 數值。"""
    inp: dict[str, Any] = {}
    tou = bill_power.get("tou") or []
    any_kwh = any(t.get("kwh") is not None for t in tou[:7])  # 有任一時段度數時，空白時段視為 0
    for i, t in enumerate(tou[:7]):
        inp[f"J{6 + i}"] = t.get("price")
        kwh = t.get("kwh")
        inp[f"K{6 + i}"] = 0 if kwh is None and any_kwh else kwh
    for row, code in zip(range(17, 23), ["B1TEL", "B4FP", "B4CW", "B4CP", "B4RW", "B1CS"]):
        inp[f"J{row}"] = nodes.get(f"usage.{code}")
    inp.update({
        "K28": nodes.get("b.acb1"), "M28": nodes.get("b.acb3"), "I32": nodes.get("b.cam"),
        "K30": nodes.get("b.thai"), "K31": nodes.get("b.acmp1"), "M31": nodes.get("b.acmp2"),
        "K32": nodes.get("b.wash"), "K33": nodes.get("b.esp"), "K34": nodes.get("b.acmp2_thai"),
        "J39": bill_power.get("basic_fee"), "J45": bill_power.get("pf_adjust"),
        "J47": bill_power.get("price_adjust"), "J51": bill_power.get("ebill_deduct"),
    })
    # 電子帳單扣減：總額－商場－飯店（Portal 參數 ebill_mall、ebill_hotel；預設 -6、-4）
    em = params.get("ebill_mall")
    eh = params.get("ebill_hotel")
    em = -6.0 if em is None else float(em)
    eh = -4.0 if eh is None else float(eh)
    inp.update({"D51": bill_power.get("ebill_deduct"), "E51": em, "F51": eh, "K51": em, "L51": eh})
    return inp


def period_formulas_b(params: dict[str, Any]) -> dict[str, str]:
    """分攤計價表：樣板寫死 10 月的公式改依參數（與計算引擎 fee.hotel_basic／fee.mall_basic／b.tail 一致）。

    樣板原本固定「夏月、非夏月各半」且夏月基本電費寫死 391,300，其他月份商場＋飯店會多於帳單。
    """
    def p(key: str, default: float) -> str:
        v = params.get(key)
        return f"{float(default if v is None else v):g}"

    w = p("summer_weight", 0.0)
    hk, hf = p("hotel_contract_kw", 1200), p("hotel_basic_factor", 0.65)
    out = {
        "P40": f"={hk}*{p('basic_price_nonsummer', 166.9)}*{hf}",
        "P42": f"={hk}*{p('basic_price_summer', 223.6)}*{hf}",
        "Q40": "=J39-P40",
        "Q42": "=J39-P42",
        "P44": f"=P40*(1-{w})+P42*{w}",
        "Q44": "=J39-P44",
        "R43": f"=Q40*(1-{w})+Q42*{w}",
    }
    # 度數尾差：樣板固定「-1」，改為 計費度數－飯店（或不扣）
    if str(params.get("power_tail_to") or "mall") == "mall":
        out["K35"] = "=K13-M35"
    return out


def sheet_title(name: str, period: Optional[str]) -> str:
    """匯出工作表名稱依期間：202610抄錶ACB123 → 202611抄錶ACB123（樣板公式不參照工作表名稱，可安全改名）。"""
    if not period:
        return name
    return name.replace("202610", period.replace("-", "")[:6], 1)


def month_texts(period: str) -> dict[str, dict[str, str]]:
    """樣板中寫死的月份文字（Excel 10 月版）依期間改寫：標題日期、計費區間、電價適用期間。"""
    y, m = int(period[:4]), int(period[5:7])
    last = calendar.monthrange(y, m)[1]
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    plast = calendar.monthrange(py, pm)[1]
    a = {"A10": f"{y}/{m}", "A11": f"{py}/{pm}/{plast}"}
    a.update({c: f"{m}/1-{m}/{last}" for c in ("C25", "C32", "C40", "C48")})
    a.update({c: f"{last}天" for c in ("C26", "C34", "C41")})
    b = {"C3": f"商場{m}月份 電費", "I3": f"商場{m}月份 電費"}
    if m != 10:  # 10 月版的電價說明（10/1~10/15 夏季）保留原文
        season = "夏季" if 6 <= m <= 9 else "非夏月"
        tariff = f"{y - 1911}年{m}月\n{season} {m}/1~{m}/{last}"
        b.update({"C38": tariff, "I38": tariff})
    return {SHEET_A: a, SHEET_B: b}


def render(nodes: dict[str, Any], bill_power: dict[str, Any], matrix: dict, params: dict[str, Any],
           period: Optional[str] = None) -> dict[str, Any]:
    """回傳兩張表每一格的值（數字或文字）與公式；無法對應的輸入格列在 missing。"""
    a_inputs, a_blanks, unplaced = build_inputs_a(matrix, code_columns_a())
    ratio = params.get("ct_ratio")
    ratio = 2000.0 if ratio is None else float(ratio)
    a_inputs[CT_RATIO_CELL] = ratio
    a_inputs["I8"] = ratio
    # H26 MOF度數(台電) = 台電電費帳單前 7 個時段的度數加總；缺任一時段度數則標示缺讀值，不算錯誤數字
    mof = mof_kwh_for_bill(bill_power)
    if mof is not None:
        a_inputs["H26"] = mof
    else:
        a_blanks.add("H26")
    b_inputs = build_inputs_b(nodes, bill_power, params)
    sa = Sheet(SHEET_A, a_inputs, a_blanks)
    sb = Sheet(SHEET_B, b_inputs, formulas=period_formulas_b(params))
    out: dict[str, Any] = {"sheets": {}, "missing": {}, "errors": {}, "unplaced": [
        {"date": r.get("date")} for r in unplaced]}
    for name, sh in ((SHEET_A, sa), (SHEET_B, sb)):
        vals = sh.all_values()
        cells: dict[str, Any] = {}
        for cell, c in sh.tpl.items():
            if cell in sh.blank_inputs or (cell in sh.missing_inputs) or (("n" in c) and vals.get(cell) is None):
                cells[cell] = {"v": None, "missing": True, "f": None}
                continue
            if cell in sh.errors:  # 公式因缺讀值或計算錯誤而留空：標示原因
                cells[cell] = {"v": None, "f": c.get("f"), "t": None, "err": sh.errors[cell]}
                continue
            cells[cell] = {"v": vals.get(cell), "f": c.get("f"), "t": c.get("t") if "f" not in c else None}
        if period:
            for cell, text in month_texts(period).get(name, {}).items():
                if cell in cells:
                    # C3、C32、C38 等是參照格（=I3、=C25）：值在改寫前就算好了，需連公式一起換成文字
                    cells[cell] = {"v": text, "f": None, "t": text}
        out["sheets"][name] = cells
        out["missing"][name] = sorted(sh.missing_inputs | sh.blank_inputs | {k for k, v in cells.items() if v.get("missing")})
        out["errors"][name] = sh.errors
    return out
