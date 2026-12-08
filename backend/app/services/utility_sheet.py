"""
電錶記錄及費用計算 — 仿現行 Excel（2026年10月啟用新版電錶記錄及費用計算）兩張工作表。

- 版型、文字、公式：utility_sheet_template.json（由 Excel 匯出；貼圖不含；#REF! 已改為正確參照）。
- 數值：輸入格由 Portal 的抄表（/matrix）、計算節點（/calc）、帳單提供；其餘格照 Excel 公式計算。
- 這裡只實作 Excel 用到的函數：SUM、AVERAGE、MAX、IF、ROUND。ROUND 用 Excel 的四捨五入（遠離零）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Optional

from app.services.utility_calc_service import xround

TEMPLATE_PATH = Path(__file__).with_name("utility_sheet_template.json")
SHEET_A = "202610抄錶ACB123"
SHEET_B = "202610分攤計價表"
TOKEN_RE = re.compile(r'("[^"]*")|\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)|\$?([A-Z]{1,3})\$?(\d+)')

_template: Optional[dict[str, dict[str, dict]]] = None


def template() -> dict[str, dict[str, dict]]:
    global _template
    if _template is None:
        _template = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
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

    def __init__(self, name: str, inputs: dict[str, Any]):
        self.name = name
        self.tpl = template()[name]
        self.inputs = inputs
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
        if cell in self.inputs:
            return self.inputs[cell]
        if c is None:
            return None
        if "f" in c:
            try:
                expr = _translate(c["f"])
                return eval(expr, {"__builtins__": {}}, self._namespace())  # noqa: S307 — 運算式由模板產生
            except Exception as e:  # 公式無法計算（例如除以零、缺值）→ 空白
                self.errors[cell] = str(e)
                return None
        if "t" in c:
            return c["t"]
        if "n" in c:
            self.missing_inputs.add(cell)  # 模板中的數字常數但 Portal 沒有對應值
            return None
        return None

    def C(self, cell: str) -> Any:
        v = self.val(cell)
        return 0.0 if v is None else v

    def R(self, a: str, b: str) -> list[Any]:
        return [self.val(x) for x in _range_cells(a, b)]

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


def build_inputs_a(matrix: dict, code_by_col: dict[str, str]) -> dict[str, Any]:
    """抄錶工作表：第 11 列為上月月底（matrix.start），第 12～15 列為本月抄表日（matrix.rows 依序）。"""
    meter_code = {m["id"]: m["code"] for m in matrix["meters"]}
    start = matrix.get("start") or {"cells": {}}
    inputs: dict[str, Any] = {}
    start_face = {meter_code[int(k)]: v.get("face") for k, v in start["cells"].items() if int(k) in meter_code}
    rows = matrix.get("rows", [])[:4]
    for col, code in code_by_col.items():
        if code in start_face:
            inputs[f"{col}11"] = start_face[code]
    for i, row in enumerate(rows):
        r = 12 + i
        inputs[f"A{r}"] = row["date"]
        for col, code in code_by_col.items():
            cell = row["cells"].get(str(_meter_id(matrix, code)))
            if cell is not None:
                inputs[f"{col}{r}"] = cell.get("face")
    return inputs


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
    for i, t in enumerate(tou[:7]):
        inp[f"J{6 + i}"] = t.get("price")
        inp[f"K{6 + i}"] = t.get("kwh")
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


def render(nodes: dict[str, Any], bill_power: dict[str, Any], matrix: dict, params: dict[str, Any]) -> dict[str, Any]:
    """回傳兩張表每一格的值（數字或文字）與公式；無法對應的輸入格列在 missing。"""
    a_inputs = build_inputs_a(matrix, code_columns_a())
    b_inputs = build_inputs_b(nodes, bill_power, params)
    sa = Sheet(SHEET_A, a_inputs)
    sb = Sheet(SHEET_B, b_inputs)
    out: dict[str, Any] = {"sheets": {}, "missing": {}, "errors": {}}
    for name, sh in ((SHEET_A, sa), (SHEET_B, sb)):
        vals = sh.all_values()
        cells: dict[str, Any] = {}
        for cell, c in sh.tpl.items():
            if cell in sh.missing_inputs or (("n" in c) and vals.get(cell) is None):
                cells[cell] = {"v": None, "missing": True, "f": None}
                continue
            cells[cell] = {"v": vals.get(cell), "f": c.get("f"), "t": c.get("t") if "f" not in c else None}
        out["sheets"][name] = cells
        out["missing"][name] = sorted(sh.missing_inputs | {k for k, v in cells.items() if v.get("missing")})
        out["errors"][name] = sh.errors
    return out
