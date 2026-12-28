"""
商場與飯店水電管理 — 計算引擎（純函式，不碰資料庫）— docs/SPEC_utility_billing.md §4 REQ-011、§7

輸入：CalcInput（由 utility_service.build_calc_input() 從資料庫組出）
輸出：dict[node_key, Node]；每個節點都記錄「中文名稱、值、公式、引用節點、對應的現行 Excel 儲存格」，
     前端「數字追溯」與「Excel 對數驗證」都直接讀這份結果。

計算順序與現行 Excel 完全相同（四個檔案的公式逐條搬過來），包含 ROUND 的位數：
  ① 0_2026年10月電錶記錄（抄表檔）：三段比例校正（D26:S49）
  ② 2026年電錶記錄及費用計算／分攤計價表：第二次校正、度數分攤、平均單價、電費（I3:M53；左側 ESG 口徑 C3:G53）
  ③ 專櫃水電費計收表：專櫃與泰市場收費
  自來水檔（飯店提供）：水量校正與水費
  ④ 水電費用統計及請款單：電量分析、電費分析、水費分析、空調、代扣率、請款單
⚠️ ROUND 一律用 Excel 的「四捨五入（half away from zero）」，不可用 Python 內建 round（銀行家捨入）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

# ── 現行 Excel 檔名（數字追溯與驗證顯示用） ───────────────────────────────────
X_F3 = "0_2026年10月電錶記錄-加入飯店表照抄for 核算用.xlsx"
X_F2 = "2026年電錶記錄及費用計算.xlsx"
X_F4 ="202610專櫃水電費計收表.xlsx"
X_F1 = "2026水電費用統計及請款單.xlsx"
X_W = "115Y10月自來水實際費用-新式計算式.xlsx"
X_BS = "2026年10月份中華電信／台灣大哥大基地台電錶.docx"
X_EV = "20261103充電樁10月用電量.xlsx"
X_EVR = "2026源點充樁營收.xlsx"

THAI6 = ["4HEPA", "4HEPB", "4HERD", "4HERE", "B1HELD", "THAI-EXT"]   # 泰市場 6 分錶
HOTEL_SUB = ["4AHR", "4HARF"]                                        # 玖尹宴會廳、戶外花園（在 ACB3 內、留飯店）
PUBLIC6 = ["B1TEL", "B4FP", "B4CW", "B4CP", "B4RW", "B1CS"]          # 公共電盤


def xround(x: float, n: int = 0) -> float:
    """Excel ROUND（四捨五入、遠離零）。"""
    if x is None:
        return None  # type: ignore[return-value]
    d = Decimal(repr(float(x)))
    q = Decimal(1).scaleb(-n)
    return float(d.quantize(q, rounding=ROUND_HALF_UP))


def xtrunc(x: float) -> float:
    """無條件捨去到元（基地台收費單現行做法）。"""
    return float(math.floor(float(x) + 1e-9)) if x >= 0 else float(math.ceil(float(x) - 1e-9))


@dataclass
class Node:
    key: str
    label: str
    value: Optional[float]
    formula: str = ""
    inputs: list[str] = field(default_factory=list)
    excel: str = ""          # 對應現行 Excel：檔名｜Sheet!儲存格
    unit: str = ""
    group: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key, "label": self.label, "value": self.value, "formula": self.formula,
            "inputs": self.inputs, "excel": self.excel, "unit": self.unit, "group": self.group,
        }


@dataclass
class TenantSegment:
    group: str          # 收費群組（櫃位）
    meter_code: str
    usage: float
    price: float
    fee_round: bool = True
    is_thai: bool = False
    phase: str = "MGL"  # MGL／MEL／THAI


@dataclass
class CalcInput:
    period: str
    usage: dict[str, Optional[float]]                 # 全棟錶本期用量（已乘倍率），key＝錶號
    acbox_usage: dict[str, Optional[float]]           # 空調箱 11 顆
    tenant_segments: list[TenantSegment]
    tenant_fee_override: dict[str, float]             # 收費群組 → 人工金額（臨時櫃、特約）
    tenant_water: list[dict]                          # {code, usage, price, is_thai}
    water_bill_usage: dict[str, Optional[float]]      # W-MALL／W-HOTEL／W-THAI（台水計費讀數期間）
    ext_usage: dict[str, Optional[float]]             # CHT／TWM-RF／TWM-B1
    ev_kwh: Optional[float]
    bill_power: dict[str, Any]
    bill_water: dict[str, Any]
    inputs: dict[str, Optional[float]]                # 營業資料與人工覆寫值
    params: dict[str, Any]
    thai_water_price: Optional[float] = None          # 泰市場專櫃水錶單價
    ev_half_year_before: float = 0.0                  # 本半年度、本月以前的充電樁合計（源點營收 H17）


def _p(params: dict, key: str, default: Any) -> Any:
    v = params.get(key)
    return default if v is None else v


def mof_kwh_for_bill(bill: Optional[dict]) -> Optional[float]:
    """台電帳單 MOF 度數 = 同期間帳單前 7 時段度數（tou[:7] 的 kwh）合計。
    空白時段視為 0（2026-12-15 PPT 要求；非夏月帳單本來就沒有夏月度數）。
    無帳單、七段全部空白、或有非數字 → None（呼叫端顯示缺值）。電錶記錄 H26 與度數校正表共用。"""
    tou = ((bill or {}).get("tou") or [])[:7]
    kwhs: list[float] = []
    for t in tou:
        k = t.get("kwh")
        if k is None or k == "":
            continue
        if isinstance(k, bool):
            return None
        try:
            kwhs.append(float(k))
        except (TypeError, ValueError):
            return None
    return sum(kwhs) if kwhs else None


def calculate(ci: CalcInput) -> dict[str, Node]:   # noqa: C901 — 依 Excel 公式逐條展開，刻意不拆
    N: dict[str, Node] = {}
    P = ci.params

    def put(key, label, value, formula="", inputs=None, excel="", unit="度", group=""):
        N[key] = Node(key, label, value, formula, inputs or [], excel, unit, group)
        return value

    def v(key):
        n = N.get(key)
        return None if n is None else n.value

    def nz(x):
        return 0.0 if x is None else float(x)

    # ── 0. 原始用量 ────────────────────────────────────────────────────────────
    for code, val in ci.usage.items():
        put(f"usage.{code}", f"{code} 本月用量", val, "月底累計值－上月底累計值（×倍率）", [],
            f"{X_F3}｜2026010抄錶ACB123!第16列", group="用量")
    for code, val in ci.acbox_usage.items():
        put(f"usage.{code}", f"{code} 本月用量", val, "月底讀數－上月底讀數", [], f"{X_F3}｜空調箱電表!第7列", group="用量")

    u = lambda c: nz(ci.usage.get(c))  # noqa: E731
    # MOF 度數（台電）= 同期間台電帳單前 7 時段度數合計（與 utility_sheet H26 共用 mof_kwh_for_bill）；缺帳單或缺度數 → None（缺值）
    mof_kwh = mof_kwh_for_bill(ci.bill_power)
    put("bill.mof_kwh", "MOF 度數（台電）", mof_kwh, "同期間台電帳單七段度數合計", [], f"{X_F3}｜2026010抄錶ACB123!H26", group="帳單")

    # ── 1. 第一段校正：MOF 度數依 ACB1／CAM／ACB3 使用比例分配差異（① D26:G29） ─────────
    s1 = u("ACB1") + u("CAM") + u("ACB3")
    put("cal1.sum", "ACB1＋CAM＋ACB3 加總", s1, "ACB1＋CAM＋ACB3", ["usage.ACB1", "usage.CAM", "usage.ACB3"], f"{X_F3}｜2026010抄錶ACB123!G26", group="第一段校正")
    d1 = None if mof_kwh is None else mof_kwh - s1  # 無 MOF 度數時差異與校正值留空，不算成 0
    put("cal1.diff", "與台電度數差異", d1, "MOF 度數（台電）－加總", ["bill.mof_kwh", "cal1.sum"], f"{X_F3}｜2026010抄錶ACB123!I26", group="第一段校正")
    for code, col in (("ACB1", "D"), ("CAM", "E"), ("ACB3", "F")):
        r = xround(u(code) / s1, 6) if s1 else 0.0
        put(f"cal1.ratio.{code}", f"{code} 使用度數比", r, f"ROUND({code}÷加總, 6)", [f"usage.{code}", "cal1.sum"], f"{X_F3}｜2026010抄錶ACB123!{col}27", "", "第一段校正")
        dd = None if d1 is None else xround(r * d1, 3)
        put(f"cal1.delta.{code}", f"{code} 度數差", dd, "ROUND(比例×差異, 3)", [f"cal1.ratio.{code}", "cal1.diff"], f"{X_F3}｜2026010抄錶ACB123!{col}28", group="第一段校正")
        put(f"cal1.{code}", f"{code} 校正後", None if dd is None else u(code) + dd, "用量＋度數差", [f"usage.{code}", f"cal1.delta.{code}"], f"{X_F3}｜2026010抄錶ACB123!{col}29", group="第一段校正")

    # ── 2. 第二段校正：ACB3 校正值拆泰市場（① D34:N37） ────────────────────────────
    thai_raw = sum(u(c) for c in THAI6)
    sub_raw = sum(u(c) for c in HOTEL_SUB)
    m34 = u("ACB3") - thai_raw
    o34 = thai_raw + sub_raw + m34
    put("cal2.thai_raw", "泰市場 6 分錶合計", thai_raw, "Σ 泰市場 6 分錶", [f"usage.{c}" for c in THAI6], f"{X_F3}｜2026010抄錶ACB123!N34／AF23", group="第二段校正")
    put("cal2.base", "抄錶加總（ACB3＋宴會廳＋花園）", o34, "ACB3＋4AHR＋4HARF（現行公式 O34）", ["usage.ACB3", "usage.4AHR", "usage.4HARF"], f"{X_F3}｜2026010抄錶ACB123!O34", group="第二段校正")
    q34 = nz(v("cal1.ACB3")) - o34
    put("cal2.diff", "ACB3 校正差異", q34, "ACB3 校正後－抄錶加總", ["cal1.ACB3", "cal2.base"], f"{X_F3}｜2026010抄錶ACB123!Q34", group="第二段校正")
    # 2026-12-28：分攤用校正後度數（與電錶記錄 N37、度數校正表同算法）；向泰市場收費仍用原始度數。
    # 取代 2026-12-16「六錶直接加總」。缺 ACB3 校正值（無 MOF）時沿用原始合計。
    if v("cal1.ACB3") is None or not o34:
        thai_cal, thai_how = thai_raw, "缺 ACB3 校正值，暫用六錶原始合計"
    else:
        thai_cal = thai_raw + xround(xround(thai_raw / o34, 6) * q34, 1)
        thai_how = "六錶合計＋ROUND(ROUND(合計÷抄錶加總,6)×ACB3 校正差異, 1)"
    put("cal2.thai", "泰市場校正後度數", thai_cal, thai_how, ["cal2.thai_raw", "cal2.base", "cal2.diff"], f"{X_F3}｜2026010抄錶ACB123!N37", group="第二段校正")

    # ── 3. 第三段校正：CAM 校正值拆 ACMP1／01L01／03L01／ACMP2（① D41:K44） ────────────
    g = u("ACMP2")
    parts = {"ACMP1": u("ACMP1"), "01L01": u("01L01"), "03L01": u("03L01"), "ACMP2": g}
    j41 = sum(parts.values())
    put("cal3.sum", "空調分錶加總", j41, "ACMP1＋01L01＋03L01＋ACMP2", [f"usage.{c}" for c in parts], f"{X_F3}｜2026010抄錶ACB123!J41", group="第三段校正")
    l41 = nz(v("cal1.CAM")) - j41
    put("cal3.diff", "CAM 校正差異", l41, "CAM 校正後－空調分錶加總", ["cal1.CAM", "cal3.sum"], f"{X_F3}｜2026010抄錶ACB123!L41", group="第三段校正")
    thai_ac_ratio = float(_p(P, "acmp2_thai_ratio", 0.10))
    extra = {"ACMP2_THAI": g * thai_ac_ratio, "ACMP2_HOTEL": g * (1 - thai_ac_ratio)}
    cols = {"ACMP1": "D", "01L01": "E", "03L01": "F", "ACMP2": "G", "ACMP2_THAI": "H", "ACMP2_HOTEL": "I"}
    for code, raw in {**parts, **extra}.items():
        r = xround(raw / j41, 6) if j41 else 0.0
        dd = xround(r * l41, 1)
        lbl = {"ACMP2_THAI": "ACMP2×10%（泰市場）", "ACMP2_HOTEL": "ACMP2×90%（飯店）"}.get(code, code)
        put(f"cal3.{code}", f"{lbl} 校正後", raw + dd, "原值＋ROUND(ROUND(原值÷加總,6)×差異, 1)", [f"usage.{code}" if code in parts else "usage.ACMP2", "cal3.sum", "cal3.diff"],
            f"{X_F3}｜2026010抄錶ACB123!{cols[code]}44", group="第三段校正")

    pub_raw = sum(u(c) for c in PUBLIC6)
    hotel_pub_ratio = float(_p(P, "public_hotel_ratio", 0.65))
    put("pub.total", "公共電盤 6 盤合計", pub_raw, "Σ 公共電盤", [f"usage.{c}" for c in PUBLIC6], f"{X_F3}｜2026010抄錶ACB123!AV23", group="公共用電")
    pub65 = pub_raw * hotel_pub_ratio
    f3_mall = nz(v("cal1.ACB1")) - pub65 + nz(v("cal3.ACMP1")) + nz(v("cal3.01L01")) + nz(v("cal3.03L01")) + nz(v("cal2.thai")) + nz(v("cal3.ACMP2_THAI"))
    f3_hotel = nz(v("cal1.ACB3")) + pub65 - nz(v("cal2.thai")) + nz(v("cal3.ACMP2_HOTEL"))
    put("f3.mall", "商場總度數（抄表檔）", f3_mall, "ACB1校正－公共×65%＋ACMP1＋01L01＋03L01＋泰市場＋ACMP2×10%（皆校正後）",
        ["cal1.ACB1", "pub.total", "cal3.ACMP1", "cal3.01L01", "cal3.03L01", "cal2.thai", "cal3.ACMP2_THAI"], f"{X_F3}｜2026010抄錶ACB123!K49", group="抄表檔結果")
    put("f3.hotel", "飯店總度數（抄表檔）", f3_hotel, "ACB3校正＋公共×65%－泰市場＋ACMP2×90%（皆校正後）",
        ["cal1.ACB3", "pub.total", "cal2.thai", "cal3.ACMP2_HOTEL"], f"{X_F3}｜2026010抄錶ACB123!Q49", group="抄表檔結果")
    put("f3.total", "商場＋飯店（應＝台電 MOF 度數）", f3_mall + f3_hotel, "商場＋飯店", ["f3.mall", "f3.hotel"], f"{X_F3}｜2026010抄錶ACB123!S49", group="抄表檔結果")

    # ── 4. 台電帳單：計費度數、流動電費、平均單價（② I6:L13） ──────────────────────
    tou = ci.bill_power.get("tou") or []
    k13 = sum(nz(t.get("kwh")) for t in tou)
    l13 = sum(nz(t.get("kwh")) * nz(t.get("price")) for t in tou)
    put("bill.kwh", "台電計費度數", k13, "七段計費度數合計", [], f"{X_F2}｜202610分攤計價表!K13", group="帳單")
    put("bill.flow", "流動電費（含稅）", l13, "Σ 單價×計費度數", [], f"{X_F2}｜202610分攤計價表!L13", "元", "帳單")
    pf = nz(ci.bill_power.get("pf_adjust"))
    padj = nz(ci.bill_power.get("price_adjust"))
    basic = nz(ci.bill_power.get("basic_fee"))
    outage = nz(ci.bill_power.get("outage_deduct"))
    ebill = nz(ci.bill_power.get("ebill_deduct"))
    put("bill.basic", "基本電費（含稅）", basic, "帳單", [], f"{X_F2}｜202610分攤計價表!J39", "元", "帳單")
    put("bill.pf_adjust", "功率因數調整費", pf, "帳單", [], f"{X_F2}｜202610分攤計價表!J45", "元", "帳單")
    put("bill.price_adjust", "電價調整金額", padj, "帳單", [], f"{X_F2}｜202610分攤計價表!J47", "元", "帳單")
    dec = int(_p(P, "avg_price_decimals", 7))
    j13 = xround((l13 + pf + padj) / k13, dec) if k13 else 0.0
    put("bill.avg_price", "平均單價", j13, f"ROUND((流動電費＋功率因數調整＋電價調整)÷計費度數, {dec})", ["bill.flow", "bill.pf_adjust", "bill.price_adjust", "bill.kwh"], f"{X_F2}｜202610分攤計價表!J13", "元/度", "帳單")
    j49 = basic + l13 + outage + pf + padj
    put("bill.subtotal", "電費小計（含稅）", xround(j49, 6), "基本＋流動＋停電扣減＋功率因數＋電價調整", ["bill.basic", "bill.flow", "bill.pf_adjust", "bill.price_adjust"], f"{X_F2}｜202610分攤計價表!J49", "元", "帳單")
    put("bill.calc_total", "帳單合計（驗算）", xround(j49, 6) + ebill, "電費小計＋電子帳單扣減", ["bill.subtotal"], f"{X_F2}｜202610分攤計價表!J53", "元", "帳單")
    bill_amount = ci.bill_power.get("total_amount")
    put("bill.total_amount", "台電帳單金額", bill_amount, "帳單（人工輸入）", [], f"{X_F1}｜202610電費!B11", "元", "帳單")

    # ── 5. 第二次校正與分攤（② K28:M36） ───────────────────────────────────────────
    second = str(_p(P, "second_calibration", "bill_kwh_ratio"))
    factor = (k13 / mof_kwh) if (second == "bill_kwh_ratio" and mof_kwh) else 1.0
    put("b.factor", "第二次校正倍率", factor, "台電計費度數÷MOF 度數（台電）" if second == "bill_kwh_ratio" else "不做第二次校正＝1",
        ["bill.kwh", "bill.mof_kwh"], "現行為人工換算後 key 入 ②（待確認）", "倍", "分攤")
    for code, src, cell, lbl in (
        ("acb1", "cal1.ACB1", "K28", "商場電錶 ACB1"), ("acb3", "cal1.ACB3", "M28", "飯店電錶 ACB3"),
        ("cam", "cal1.CAM", "I32", "CAM"), ("acmp1", "cal3.ACMP1", "K31", "商場空調 ACMP1"),
        ("acmp2", "cal3.ACMP2", "M31", "飯店空調 ACMP2"), ("wash", "cal3.01L01", "K32", "商場 1F 水洗機 01L01"),
        ("esp", "cal3.03L01", "K33", "商場 3F 靜電機 03L01"),
    ):
        put(f"b.{code}", f"{lbl}（請款）", xround(nz(v(src)) * factor, 0), "ROUND(校正後×第二次校正倍率, 0)", [src, "b.factor"], f"{X_F2}｜202610分攤計價表!{cell}", group="分攤")
    ov = ci.inputs.get("override.thai_kwh")
    if ov is not None:
        put("b.thai", "泰市場使用度數（請款）", float(ov), "人工覆寫值（每月輸入，原因見備註）", ["input.override.thai_kwh"], f"{X_F2}｜202610分攤計價表!K30", group="分攤")
    else:
        put("b.thai", "泰市場使用度數（請款）", xround(nz(v("cal2.thai")) * factor, 0), "ROUND(泰市場校正後×倍率, 0)", ["cal2.thai", "b.factor"], f"{X_F2}｜202610分攤計價表!K30", group="分攤")
    pub_h = 0.0
    for code, row in zip(PUBLIC6, range(17, 23)):
        h = xround(u(code) * hotel_pub_ratio, 0)
        pub_h += h
        put(f"b.pub_hotel.{code}", f"{code} 飯店 65%", h, "ROUND(度數×65%, 0)", [f"usage.{code}"], f"{X_F2}｜202610分攤計價表!L{row}", group="公共用電")
    put("b.pub_hotel", "公共用電（飯店負擔）", pub_h, "Σ 各盤 ROUND(度數×65%, 0)", [f"b.pub_hotel.{c}" for c in PUBLIC6], f"{X_F2}｜202610分攤計價表!L23", group="公共用電")
    put("b.pub_mall", "公共用電（商場負擔）", pub_raw - pub_h, "公共合計－飯店負擔", ["pub.total", "b.pub_hotel"], f"{X_F2}｜202610分攤計價表!K23", group="公共用電")
    acmp2 = nz(v("b.acmp2"))
    put("b.acmp2_thai", "泰市場空調 ACMP2×10%", acmp2 * thai_ac_ratio, "ACMP2（請款）×10%", ["b.acmp2"], f"{X_F2}｜202610分攤計價表!M32", group="分攤")
    put("b.acmp2_hotel", "飯店空調 ACMP2×90%", acmp2 * (1 - thai_ac_ratio), "ACMP2（請款）×90%", ["b.acmp2"], f"{X_F2}｜202610分攤計價表!M33", group="分攤")
    mall_raw = nz(v("b.acb1")) - pub_h + nz(v("b.thai")) + nz(v("b.acmp1")) + nz(v("b.wash")) + nz(v("b.esp")) + nz(v("b.acmp2_thai"))
    hotel_raw = nz(v("b.acb3")) + pub_h - nz(v("b.thai")) + acmp2 - nz(v("b.acmp2_thai"))
    put("b.mall_raw", "商場度數（尾差調整前）", mall_raw, "ACB1－公共(飯店)＋泰市場＋ACMP1＋01L01＋03L01＋ACMP2×10%",
        ["b.acb1", "b.pub_hotel", "b.thai", "b.acmp1", "b.wash", "b.esp", "b.acmp2_thai"], f"{X_F1}｜2026水電費 !K60", group="分攤")
    put("b.hotel_raw", "飯店度數（尾差調整前）", hotel_raw, "ACB3＋公共(飯店)－泰市場＋ACMP2－ACMP2×10%",
        ["b.acb3", "b.pub_hotel", "b.thai", "b.acmp2", "b.acmp2_thai"], "", group="分攤")
    tail = k13 - (mall_raw + hotel_raw)
    tail_to = str(_p(P, "power_tail_to", "mall"))
    put("b.tail", "度數尾差", tail, f"計費度數－(商場＋飯店)，歸{'商場' if tail_to == 'mall' else '飯店'}", ["bill.kwh", "b.mall_raw", "b.hotel_raw"],
        f"{X_F2}｜202610分攤計價表!K35 公式中的「-1」", group="分攤")
    mall_kwh = mall_raw + (tail if tail_to == "mall" else 0)
    hotel_kwh = hotel_raw + (tail if tail_to != "mall" else 0)
    put("b.mall_kwh", "商場請款度數", mall_kwh, "商場度數＋尾差", ["b.mall_raw", "b.tail"], f"{X_F2}｜202610分攤計價表!K35", group="分攤")
    put("b.hotel_kwh", "飯店請款度數", hotel_kwh, "飯店度數（尾差歸商場時不變）", ["b.hotel_raw", "b.tail"], f"{X_F2}｜202610分攤計價表!M35", group="分攤")
    put("b.check", "ACB1＋ACB3＋CAM（檢核）", nz(v("b.acb1")) + nz(v("b.acb3")) + nz(v("b.cam")), "應＝計費度數", ["b.acb1", "b.acb3", "b.cam"], f"{X_F2}｜202610分攤計價表!I35", group="分攤")

    # ── 6. 基本電費分攤與電費（② J38:L53） ─────────────────────────────────────────
    w = float(_p(P, "summer_weight", 0.0))
    hk = float(_p(P, "hotel_contract_kw", 1200))
    hf = float(_p(P, "hotel_basic_factor", 0.65))
    ps = float(_p(P, "basic_price_summer", 223.6))
    pn = float(_p(P, "basic_price_nonsummer", 166.9))
    hotel_basic = w * hk * ps * hf + (1 - w) * hk * pn * hf
    put("fee.hotel_basic", "飯店基本電費", hotel_basic, f"1,200kW×契約單價×0.65（夏月比重 {w:g}）", ["param.summer_weight"], f"{X_F2}｜202610分攤計價表!L39（P44）", "元", "電費")
    mall_basic = basic - hotel_basic
    put("fee.mall_basic", "商場基本電費", mall_basic, "基本電費－飯店基本電費", ["bill.basic", "fee.hotel_basic"], f"{X_F2}｜202610分攤計價表!K39（Q44）", "元", "電費")
    mall_flow = xround(mall_kwh * j13, 4)
    hotel_flow = xround(hotel_kwh * j13, 4)
    put("fee.mall_flow", "商場流動電費", mall_flow, "ROUND(商場請款度數×平均單價, 4)", ["b.mall_kwh", "bill.avg_price"], f"{X_F2}｜202610分攤計價表!K41", "元", "電費")
    put("fee.hotel_flow", "飯店流動電費", hotel_flow, "ROUND(飯店請款度數×平均單價, 4)", ["b.hotel_kwh", "bill.avg_price"], f"{X_F2}｜202610分攤計價表!L41", "元", "電費")
    om = nz(ci.bill_power.get("outage_mall"))
    oh = nz(ci.bill_power.get("outage_hotel"))
    em = float(_p(P, "ebill_mall", -6))
    eh = float(_p(P, "ebill_hotel", -4))
    mall_fee = xround(xround(mall_basic + mall_flow + om, 8) + em, 0)
    hotel_fee = xround(xround(hotel_basic + hotel_flow + oh, 8) + eh, 0)
    put("fee.mall", "商場電費（含稅）", mall_fee, "ROUND(基本＋流動＋停電扣減＋電子帳單扣減, 0)", ["fee.mall_basic", "fee.mall_flow"], f"{X_F2}｜202610分攤計價表!K53", "元", "電費")
    put("fee.hotel", "飯店電費（含稅，向飯店請款）", hotel_fee, "ROUND(基本＋流動＋停電扣減＋電子帳單扣減, 0)", ["fee.hotel_basic", "fee.hotel_flow"], f"{X_F2}｜202610分攤計價表!L53", "元", "電費")
    put("fee.check", "商場＋飯店電費－帳單金額", (mall_fee + hotel_fee) - nz(bill_amount), "應為 0", ["fee.mall", "fee.hotel", "bill.total_amount"], "", "元", "電費")

    # ── 7. ESG 口徑（② 左側 C27:G49、電費指標總表第 91 列） ─────────────────────────
    esg_mall = nz(v("b.acb1")) - pub_h + nz(v("b.acmp1")) + nz(v("b.wash")) + nz(v("b.esp"))
    esg_hotel = pub_h + acmp2 + nz(v("b.acb3"))
    esg_tail = k13 - (esg_mall + esg_hotel)
    if str(_p(P, "esg_tail_to", "hotel")) == "hotel":
        esg_hotel += esg_tail
    else:
        esg_mall += esg_tail
    put("esg.mall_kwh", "商場用電度數（ESG，4F 歸飯店）", esg_mall, "ACB1－公共(飯店)＋ACMP1＋01L01＋03L01", ["b.acb1", "b.pub_hotel", "b.acmp1", "b.wash", "b.esp"], f"{X_F2}｜202610分攤計價表!E33；飯店商場電費指標總表-Fion更新!O91", group="ESG")
    put("esg.hotel_kwh", "飯店用電度數（ESG，4F 歸飯店）", esg_hotel, "公共(飯店)＋ACMP2＋ACB3＋尾差", ["b.pub_hotel", "b.acmp2", "b.acb3"], f"{X_F2}｜202610分攤計價表!G33；飯店商場電費指標總表-Fion更新!N91", group="ESG")
    esg_mall_fee = xround(mall_basic + xround(esg_mall * j13, 4) + om, 0)
    esg_hotel_fee = xround(hotel_basic + xround(esg_hotel * j13, 4) + oh, 0)
    put("esg.mall_fee", "商場電費（ESG）", esg_mall_fee, "ROUND(基本＋ROUND(度數×平均單價,4), 0)", ["fee.mall_basic", "esg.mall_kwh", "bill.avg_price"], f"{X_F2}｜202610分攤計價表!E49；指標總表!AA91", "元", "ESG")
    put("esg.hotel_fee", "飯店電費（ESG）", esg_hotel_fee, "ROUND(基本＋ROUND(度數×平均單價,4), 0)", ["fee.hotel_basic", "esg.hotel_kwh", "bill.avg_price"], f"{X_F2}｜202610分攤計價表!F49；指標總表!W91", "元", "ESG")
    cf = float(_p(P, "carbon_factor", 0.466))
    put("esg.carbon", "碳排量", xround(k13 * cf, 0), f"計費度數×{cf}", ["bill.kwh"], f"{X_F2}｜飯店商場電費指標總表-Fion更新!K91", "kg", "ESG")
    ah = float(_p(P, "area_hotel", 14696.96))
    am = float(_p(P, "area_mall", 7654.61))
    demands = [nz(ci.bill_power.get(k)) for k in ("demand_peak", "demand_semi", "demand_sat", "demand_off")]
    put("esg.dui", "全棟 DUI", (max(demands) / (ah + am) * 1000) if (ah + am) else None, "最大需量÷總面積×1000", [], f"{X_F2}｜飯店商場電費指標總表-Fion更新!T91", "W/m²", "ESG")
    put("esg.eui_hotel", "飯店 EUI", esg_hotel / ah if ah else None, "飯店度數÷飯店面積", ["esg.hotel_kwh"], f"{X_F2}｜飯店商場電費指標總表-Fion更新!X91", "kWh/m²", "ESG")
    put("esg.eui_mall", "商場 EUI", esg_mall / am if am else None, "商場度數÷商場面積", ["esg.mall_kwh"], f"{X_F2}｜飯店商場電費指標總表-Fion更新!AB91", "kWh/m²", "ESG")

    # ── 8. 專櫃電費（③ 2026年電表 BU:CA） ────────────────────────────────────────
    groups: dict[str, list[TenantSegment]] = {}
    for s in ci.tenant_segments:
        groups.setdefault(s.group, []).append(s)
    mgl = sum(s.usage for s in ci.tenant_segments if s.phase == "MGL" and not s.is_thai)
    mel = sum(s.usage for s in ci.tenant_segments if s.phase == "MEL" and not s.is_thai)
    put("tenant.mgl", "專櫃 1MGL 度數合計", mgl, "Σ 各櫃 1MGL 用量", [], f"{X_F4}｜2026年電表!BW67", group="專櫃")
    put("tenant.mel", "專櫃 1MEL 度數合計", mel, "Σ 各櫃 1MEL 用量", [], f"{X_F4}｜2026年電表!BX67", group="專櫃")
    mall_tenant_fee = 0.0
    thai_fee = 0.0
    thai_kwh = 0.0
    for gname in ci.tenant_fee_override:          # 臨時櫃等沒有電錶、只有人工金額的群組也要計入
        groups.setdefault(gname, [])
    for gname, segs in sorted(groups.items()):
        is_thai = any(s.is_thai for s in segs)
        if gname in ci.tenant_fee_override:
            fee = float(ci.tenant_fee_override[gname])
            formula = "人工金額（臨時櫃／特約）"
        elif is_thai:
            fee = sum(s.price * s.usage for s in segs)
            formula = "Σ 單價×度數（不取整）"
        else:
            fee = xround(sum(s.price * s.usage for s in segs), 0)
            formula = "ROUND(Σ 單價×度數, 0)"
        put(f"tenant.fee.{gname}", f"{gname} 電費", fee, formula, [], f"{X_F4}｜2026年電表!CA", "元", "專櫃")
        if is_thai:
            thai_fee += fee
            thai_kwh += sum(s.usage for s in segs)
        else:
            mall_tenant_fee += fee
    put("tenant.fee_mall", "專櫃電費小計", mall_tenant_fee, "Σ 各櫃電費", [], f"{X_F4}｜2026年電表!CA67", "元", "專櫃")
    put("tenant.thai_kwh", "泰市場分錶度數（收費）", thai_kwh, "Σ 泰市場分錶", [], f"{X_F4}｜2026年電表!BX77", group="專櫃")
    unpriced = sum(s.usage for s in ci.tenant_segments if s.is_thai and not s.price)
    put("tenant.thai_unpriced_kwh", "泰市場未設單價的度數", unpriced, "單價空白的泰市場分錶度數", [], "", group="專櫃")
    put("tenant.thai_fee", "泰市場電費", thai_fee, "Σ 度數×單價", [], f"{X_F4}｜2026年電表!CA77", "元", "專櫃")
    put("tenant.fee_total", "專櫃＋泰市場電費合計", mall_tenant_fee + thai_fee, "專櫃小計＋泰市場", ["tenant.fee_mall", "tenant.thai_fee"], f"{X_F4}｜2026年電表!CA78", "元", "專櫃")

    # ── 9. 專櫃水費（③ 2026年水費 AJ:AL） ───────────────────────────────────────
    tw_k = sum(nz(t["usage"]) for t in ci.tenant_water if not t.get("is_thai"))
    tw_f = sum(xround(nz(t["usage"]) * nz(t["price"]), 0) for t in ci.tenant_water if not t.get("is_thai"))
    th_k = sum(nz(t["usage"]) for t in ci.tenant_water if t.get("is_thai"))
    th_f = xround(sum(xround(nz(t["usage"]) * nz(t["price"]), 0) for t in ci.tenant_water if t.get("is_thai")), 0)
    put("tw.kwh", "專櫃用水度數", tw_k, "Σ 各櫃用水", [], f"{X_F4}｜2026年水費!AK39", "度", "專櫃水費")
    put("tw.fee", "專櫃水費", tw_f, "Σ ROUND(度數×單價, 0)", [], f"{X_F4}｜2026年水費!AL39", "元", "專櫃水費")
    put("tw.thai_kwh", "泰市場用水度數（收費）", th_k, "泰市場水錶", [], f"{X_F4}｜2026年水費!AK42", "度", "專櫃水費")
    put("tw.thai_fee", "泰市場水費（收費）", th_f, "ROUND(度數×28, 0)", [], f"{X_F4}｜2026年水費!AL42", "元", "專櫃水費")
    # 「帶入」用：正式區泰市場水錶群組是專櫃水，以名稱辨識；不改變專櫃／泰市場的報表歸類
    charge = sum(xround(nz(t["usage"]) * nz(t["price"]), 0) for t in ci.tenant_water if t.get("is_thai") or t.get("thai_name"))
    how = "泰市場水錶 Σ ROUND(度數×單價, 0)"
    w_thai = ci.usage.get("W-THAI")
    if not charge and w_thai is not None and ci.thai_water_price:  # 專櫃水的泰市場水錶沒抄
        charge, how = xround(w_thai * ci.thai_water_price, 0), "全棟水錶 W-THAI × 單價"
    put("tw.thai_charge", "泰市場應扣水費", charge, how, [], "", "元", "專櫃水費")
    put("tw.total_fee", "商場水費收費合計", tw_f + th_f, "專櫃＋泰市場", ["tw.fee", "tw.thai_fee"], f"{X_F4}｜2026年水費!AL43", "元", "專櫃水費")

    # ── 10. 台水：依帳單度數比例校正、水費（自來水檔） ─────────────────────────────
    wm = nz(ci.water_bill_usage.get("W-MALL"))
    wh = nz(ci.water_bill_usage.get("W-HOTEL"))
    wt = nz(ci.water_bill_usage.get("W-THAI"))
    wb = ci.bill_water
    bkwh = nz(wb.get("kwh"))
    put("w.mall_raw", "商場水錶用量", wm, "本期－上期", [], f"{X_W}｜10月抄表 1030!J12", "度", "水費")
    put("w.hotel_raw", "飯店水錶用量", wh, "本期－上期", [], f"{X_W}｜10月抄表 1030!F12", "度", "水費")
    put("w.thai_raw", "泰市場水錶用量", wt, "本期－上期", [], f"{X_W}｜10月抄表 1030!H12", "度", "水費")
    put("w.bill_kwh", "台水帳單度數", bkwh, "帳單", [], f"{X_W}｜10月抄表 1030!D14", "度", "水費")
    sw = wm + wh
    dw = bkwh - sw
    fh = wh / sw if sw else 0.0
    fm = wm / sw if sw else 0.0
    hotel_cal = wh + xround(dw * fh, 0)
    mall_w = xround(wm + xround(dw * fm, 0), 0)
    put("w.diff", "帳單與水錶差異", dw, "帳單度數－(商場＋飯店)", ["w.bill_kwh", "w.mall_raw", "w.hotel_raw"], f"{X_W}｜10月抄表 1030!D15", "度", "水費")
    put("w.mall_kwh", "商場用水（校正後）", mall_w, "ROUND(商場＋ROUND(差異×商場比例,0), 0)", ["w.mall_raw", "w.diff"], f"{X_W}｜10月抄表 1030!J16", "度", "水費")
    put("w.hotel_cal", "飯店用水（校正後，含泰市場）", hotel_cal, "飯店＋ROUND(差異×飯店比例,0)", ["w.hotel_raw", "w.diff"], f"{X_W}｜10月抄表 1030!F16", "度", "水費")
    ht = wt / wh if wh else 0.0
    hotel_w = xround(hotel_cal * (1 - ht), 0)
    thai_w = xround(hotel_cal * ht, 0)
    put("w.hotel_kwh", "飯店用水（扣泰市場）", hotel_w, "ROUND(飯店校正後×(1－泰市場÷飯店), 0)", ["w.hotel_cal", "w.thai_raw", "w.hotel_raw"], f"{X_W}｜10月抄表 1030!F19", "度", "水費")
    put("w.thai_kwh", "泰市場用水", thai_w, "ROUND(飯店校正後×泰市場÷飯店, 0)", ["w.hotel_cal", "w.thai_raw", "w.hotel_raw"], f"{X_W}｜10月抄表 1030!H19", "度", "水費")
    wfee = nz(wb.get("water_fee"))
    unit = xround(wfee / bkwh, 4) if bkwh else 0.0
    put("w.unit", "平均單價", unit, "ROUND(用水費÷帳單度數, 4)", ["w.bill_kwh"], f"{X_W}｜115.10月份自來水(實際)!F13", "元/度", "水費")
    wbasic = nz(wb.get("basic_fee"))
    adj = float(_p(P, "water_fee_adjust", -1))
    cons = float(_p(P, "water_conservation_rate", 0.5))
    sew = float(_p(P, "water_sewer_rate", 5))
    mb = float(_p(P, "water_basic_mall_ratio", 0.35))
    m_use = xround(mall_w * unit, 8)
    m_basic = xround(wbasic * mb, 0)
    m_cons = xround(mall_w * cons, 0)
    m_sew = xround(mall_w * sew, 0)
    m_total = m_use + m_basic + m_cons + m_sew + adj
    put("w.mall_use_fee", "商場用水費", m_use, "ROUND(度數×單價, 8)", ["w.mall_kwh", "w.unit"], f"{X_W}｜115.10月份自來水(實際)!G13", "元", "水費")
    put("w.mall_fee", "商場水費應繳", m_total, "用水費＋基本費×35%＋度數×0.5＋度數×5＋調整", ["w.mall_use_fee", "w.mall_kwh"], f"{X_W}｜115.10月份自來水(實際)!G18", "元", "水費")
    h_use = xround(hotel_w * unit, 8)
    h_total = h_use + xround(wbasic * (1 - mb), 0) + xround(hotel_w * cons, 0) + xround(hotel_w * sew, 8) + adj
    put("w.hotel_fee", "飯店水費應繳", h_total, "用水費＋基本費×65%＋度數×0.5＋度數×5＋調整", ["w.hotel_kwh", "w.unit"], f"{X_W}｜115.10月份自來水(實際)!Q18", "元", "水費")
    t_total = xround(thai_w * unit, 8) + xround(thai_w * cons, 8) + xround(thai_w * sew, 8) + adj
    put("w.thai_fee", "泰市場水費應繳", t_total, "用水費＋度數×0.5＋度數×5＋調整（無基本費）", ["w.thai_kwh", "w.unit"], f"{X_W}｜115.10月份自來水(實際)!G26", "元", "水費")
    check = xround(bkwh * unit, 0) + wbasic + nz(wb.get("ebill_rebate")) + (m_cons + xround(thai_w * cons, 8) + xround(hotel_w * cons, 0)) + (m_sew + xround(thai_w * sew, 8) + xround(hotel_w * sew, 8))
    put("w.check_total", "水費驗算總額", check, "ROUND(帳單度數×單價,0)＋基本費＋回饋金＋各方保育費＋各方汙水費", [], f"{X_W}｜115.10月份自來水(實際)!Q29", "元", "水費")
    put("w.bill_total", "台水帳單金額", wb.get("total"), "帳單", [], f"{X_W}｜115.10月份自來水(實際)!H5", "元", "水費")
    put("claim.water_mall", "請款：商場水費", xround(m_total, 0), "ROUND(商場水費應繳, 0)", ["w.mall_fee"], f"{X_F1}｜202610水費!H7", "元", "請款")
    put("claim.water_thai", "請款：泰市場水費", xround(t_total, 0), "ROUND(泰市場水費應繳, 0)", ["w.thai_fee"], f"{X_F1}｜202610水費!H8", "元", "請款")
    put("claim.water_total", "春大直水費（含泰市場）", xround(m_total, 0) + xround(t_total, 0), "商場＋泰市場", ["claim.water_mall", "claim.water_thai"], f"{X_F1}｜水費分析-請款附件!C79", "元", "請款")

    # ── 11. 對外計費：基地台、充電樁 ─────────────────────────────────────────────
    cht = nz(ci.ext_usage.get("CHT"))
    twm = nz(ci.ext_usage.get("TWM-RF")) + nz(ci.ext_usage.get("TWM-B1"))
    bp = float(_p(P, "ext_price_base_station", 7.17))
    put("ext.cht_kwh", "中華電信基地台度數", cht, "本期－上期", ["usage.CHT"], f"{X_BS}（中華電信）", group="對外計費")
    put("ext.twm_kwh", "台灣大哥大基地台度數", twm, "RF＋B1F", ["usage.TWM-RF", "usage.TWM-B1"], f"{X_BS}（台灣大哥大）", group="對外計費")
    put("ext.cht_fee", "中華電信電費", xtrunc(cht * bp), f"度數×{bp}（無條件捨去）", ["ext.cht_kwh"], f"{X_BS}（中華電信）", "元", "對外計費")
    put("ext.twm_fee", "台灣大哥大電費", xtrunc(twm * bp), f"度數×{bp}（無條件捨去）", ["ext.twm_kwh"], f"{X_BS}（台灣大哥大）", "元", "對外計費")
    put("ext.base_kwh", "基地台度數合計", cht + twm, "中華＋台哥大", ["ext.cht_kwh", "ext.twm_kwh"], f"{X_F1}｜電費分析-請款附件!I170", group="對外計費")
    evp = float(_p(P, "ev_price", 6.13))
    evb = float(_p(P, "ev_feedback_rate", 1))
    ev = nz(ci.ev_kwh)
    put("ev.kwh", "充電樁電量", ev, "源點每日電量合計", [], f"{X_EV}｜B33", group="對外計費")
    put("ev.fee", "充電樁電費", ev * evp, f"電量×{evp}", ["ev.kwh"], f"{X_EVR}｜2026年度充電樁營收!F13", "元", "對外計費")
    put("ev.feedback", "充電樁回饋金", ev * evb, f"電量×{evb}", ["ev.kwh"], f"{X_EVR}｜2026年度充電樁營收!G13", "元", "對外計費")
    put("ev.total", "充電樁電費＋回饋金", ev * evp + ev * evb, "電費＋回饋金", ["ev.fee", "ev.feedback"], f"{X_EVR}｜2026年度充電樁營收!H13", "元", "對外計費")
    put("ev.half_total", "充電樁本半年度合計（含本月）", ci.ev_half_year_before + ev * (evp + evb), "本半年度各月合計", ["ev.total"], f"{X_EVR}｜2026年度充電樁營收!H17", "元", "對外計費")

    # ── 12. 分析（④ 電量分析第 170 列、電費分析第 79 列、空調、代扣率） ─────────────
    f170 = nz(v("b.acb1")) - pub_h
    put("an.mall_meter", "商場電錶度數（ACB1－公設65%）", f170, "ACB1（請款）－公共(飯店)", ["b.acb1", "b.pub_hotel"], f"{X_F1}｜電費分析-請款附件!F170", group="電量分析")
    k170 = f170 - mgl - mel - (cht + twm) - ev
    put("an.public_kwh", "商場公區度數", k170, "商場電錶－1MGL－1MEL－基地台－充電樁", ["an.mall_meter", "tenant.mgl", "tenant.mel", "ext.base_kwh", "ev.kwh"], f"{X_F1}｜電費分析-請款附件!K170", group="電量分析")
    acbox = sum(nz(x) for x in ci.acbox_usage.values())
    put("ac.box_total", "空調箱用量合計", acbox, "Σ 11 台空調箱", [f"usage.{c}" for c in ci.acbox_usage], f"{X_F3}｜空調箱電表!D8；④電費分析-請款附件!P170", group="空調")
    put("ac.chiller", "冰水主機／冷卻水塔度數", nz(v("b.acmp1")) - acbox, "ACMP1（請款）－空調箱", ["b.acmp1", "ac.box_total"], f"{X_F1}｜電費分析-請款附件!Q170；商場空調度數記錄!N50", group="空調")
    put("ac.total", "商場空調度數合計", nz(v("b.acmp1")) + nz(v("b.wash")) + nz(v("b.esp")), "ACMP1＋01L01＋03L01", ["b.acmp1", "b.wash", "b.esp"], f"{X_F1}｜商場空調度數記錄!N60", group="空調")
    ext_amt = (cht + twm) * bp + ev * evp
    put("an.ext_fee", "基地台＋充電樁金額", ext_amt, f"基地台度數×{bp}＋充電樁×{evp}", ["ext.base_kwh", "ev.kwh"], f"{X_F1}｜電費分析-請款附件!J79", "元", "電費分析")
    chiller_fee = ci.inputs.get("chiller_fee")
    k79 = (nz(chiller_fee) + mall_tenant_fee + thai_fee) * 1.05
    put("an.tenant_fee_taxed", "專櫃金額（含冰水主機、泰市場，含稅）", k79, "(空調冰水主機收費＋專櫃與泰市場電費)×1.05", ["input.chiller_fee", "tenant.fee_total"], f"{X_F1}｜電費分析-請款附件!K79", "元", "電費分析")
    put("an.public_fee", "公區金額", mall_fee - k79, "春大直電費－專櫃金額", ["fee.mall", "an.tenant_fee_taxed"], f"{X_F1}｜電費分析-請款附件!M79", "元", "電費分析")
    u79 = mall_fee / mall_kwh if mall_kwh else None
    put("an.avg_price_with_basic", "平均單價（含基本費）", u79, "春大直電費÷春大直度數", ["fee.mall", "b.mall_kwh"], f"{X_F1}｜電費分析-請款附件!U79", "元/度", "電費分析")
    rev = ci.inputs.get("revenue_actual")
    if rev:
        put("an.power_rev_ratio", "電費業績比", mall_fee / (float(rev) * 1.05), "春大直電費÷(業績×1.05)", ["fee.mall", "input.revenue_actual"], f"{X_F1}｜電費分析-請款附件!Q79", "", "電費分析")
    put("an.water_public_kwh", "公共用水度", mall_w - tw_k, "春大直用水－專櫃用水", ["w.mall_kwh", "tw.kwh"], f"{X_F1}｜水費分析-請款附件!G160", "度", "水費分析")
    put("an.water_kpo", "管理部 KPO（公共用水×25.5）", (mall_w - tw_k) * float(_p(P, "water_kpo_price", 25.5)), "公共用水度×25.5", ["an.water_public_kwh"], f"{X_F1}｜水費分析-請款附件!T160", "元", "水費分析")
    put("an.tenant_water_taxed", "專櫃水費（不含泰市場，含稅）", tw_f * 1.05, "專櫃水費×1.05", ["tw.fee"], f"{X_F1}｜水費分析-請款附件!E79", "元", "水費分析")

    # ── 13. 請款單 ───────────────────────────────────────────────────────────────
    put("claim.power_hotel", "向飯店請款：電費", hotel_fee, "＝飯店電費", ["fee.hotel"], f"{X_F1}｜202610電費!H6", "元", "請款")
    put("claim.power_mall", "春大直電費", mall_fee, "＝商場電費", ["fee.mall"], f"{X_F1}｜202610電費!C11", "元", "請款")
    put("claim.power_mall_kwh", "春大直度數（扣公區 65%）", mall_kwh, "＝商場請款度數", ["b.mall_kwh"], f"{X_F1}｜202610電費!G11", "度", "請款")
    put("claim.power_total_kwh", "總度數", k13, "＝台電計費度數", ["bill.kwh"], f"{X_F1}｜202610電費!F11", "度", "請款")
    return N


def nodes_to_dict(nodes: dict[str, Node]) -> dict[str, dict]:
    return {k: n.as_dict() for k, n in nodes.items()}
