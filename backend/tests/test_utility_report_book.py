"""水電統計及請款附件五張表：公式計算、匯入、匯出檔（2026-12-31）。不需資料庫。"""
import io
import zipfile

import pytest
from openpyxl import load_workbook

from app.services import utility_report_book as RB


@pytest.fixture(scope="module")
def rows():
    return RB.seed_rows()


def test_seed_covers_five_sheets(rows):
    assert {r["sheet"] for r in rows} == set(RB.SHEETS)
    assert len({(r["sheet"], r["cell"]) for r in rows}) == len(rows)
    assert sum(1 for r in rows if r["formula"]) > 4000


def test_no_circular_formula(rows):
    """修正公式後不可互相引用（summary F45 與 F63 曾因此變成錯誤值）。"""
    import re
    f = {(r["sheet"], r["cell"]): r["formula"] for r in rows if r["formula"]}
    done, path = set(), set()

    def walk(k):
        if k in done or k not in f:
            return
        assert k not in path, f"循環引用：{k}"
        path.add(k)
        text = f[k].replace("$", "")
        for a, b in re.findall(r"([A-Z]{1,2}\d+)(?::([A-Z]{1,2}\d+))?", text):
            if b:
                (c1, r1), (c2, r2) = RB.split(a), RB.split(b)
                for r in range(min(r1, r2), max(r1, r2) + 1):
                    for c in range(min(c1, c2), max(c1, c2) + 1):
                        walk((k[0], f"{RB.get_column_letter(c)}{r}"))
            else:
                walk((k[0], a))
        path.discard(k)
        done.add(k)

    for k in f:
        walk(k)


@pytest.mark.parametrize("sheet", list(RB.SHEETS))
def test_layout_shape(sheet):
    lay = RB.layout(sheet)
    assert len(lay["widths"]) == lay["max_col"] and lay["styles"]


def test_template_has_no_pictures_and_keeps_charts():
    with zipfile.ZipFile(RB.TEMPLATE_PATH) as z:
        names = z.namelist()
        assert not [n for n in names if "/media/" in n or "externalLink" in n]
        charts = [n for n in names if n.startswith("xl/charts/chart")]
        assert len(charts) == 2 and all(b"dTable" in z.read(n) for n in charts)


def test_keep_spaces_marks_every_text_run():
    wb = load_workbook(RB.TEMPLATE_PATH, rich_text=True)
    buf = io.BytesIO()
    wb.save(buf)
    with zipfile.ZipFile(io.BytesIO(RB.keep_spaces(buf.getvalue()))) as z:
        for n in z.namelist():
            if n.startswith("xl/worksheets/sheet"):
                assert b"<t>" not in z.read(n)


def test_unknown_sheet():
    with pytest.raises(ValueError):
        RB.check_sheet("nope")


def test_every_cell_formula_is_guarded(rows):
    """引用其他格的公式都要包 IFERROR，且畫面上不會出現 #DIV/0! 之類的錯誤。"""
    assert not [r["cell"] for r in rows if r["formula"] and RB.guard(r["formula"]) != r["formula"]]
    assert not [(r["sheet"], r["cell"]) for r in rows if (r["value_text"] or "").startswith("#")]


@pytest.mark.parametrize("text,year,days", [
    ("1/1~1/30計費", 2026, "30天"), ("1/31~3/02計費", 2026, "31天"), ("5/30~6/30計費", 2026, "32天"),
    ("11/30~12/31計費", 2024, "32天"), ("12/30~1/31計費", 2026, "33天"), (None, 2026, ""), ("洗外牆", 2026, "")])
def test_bill_days(text, year, days):
    assert RB.bill_days(text, year) == days


def test_water_days_from_period_text(rows):
    v = {r["cell"]: r["value_text"] for r in rows if r["sheet"] == "water"}
    assert v["M156"] == "32天" and v["M152"] == "31天" and v["M145"] == "33天" and v["M162"] == ""


def test_water_usage_review_block_removed(rows):
    assert not [r["cell"] for r in rows if r["sheet"] == "water" and RB.split(r["cell"])[0] >= 169]
    assert RB.layout("water")["max_row"] == 164


