"""基本電費分攤（分攤計價表 K39/L39/M39/M53）、計費度數 K13 與檢核列（2026-12-28）。

數字取自 2026-11 現行 Excel（utility_meter_fee_2026-11.xlsx）。
"""
import pytest

from app.services import utility_sheet as US

NOV = {"K28": 244389, "M28": 143496, "I32": 218115, "K30": 30251, "K31": 94558, "M31": 108550, "K32": 2647, "K33": 12360,
       "K34": 10855, "J17": 218, "J18": 8606, "J19": 2170, "J20": 3163, "J21": 13, "J22": 15311}
KWH = [0, 0, 292000, 0, 258400, 0, 55600]
PRICE = [9.39, 5.85, 5.47, 2.53, 2.32, 2.6, 2.41]


def make(w=0.0, basic=292075, params=None, bill_kwh=606000, kwh=KWH, **cells):
    p = {"summer_weight": w, **(params or {})}
    bill = {"basic_fee": basic, "tou": [{"price": a, "kwh": b} for a, b in zip(PRICE, kwh)]}
    inp = {**NOV, "J39": basic, "J45": -35093, "J47": -283262.2, "J51": -10, "K51": -6, "L51": -4, "D51": -10, "E51": -6, "F51": -4,
           **{f"J{6 + i}": x for i, x in enumerate(PRICE)}, **{f"K{6 + i}": x for i, x in enumerate(kwh)}, **cells}
    f = US.period_formulas_b(p, bill, bill_kwh)
    sh = US.Sheet(US.SHEET_B, inp, formulas=f)
    v = sh.all_values()
    assert not sh.errors, sh.errors
    return v, p


def test_november_matches_bill():
    v, _ = make()
    assert (v["L39"], v["K39"], v["M39"]) == (130182, 161893, 292075)
    assert (v["K53"], v["L53"], v["M53"]) == (1410143, 894290, 2304433)
    assert (v["E53"], v["F53"], v["D53"]) == (1273641, 1030793, 2304434)
    assert v["K13"] == 606000 and v["K35"] + v["M35"] == 606000 and v["E33"] + v["G33"] == 606000
    assert [v[f"Q{r}"] for r in range(47, 53)] == ["相符", "相符", "正常", "相符", "相符", "相符（四捨五入）"]


@pytest.mark.parametrize("w,basic,hotel,mall", [
    (0.0, 292075, 130182, 161893), (1.0, 391300, 174408, 216892), (0.5, 341687.5, 152295, 189392.5)])
def test_season(w, basic, hotel, mall):
    v, _ = make(w, basic)
    assert v["L39"] == pytest.approx(hotel) and v["K39"] == pytest.approx(mall) and v["Q51"] == "相符"
    # 右側對照值每月相同
    assert [round(v[c], 4) for c in ("P40", "Q40", "P42", "Q42", "P44", "Q44")] == [130182, 161893, 174408, 216892, 152295, 189392.5]


def test_wrong_season_bill_is_flagged():
    v, _ = make(0.0, 391300)
    assert v["Q51"].startswith("不符")


@pytest.mark.parametrize("last", [55599, 55601])
def test_k13_auto_adjusts_one_kwh(last):
    v, _ = make(kwh=[*KWH[:6], last])
    assert v["K13"] == 606000 and v["Q47"] == "相符"


def test_k13_larger_gap_is_not_hidden():
    v, _ = make(kwh=[*KWH[:6], 55500])
    assert v["K13"] == 605900 and v["Q47"].startswith("不符")


def test_meter_tail():
    v, _ = make(K28=244388)  # 少 1 度 → 商場自動補 1
    assert v["K35"] + v["M35"] == 606000 and v["P49"] == pytest.approx(1) and v["Q49"] == "正常"
    v, _ = make(K28=244300)
    assert v["Q49"].startswith("超過")
    v, _ = make(K28=244388, params={"power_tail_to": "hotel", "esg_tail_to": "mall"})
    assert v["K35"] + v["M35"] == 606000 and v["E33"] + v["G33"] == 606000


def test_settings_drive_values_and_texts():
    v, p = make(0.0, 1750 * 170, {"basic_price_nonsummer": 170})
    assert v["L39"] == pytest.approx(1200 * 170 * 0.65)
    t = US.param_texts_b(p, {})
    assert t["O40"] == "非夏季經常契約170" and t["O41"] == "1750*170=297,500" and "O46" not in t


def test_basic_fee_screen():
    v, p = make()
    s = US.basic_fee_screen({k: {"v": x} for k, x in v.items()}, p)
    now, ref, chk = s["sections"]
    assert now["rows"][0]["values"] == {"bill": 292075, "hotel": 130182, "mall": 161893, "sum": 292075}
    assert len(ref["rows"]) == 3 and chk["note"] == "全部相符"
    empty = US.basic_fee_screen({}, p)
    assert empty["sections"][0]["rows"][0]["values"]["mall"] is None and "不完整" in empty["sections"][2]["note"]


def test_settings_page_seasons_and_months():
    ss = US.basic_fee_seasons(US.basic_fee_settings({"summer_weight": 0.5}))
    assert [(s["price"], s["hotel"], s["mall"]) for s in ss] == [
        (166.9, 130182, 161893), (223.6, 174408, 216892), (195.25, 152295, 189392.5)]
    assert [s["active"] for s in ss] == [False, False, True] and ss[2]["price_formula"] == "(166.9 + 223.6) ÷ 2"
    m = US.basic_fee_month({"summer_weight": 0.0}, 292075)
    assert (m["hotel"], m["mall"], m["status"]) == (130182, 161893, "ok")
    assert US.basic_fee_month({"summer_weight": 0.0}, 391300)["status"] == "mismatch"
    assert US.basic_fee_month({"summer_weight": 1.0}, None)["mall"] is None
