"""電錶記錄及費用計算 匯出的樣式套用：字型、底色、框線、對齊、數字格式、欄寬列高與合併儲存格。

樣式表 utility_sheet_style.json 由現行 Excel（202610 工作表）逐格抽出，與原檔外觀一致。
"""
import json
from functools import lru_cache
from pathlib import Path

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color

_PATH = Path(__file__).with_name("utility_sheet_style.json")


@lru_cache(maxsize=1)
def _load() -> dict:
    return json.loads(_PATH.read_text(encoding="utf-8"))


def _color(d):
    if not d:
        return None
    if "rgb" in d:
        return Color(rgb=d["rgb"])
    if "theme" in d:
        return Color(theme=d["theme"], tint=d.get("tint", 0))
    if "indexed" in d:
        return Color(indexed=d["indexed"])
    return None


def _font(d: dict) -> Font:
    return Font(name=d.get("name"), sz=d.get("sz"), b=d.get("b", False), i=d.get("i", False),
                u=d.get("u"), color=_color(d.get("color")))


def _fill(d: dict) -> PatternFill:
    return PatternFill(fill_type=d.get("type"), fgColor=_color(d.get("fg")) or Color(rgb="00000000"))


def _border(d: dict) -> Border:
    def side(k):
        s = d.get(k)
        return Side(style=s["style"], color=_color(s.get("color"))) if s else Side()
    return Border(left=side("left"), right=side("right"), top=side("top"), bottom=side("bottom"))


def _align(d: dict) -> Alignment:
    return Alignment(horizontal=d.get("h"), vertical=d.get("v"), wrap_text=d.get("wrap", False),
                     indent=d.get("indent", 0))


def apply_sheet_style(ws, sheet_name: str) -> None:
    """把原 Excel 的樣式套到 ws（ws 已寫入值與公式）。"""
    spec = _load().get(sheet_name)
    if not spec:
        return
    styles = spec["styles"]
    built: dict[int, dict] = {}

    def get(idx: int) -> dict:
        if idx not in built:
            st = styles[idx]
            built[idx] = {
                "font": _font(st["font"]),
                "fill": _fill(st["fill"]) if "fill" in st else None,
                "border": _border(st["border"]) if "border" in st else None,
                "align": _align(st["align"]) if "align" in st else None,
                "nf": st.get("nf"),
            }
        return built[idx]

    for coord, idx in spec["cells"].items():
        s = get(idx)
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

    for col, width in spec["col_widths"].items():
        ws.column_dimensions[col].width = width
    for row, height in spec["row_heights"].items():
        ws.row_dimensions[int(row)].height = height
    for rng in spec["merges"]:
        ws.merge_cells(rng)
    if spec.get("zoom"):
        ws.sheet_view.zoomScale = spec["zoom"]
    if spec.get("gridlines") is not None:
        ws.sheet_view.showGridLines = spec["gridlines"]