# ── 新年度（2027 年起） ──
@pytest.mark.parametrize("year", [2027, 2028])
def test_year_rows_have_no_circular_formula_or_overlap(rows, year):
    new = RB.year_rows(year)
    old = {(r["sheet"], r["cell"]) for r in rows} | ({(r["sheet"], r["cell"]) for r in RB.year_rows(2027)} if year == 2028 else set())
    assert not {(r["sheet"], r["cell"]) for r in new} & old
    for key in {r["sheet"] for r in new}:
        ev = RB.Evaluator({r["cell"]: (r["formula"], r["value_num"], r["value_text"]) for r in new if r["sheet"] == key}, key)
        assert not [a for a in ev.cells if ev.value(a) == "#REF!"]


def test_year_formulas_point_to_previous_december():
    f = {(r["sheet"], r["cell"]): r["formula"] for r in RB.year_rows(2028)}
    dec = RB._row_in("water", 2027)(81)
    jan = RB._row_in("water", 2028)(70)
    assert f[("water", f"L{jan}")] == f'=IFERROR(K{jan}-K{dec},"")'
    assert f[("water", f"L{jan + 1}")] == f'=IFERROR(K{jan + 1}-K{jan},"")'


@pytest.mark.parametrize("year", [2027, 2028, 2030])
@pytest.mark.parametrize("sheet,cell", [("water", "K153"), ("power", "F70"), ("power", "AC172"), ("ac", "P60")])
def test_home_is_inverse_of_shift(sheet, cell, year):
    at = RB._move_rows(cell, RB._row_in(sheet, year))
    assert RB._home(sheet, at) == (sheet, cell, year)


def test_previous_year_columns_come_from_previous_sheet():
    assert ("J3", "C3") in RB.carry_cells("rate") and ("K30", "D30") in RB.carry_cells("rate")
    assert ("B83", "B74") in RB.carry_cells("summary") and ("M84", "M75") not in RB.carry_cells("summary")
    assert RB.sheet_title("rate_2027") == "2027水電代扣率 "


def test_new_year_manual_cells():
    assert RB._editable_region("water", RB._move_rows("J151", RB._row_in("water", 2027))) == "2027-01"
    assert RB._editable_region("summary_2027", "G71") is None      # 台電帳單的基本電費
    assert RB._editable_region("summary_2027", "B70") == "2027-01"


# ── 發票張數（電費分析 Y、Z 欄） ──
def test_power_invoice_counts(rows):
    wb = load_workbook(RB.TEMPLATE_PATH)
    water = {r["cell"]: r["value_num"] for r in rows if r["sheet"] == "water"}
    power = {r["cell"]: r for r in rows if r["sheet"] == "power"}
    for r in range(53, 65):
        assert power[f"Y{r}"]["formula"] == wb[RB.SHEETS["water"]][f"N{r}"].value
        assert power[f"Y{r}"]["value_num"] == water[f"N{r}"]
    for _, z in RB.CLEARED:
        assert power[z]["value_num"] is None and power[z]["value_text"] is None
    assert power["Z38"]["value_text"] == "泰市場2350"      # 2024 年原始資料保留
    assert RB.SPECS[("power", "Y70")].expr == "{invoices}" and RB.SPECS[("power", "Y81")].period == "2026-12"
    at = RB._move_rows("Y70", RB._row_in("power", 2027))
    assert RB.year_specs(2027)[("power", at)].period == "2027-01"
    assert RB._editable_region("power", "Y70") is None and RB._editable_region("power", "Z70") == "2026-01"


def test_power_2025_split_uses_same_month(rows):
    """2025 年空調、專櫃電費（上表）全年合計要等於附件下表 AB155、AC155。"""
    p = {r["cell"]: r for r in rows if r["sheet"] == "power"}
    for c in ("AB", "AC"):
        assert p[f"{c}65"]["value_num"] == pytest.approx(p[f"{c}155"]["value_num"], abs=0.01)
        for m in range(12):
            assert p[f"{c}{53 + m}"]["value_num"] == pytest.approx(p[f"{c}{143 + m}"]["value_num"], abs=0.01)
    assert all(p[f"AA{r}"]["value_num"] > 0 for r in range(53, 65))


def test_january_february_ratios_include_thai(rows):
    f = {(r["sheet"], r["cell"]): r["formula"] for r in rows}
    for first in (143, 161):
        assert all(f"+S{r})" in f[("power", f"V{r}")] for r in range(first, first + 12))
    for first in (53, 70):
        assert all(f"+F{r})" in f[("water", f"G{r}")] for r in range(first, first + 12))
    assert f[("power", "V125")] == '=IFERROR((N125+O125)/D125,"")'      # 2024 年 1 月尚無泰市場資料，不動
