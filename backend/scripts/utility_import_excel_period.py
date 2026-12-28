"""
商場與飯店水電管理 — 現行 Excel 匯入（docs/SPEC_utility_billing.md REQ-016）

把 2026-10（含 2026-09 月底／25 日起始讀數）從現行檔案匯入 Portal：
  ① 0_2026年10月電錶記錄-加入飯店表照抄for 核算用.xlsx   → 全棟電錶、水錶、空調箱讀數；MOF 度數（台電）
  ② 2026年電錶記錄及費用計算.xlsx                        → 台電帳單（七段單價／度數、基本電費、調整）、需量、泰市場人工值
  ③ 202610專櫃水電費計收表.xlsx                          → 專櫃電／水錶、單價、收費群組、季節切換加抄
  自來水檔 115Y10月自來水實際費用-新式計算式.xlsx          → 台水帳單、台水計費讀數
  ④ 2026水電費用統計及請款單.xlsx                         → 營業資料、預算、帳單金額
  基地台 Word、充電樁每日電量、源點營收
每一筆輸入都寫 source_ref（檔案｜Sheet!儲存格），並把 Excel 上的計算結果寫成「對數檢查點」。

用法（backend 目錄）：
    python scripts/utility_import_excel.py --dir "C:\\OneDrive\\_Ragic\\myDoc\\20261128商場與飯店水電管理"
可重複執行（已存在的資料覆寫為 Excel 值）。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import openpyxl  # noqa: E402

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.models import utility as M  # noqa: E402
from app.services import utility_calc_service as C  # noqa: E402
from app.services import utility_service as S  # noqa: E402

def _arg_period() -> str:
    """--period 2026-08 ；未指定時預設 2026-09。"""
    for i, a in enumerate(sys.argv):
        if a == "--period" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith("--period="):
            return a.split("=", 1)[1]
    return "2026-09"


PERIOD = _arg_period()
PY = int(PERIOD[:4])
MONTH = int(PERIOD[5:])
PM = MONTH - 1 if MONTH > 1 else 12
PYP = PY if MONTH > 1 else PY - 1  # 上月所屬年份
PREV = f"{PY if MONTH > 1 else PY - 1}-{PM:02d}"
TAG = f"{PY}{MONTH:02d}"
import calendar as _cal
M_END = _cal.monthrange(PY, MONTH)[1]
PM_END = _cal.monthrange(PYP, PM)[1]
BASE_DIR_FOR_EV = None  # main() 設定
CKPT_REPORT = []  # dry-run 輸出用：每個對數點的 Excel 值
SHEET_F3 = {9: "202607抄錶ACB123", 5: "202508抄錶ACB123"}.get(MONTH, f"{TAG}抄錶ACB123")  # 9月檔名仍是 07；5月檔內工作表是 202508（待確認）
AC_SHEET = {2: "202602空調箱電表"}.get(MONTH, "空調箱電表")
CLAIM_POWER = {4: "202604電費 ", 5: "202605電費 "}.get(MONTH, f"{TAG}電費")
CLAIM_WATER = {1: "202601水費 ", 2: "202602水費 ", 3: "202603水費", 4: "202604水費", 5: "202605水費"}.get(MONTH, f"{TAG}水電")  # 6、7 月請款單工作表為「202606水電」「202607水電」
SHEET_F2_BILL = f"{TAG}分攤計價表"
SHEET_W_READ = {8: "8月抄表 ", 9: "9月抄表   0930"}.get(MONTH, f"{MONTH}月抄表 ")
SHEET_W_BILL = f"115.{MONTH}月份自來水(實際) "
FILES = {k: v[0] for k, v in S.EXCEL_FILES.items()}
FILES.update({
    "f2": f"2026年電費/{TAG}向飯店請款電費資料/2026年{MONTH}月啟用新版電錶記錄及費用計算.xlsx",
    "f3": f"2026年電錶記錄-加入飯店表照抄for 核算用/0_2026年{MONTH}月電錶記錄-加入飯店表照抄for 核算用.xlsx",
    "f4": f"2026專櫃水電費計收表/{TAG}專櫃水電費計收表{'(改)' if MONTH == 5 else ''}.xlsx",
    # 1～5 月檔名為「115Y 1月…」（有空格），6 月以後沒有空格
    "w": f"2026年水費/{TAG}自來水from飯店/115Y{' ' if MONTH <= 5 else ''}{MONTH}月自來水實際費用-新計算式.xlsx",
    "cht": f"2026年中華電信基地台電錶計費-每月25號/2026年{MONTH}月份中華電信基地台電錶.docx",
    "twm": f"2026年台哥大基地台電錶計費-每月25號/2026年{MONTH}月份台灣大哥大基地台電錶.docx",
    # 充電樁檔名每月不同（9月為 csv）；未設定的月份略過充電樁匯入
    "ev": {9: "2026年源點充電椿計費-每月31號/20261102充電樁9月用電量.csv"}.get(MONTH),
})
FNAME = {k: os.path.basename(v) for k, v in FILES.items() if v}

# ① 抄表檔欄位 → 錶號、名稱、屬性
F3_POWER = [
    ("C", "MOF", "總電錶（台電）", dict(side="shared", parent_code=None, is_taipower=True, multiplier=2000, decimals=1, route_seq=1)),
    ("I", "CAM", "總空調錶（台電）", dict(side="shared", parent_code="MOF", is_taipower=True, multiplier=2000, decimals=1, route_seq=2)),
    ("G", "ACB1", "商場大錶", dict(side="mall", parent_code="MOF", route_seq=3)),
    ("E", "ACB3", "飯店大錶", dict(side="hotel", parent_code="MOF", route_seq=4)),
    ("K", "ACB2", "總空調自設分表", dict(side="shared", parent_code="MOF", route_seq=5)),
    ("M", "ACMP1", "商場空調", dict(side="mall", parent_code="CAM", route_seq=6)),
    ("Q", "01L01", "商場 1F 水洗機", dict(side="mall", parent_code="CAM", route_seq=7, floor="1F")),
    ("S", "03L01", "商場 3F 靜電機", dict(side="mall", parent_code="CAM", route_seq=8, floor="3F")),
    ("O", "ACMP2", "飯店空調", dict(side="hotel", parent_code="CAM", route_seq=9)),
    ("U", "4HEPA", "泰市場 #1 內外場", dict(side="hotel", parent_code="ACB3", group_key="thai6", route_seq=20, floor="4F")),
    ("W", "4HEPB", "泰市場 #2 外場", dict(side="hotel", parent_code="ACB3", group_key="thai6", route_seq=21, floor="4F")),
    ("Y", "4HERD", "泰市場 #3 廚房內場", dict(side="hotel", parent_code="ACB3", group_key="thai6", route_seq=22, floor="4F")),
    ("AA", "4HERE", "泰市場 #4 廚房內外場", dict(side="hotel", parent_code="ACB3", group_key="thai6", route_seq=23, floor="4F")),
    ("AC", "B1HELD", "泰市場 B1 點心房", dict(side="hotel", parent_code="ACB3", group_key="thai6", route_seq=24, floor="B1")),
    ("AE", "THAI-EXT", "泰市場 #5 廚房內場白鐵箱（泰市場另接）", dict(side="hotel", parent_code="ACB3", group_key="thai6", route_seq=25, floor="4F")),
    ("AG", "4AHR", "#6 玖尹宴會廳", dict(side="hotel", parent_code="ACB3", group_key="hotel_sub", route_seq=26, floor="4F")),
    ("AI", "4HARF", "#7 戶外花園", dict(side="hotel", parent_code="ACB3", group_key="hotel_sub", route_seq=27, floor="4F")),
    ("AK", "B1TEL", "電信盤 CH2", dict(side="mall", parent_code="ACB1", group_key="public", route_seq=30, floor="B1")),
    ("AM", "B4FP", "消防泵盤 CH3", dict(side="mall", parent_code="ACB1", group_key="public", route_seq=31, floor="B4")),
    ("AO", "B4CW", "揚水泵盤 CH4", dict(side="mall", parent_code="ACB1", group_key="public", route_seq=32, floor="B4")),
    ("AQ", "B4CP", "汙廢水泵盤 CH5", dict(side="mall", parent_code="ACB1", group_key="public", route_seq=33, floor="B4")),
    ("AS", "B4RW", "雨水回收 CH7", dict(side="mall", parent_code="ACB1", group_key="public", route_seq=34, floor="B4")),
    ("AU", "B1CS", "垃圾儲藏室", dict(side="mall", parent_code="ACB1", group_key="public", route_seq=35, floor="B1")),
    ("AW", "EMP1", "集合電表（不計入合計）", dict(side="shared", parent_code=None, route_seq=40, allow_zero=True)),
]
F3_WATER = [
    ("BA", "W-TOTAL", "總水錶", dict(side="shared", parent_code=None, route_seq=50)),
    ("BC", "W-MALL", "商場水錶", dict(side="mall", parent_code="W-TOTAL", route_seq=51)),
    ("BE", "W-HOTEL", "飯店水錶", dict(side="hotel", parent_code="W-TOTAL", route_seq=52)),
    ("BG", "W-THAI", "泰市場水錶（在飯店水錶內）", dict(side="hotel", parent_code="W-HOTEL", route_seq=53, floor="4F")),
]
F3_ROWS = [(11, date(PYP, PM, PM_END), PREV, True), (12, date(2026, MONTH, 1), PERIOD, False), (13, date(2026, MONTH, 15), PERIOD, False),
           (14, date(2026, MONTH, 25), PERIOD, False), (15, date(2026, MONTH, M_END), PERIOD, True)]
ACBOX_ROWS = [(2, date(PYP, PM, PM_END), PREV, True), (3, date(2026, MONTH, 1), PERIOD, False), (4, date(2026, MONTH, 15), PERIOD, False),
              (5, date(2026, MONTH, 25), PERIOD, False), (6, date(2026, MONTH, M_END), PERIOD, True)]
THAI_PRICE_ROWS = {"4HEPA": 70, "4HEPB": 71, "4HERD": 72, "4HERE": 73, "B1HELD": 74, "THAI-EXT": 75}


def ref(k: str, sheet: str, cell: str) -> str:
    return f"{FNAME[k]}｜{sheet}!{cell}"


def num(x):
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(str(x).strip())
    except ValueError:
        return None


def resolve_dir(path: str) -> str:
    """--dir 應給水電資料夾；若給成檔案或子資料夾，往上找到含全部來源檔的那一層。"""
    cur = os.path.abspath(path.strip().strip('"'))
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    probe = cur
    while True:
        if all(os.path.exists(os.path.join(probe, rel)) for rel in [v for v in FILES.values() if v]):
            if probe != cur:
                print(f"[utility] --dir 應為水電資料夾，已自動改用：{probe}")
            return probe
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    missing = [rel for rel in [v for v in FILES.values() if v] if not os.path.exists(os.path.join(cur, rel))]
    sys.exit("[utility] 找不到來源檔。--dir 請給「20261128商場與飯店水電管理」資料夾（不是單一 Excel）。\n"
             f"目前：{cur}\n缺少：\n  " + "\n  ".join(missing))


def load(base: str):
    wbF, wbV = {}, {}
    for k, rel in FILES.items():
        if rel is None:  # 該月沒有可匯入的檔案（例如充電樁）
            continue
        if rel.endswith(".xlsx"):
            p = os.path.join(base, rel)
            wbF[k] = openpyxl.load_workbook(p, keep_links=False)
            wbV[k] = openpyxl.load_workbook(p, data_only=True, keep_links=False)
    return wbF, wbV


def upsert_meter(db, code, name, kind, **kw):
    mt = db.query(M.UtilityMeter).filter(M.UtilityMeter.code == code).first()
    if mt is None:
        mt = M.UtilityMeter(code=code, name=name, kind=kind)
        db.add(mt)
    mt.name, mt.kind = name, kind
    for k, v in kw.items():
        setattr(mt, k, v)
    db.flush()
    return mt


def get_session(db, task, d, period, month_end):
    s = db.query(M.UtilitySession).filter(M.UtilitySession.task_type == task, M.UtilitySession.read_date == d).first()
    if s is None:
        s = M.UtilitySession(task_type=task, read_date=d, period=period, is_month_end=month_end)
        db.add(s)
    s.period, s.is_month_end = period, month_end
    s.status = "submitted"
    s.submitted_by = "Excel 匯入"
    db.flush()
    return s


def put_reading(db, mt, sess, face, src, note=None):
    if face is None:
        return
    rd = db.query(M.UtilityReading).filter(M.UtilityReading.session_id == sess.id, M.UtilityReading.meter_id == mt.id).first()
    if rd is None:
        rd = M.UtilityReading(session_id=sess.id, meter_id=mt.id)
        db.add(rd)
    rd.face_value = face
    rd.cumulative_value = face
    rd.rollover = False
    rd.source_ref = src
    rd.note = note
    rd.entered_by = "Excel 匯入"
    rd.status = "ok"


def put_input(db, key, value, src, note=None, text=None):
    r = db.query(M.UtilityMonthlyInput).filter(M.UtilityMonthlyInput.period == PERIOD, M.UtilityMonthlyInput.key == key).first()
    if r is None:
        r = M.UtilityMonthlyInput(period=PERIOD, key=key)
        db.add(r)
    r.value_num, r.value_text, r.source_ref, r.note, r.updated_by = value, text, src, note, "Excel 匯入"


def import_f3(db, wbF, wbV):
    ws = wbV["f3"][SHEET_F3]
    meters = {}
    for col, code, name, kw in F3_POWER:
        meters[code] = upsert_meter(db, code, name, "power", route="building", excel_ref=ref("f3", SHEET_F3, f"{col}11:{col}15"), **kw)
    for col, code, name, kw in F3_WATER:
        meters[code] = upsert_meter(db, code, name, "water", route="building", excel_ref=ref("f3", SHEET_F3, f"{col}11:{col}15"), **kw)
    for row, d, period, me in F3_ROWS:
        sess = get_session(db, "building", d, period, me)
        for col, code, _, _ in F3_POWER + F3_WATER:
            v = num(ws[f"{col}{row}"].value)
            note = None
            # 10月才有的人工修正：只在 AE15 為已知誤植值 133600 時套用；其它月份（如 9月 AE15 空白）保留檔案原值
            if code == "THAI-EXT" and row == 15 and v == 133600:
                xl = v
                v = num(wbV["f4"]["2026年電表"]["BV75"].value)
                note = (f"抄表檔 AE15 為 {xl:,.0f}（疑似數字順序顛倒，且 AE16 被手改為 133600）；"
                        f"採專櫃計收表 BV75 的 {v:,.0f}。見需求彙整第七節 7.1 第 1 項。")
            put_reading(db, meters[code], sess, v, ref("f3", SHEET_F3, f"{col}{row}"), note)
    # 空調箱
    wa = wbV["f3"][AC_SHEET]
    cols = ["C", "E", "G", "I", "K", "M", "O", "Q", "S", "U", "W"]
    for i, col in enumerate(cols):
        code = str(wa[f"{col}1"].value).strip()
        meters[code] = upsert_meter(db, code, f"空調箱 {code}", "ac_box", route="building", side="mall", parent_code="ACMP1",
                                    group_key="acbox", route_seq=60 + i, excel_ref=ref("f3", AC_SHEET, f"{col}2:{col}6"))
    for row, d, period, me in ACBOX_ROWS:
        sess = get_session(db, "building", d, period, me)
        for col in cols:
            code = str(wa[f"{col}1"].value).strip()
            put_reading(db, meters[code], sess, num(wa[f"{col}{row}"].value), ref("f3", AC_SHEET, f"{col}{row}"))
    return meters


# ── 依表頭文字找欄位（每月版面會右移，不能寫死欄字母） ─────────────────────────
def _hdr(ws, col, row):
    v = ws[f"{col}{row}"].value
    return str(v).strip() if v is not None else ""

def tenant_cols(ws, month: int) -> dict:
    """專櫃電表：回傳本月與上月的 MGL/MEL 讀數欄、本月用量欄、收費欄（以表頭文字搜尋）。"""
    from openpyxl.utils import get_column_letter as gl
    prev_m = month - 1 if month > 1 else 12
    found = {}
    for c in range(1, ws.max_column + 1):
        L = gl(c)
        r1 = _hdr(ws, L, 1)
        if r1 == f"{month}/25抄錶" and "cur_mgl" not in found:
            found["cur_mgl"], found["cur_mel"] = L, gl(c + 1)
        elif r1 == f"{prev_m}/25抄錶" and "prev_mgl" not in found:
            found["prev_mgl"], found["prev_mel"] = L, gl(c + 1)
        elif r1 == f"{month}月使用度數" and "use_mgl" not in found:
            found["use_mgl"], found["use_mel"] = L, gl(c + 1)
        elif r1 == f"{month}月收費" and "fee" not in found:
            found["fee"] = L
    missing = [k for k in ("cur_mgl", "prev_mgl", "use_mgl", "fee") if k not in found]
    if missing:
        raise RuntimeError(f"專櫃電表找不到欄位 {missing}（月份 {month}）")
    return found

def water_cols(ws, month: int) -> dict:
    """專櫃水表：以「MM月25日」表頭找上月與本月讀數欄；用量與收費為本月讀數欄右邊兩欄。"""
    from openpyxl.utils import get_column_letter as gl, column_index_from_string as ci
    prev_hdr, cur_hdr = f"{(month - 1) if month > 1 else 12}月25日", f"{month}月25日"
    cols = {}
    for c in range(1, ws.max_column + 1):
        L = gl(c)
        if _hdr(ws, L, 2) == cur_hdr and "cur" not in cols:
            cols["cur"] = L
        if _hdr(ws, L, 2) == prev_hdr and "prev" not in cols:
            cols["prev"] = L
    if "cur" not in cols or "prev" not in cols:
        raise RuntimeError(f"專櫃水表找不到 {prev_hdr} 或 {cur_hdr}")
    cols["use"] = gl(ci(cols["cur"]) + 1)
    cols["fee"] = gl(ci(cols["cur"]) + 2)
    return cols


def import_tenants(db, wbF, wbV, meters):
    wf, wv = wbF["f4"]["2026年電表"], wbV["f4"]["2026年電表"]
    C = tenant_cols(wv, MONTH)
    s_prev = get_session(db, "tenant_power", date(PYP, PM, 25), PREV, True)
    s_mid = get_session(db, "tenant_mid", date(2026, MONTH, 15), PERIOD, False)
    s_end = get_session(db, "tenant_power", date(2026, MONTH, 25), PERIOD, True)
    mid_of: dict[int, int] = {}
    for r in range(3, 67):
        bw = wf[f"{C['use_mgl']}{r}"].value
        m = re.match(rf"={C['cur_mgl']}(\d+)-{C['cur_mgl']}(\d+)", str(bw or ""))
        if m:
            mid_of[r] = int(m.group(2))
    mids = set(mid_of.values())
    group_of: dict[int, str] = {}
    cur_group = None
    for r in range(3, 67):
        ca = wf[f"{C['fee']}{r}"].value
        if ca is not None:
            a = wv[f"A{r}"].value
            cur_group = (str(a).strip() if a else str(wv[f"B{r}"].value or f"row{r}").strip())
            if isinstance(ca, (int, float)) and not isinstance(ca, bool):
                put_input(db, f"tenant_fee_override:{cur_group}", float(ca), ref("f4", "2026年電表", f"{C['fee']}{r}"), "人工金額（臨時櫃／特約）")
        group_of[r] = cur_group
    seq = 100
    for r in range(3, 67):
        if r in mids or r == 37:
            continue
        a = wv[f"A{r}"].value
        code = str(a).strip() if a else ("3-02N" if r == 39 else None)
        if not code:
            continue
        s = mid_of.get(r)
        brand = str(wv[f"B{r}"].value or "").strip() or None
        for ph, ccur, cprev, fcol in (("MGL", C["cur_mgl"], C["prev_mgl"], C["use_mgl"]), ("MEL", C["cur_mel"], C["prev_mel"], C["use_mel"])):
            if wf[f"{fcol}{r}"].value is None:
                continue
            end_v = num(wv[f"{ccur}{r}"].value)
            prev_v = num(wv[f"{cprev}{s or r}"].value)
            mid_v = num(wv[f"{ccur}{s}"].value) if s else None
            if end_v is None and prev_v is None:
                continue
            seq += 1
            p_after = num(wv[f"BY{r}"].value)
            p_before = num(wv[f"BY{s}"].value) if s else p_after
            mcode = f"T-E:{code}:{ph}"
            mt = upsert_meter(
                db, mcode, f"{code} {brand or ''} {ph}".replace("  ", " ").strip(), "tenant_power", route="tenant", side="mall",
                parent_code="ACB1", group_key="tenant", tenant_code=code, brand_name=brand, billing_group=group_of[r],
                deduct_group=("3-01" if r == 39 else None), price_summer=p_before, price_nonsummer=p_after, fee_round=True,
                route_seq=seq, excel_ref=ref("f4", "2026年電表", f"{ccur}{r}" + (f"／{ccur}{s}" if s else "")),
                notes=("九華樓新增電表：用量加到九華樓、從驢子扣除（③ BX37＝-BX39）" if r == 39 else None),
            )
            put_reading(db, mt, s_prev, prev_v, ref("f4", "2026年電表", f"{cprev}{s or r}"))
            if s:
                put_reading(db, mt, s_mid, mid_v, ref("f4", "2026年電表", f"{ccur}{s}"))
            put_reading(db, mt, s_end, end_v, ref("f4", "2026年電表", f"{ccur}{r}"))
    for code, row in THAI_PRICE_ROWS.items():
        mt = meters[code]
        mt.billing_group = "THAI"
        mt.price_summer = mt.price_nonsummer = num(wv[f"BY{row}"].value)
        mt.fee_round = False
    # 專櫃水（獨立場次 tenant_water，與專櫃電分開）
    ww_f, ww = wbF["f4"]["2026年水費"], wbV["f4"]["2026年水費"]
    W = water_cols(ww, MONTH)
    s_prev = get_session(db, "tenant_water", date(PYP, PM, 25), PREV, True)
    s_end = get_session(db, "tenant_water", date(2026, MONTH, 25), PERIOD, True)
    grp = None
    for r in list(range(4, 39)) + [41]:
        if ww_f[f"{W['fee']}{r}"].value is not None:
            grp = str(ww[f"A{r}"].value or "").strip() or grp
        a = ww[f"A{r}"].value
        if not a:
            continue
        code = str(a).strip()
        pv, ev = num(ww[f"{W['prev']}{r}"].value), num(ww[f"{W['cur']}{r}"].value)
        if pv is None and ev is None:
            continue
        seq += 1
        mt = upsert_meter(db, f"TW:{code}", f"{code} {ww[f'B{r}'].value or ''} 水錶".strip(), "tenant_water", route="tenant",
                          side="mall", parent_code=("W-THAI" if r == 41 else "W-MALL"),
                          group_key=("thai_water" if r == 41 else "tenant_water"), tenant_code=code,
                          brand_name=str(ww[f"B{r}"].value or "").strip() or None, billing_group=grp,
                          price_summer=num(ww[f"C{r}"].value), price_nonsummer=num(ww[f"C{r}"].value), route_seq=seq,
                          excel_ref=ref("f4", "2026年水費", f"{W['prev']}{r}／{W['cur']}{r}"))
        put_reading(db, mt, s_prev, pv, ref("f4", "2026年水費", f"{W['prev']}{r}"))
        put_reading(db, mt, s_end, ev, ref("f4", "2026年水費", f"{W['cur']}{r}"))


def import_water_bill(db, wbV, meters):
    ws = wbV["w"][SHEET_W_READ]
    for row, d, period in ((4, date(PYP, PM, PM_END), PREV), (11, date(2026, MONTH, M_END), PERIOD)):
        sess = get_session(db, "water_bill", d, period, True)
        for col, code in (("C", "W-TOTAL"), ("E", "W-HOTEL"), ("G", "W-THAI"), ("I", "W-MALL")):
            put_reading(db, meters[code], sess, num(ws[f"{col}{row}"].value), ref("w", SHEET_W_READ, f"{col}{row}"))
    wd = wbV["w"][SHEET_W_BILL]
    data = {"kwh": num(ws["D14"].value), "water_fee": num(wd["O5"].value), "basic_fee": num(wd["O4"].value),
            "ebill_rebate": num(wd["O6"].value), "total": num(wd["H5"].value), "bill_from": "2026-09-01", "bill_to": "2026-09-30",
            "taiwater_meter_prev": num(wd["E5"].value)}
    srcs = {"kwh": ref("w", SHEET_W_READ, "D14"), "water_fee": ref("w", SHEET_W_BILL, "O5"),
            "basic_fee": ref("w", SHEET_W_BILL, "O4"), "ebill_rebate": ref("w", SHEET_W_BILL, "O6"),
            "total": ref("w", SHEET_W_BILL, "H5"), "taiwater_meter_prev": ref("w", SHEET_W_BILL, "E5")}
    put_bill(db, "water", data, srcs)


def put_bill(db, t, data, srcs):
    b = db.query(M.UtilityBill).filter(M.UtilityBill.period == PERIOD, M.UtilityBill.bill_type == t).first()
    if b is None:
        b = M.UtilityBill(period=PERIOD, bill_type=t)
        db.add(b)
    b.data, b.source_refs, b.updated_by = data, srcs, "Excel 匯入"


def import_tou_prices(db, wbV):
    """三段式電費單價主檔：若尚無任何版本，以 ② 202609分攤計價表 J6:J12 建立初始版本（生效月份待確認）。"""
    if S.tou_versions(db):
        return
    ws = wbV["f2"][SHEET_F2_BILL]
    prices = [num(ws[f"J{r}"].value) for r in range(6, 13)]
    S.save_tou_version(db, "2026-01", prices, f"初始值：{ref('f2', '202609分攤計價表', 'J6:J12')}；實際生效月份待確認", "Excel 匯入")


def import_power_bill(db, wbV):
    ws = wbV["f2"][SHEET_F2_BILL]
    tou = []
    for r in range(6, 13):
        tou.append({"band": str(ws[f"I{r}"].value).strip(), "price": num(ws[f"J{r}"].value), "kwh": num(ws[f"K{r}"].value)})
    ind = wbV["f2"]["飯店商場電費指標總表-Fion更新"]
    data = {
        "tou": tou, "mof_kwh": num(wbV["f3"][SHEET_F3]["H26"].value), "basic_fee": num(ws["J39"].value),
        "pf_adjust": num(ws["J45"].value), "price_adjust": num(ws["J47"].value), "outage_deduct": 0.0,
        "ebill_deduct": num(ws["J51"].value), "total_amount": num(wbV["f1"][CLAIM_POWER]["B11"].value),
        "demand_peak": num(ind["E91"].value), "demand_semi": num(ind["F91"].value), "demand_sat": num(ind["G91"].value),
        "demand_off": num(ind["H91"].value), "pf_percent": num(ind["I91"].value),
    }
    srcs = {"tou": ref("f2", SHEET_F2_BILL, "I6:K12"), "mof_kwh": ref("f3", SHEET_F3, "H26"),
            "basic_fee": ref("f2", SHEET_F2_BILL, "J39"), "pf_adjust": ref("f2", SHEET_F2_BILL, "J45"),
            "price_adjust": ref("f2", SHEET_F2_BILL, "J47"), "ebill_deduct": ref("f2", SHEET_F2_BILL, "J51"),
            "total_amount": ref("f1", CLAIM_POWER, "B11"), "demand_peak": ref("f2", "飯店商場電費指標總表-Fion更新", "E91"),
            "demand_semi": ref("f2", "飯店商場電費指標總表-Fion更新", "F91"), "demand_sat": ref("f2", "飯店商場電費指標總表-Fion更新", "G91"),
            "demand_off": ref("f2", "飯店商場電費指標總表-Fion更新", "H91"), "pf_percent": ref("f2", "飯店商場電費指標總表-Fion更新", "I91")}
    put_bill(db, "power", data, srcs)


def import_inputs(db, wbF, wbV):
    k = wbV["f1"]["2026水電費 "]
    for key, cell in (("revenue_budget", "K1"), ("revenue_actual", "K2"), ("chiller_fee", "K3"), ("tenant_water_fee_reported", "K4"),
                      ("tenant_power_fee_reported", "K5"), ("water_budget", "K6"), ("occupancy", "K10"), ("power_budget", "K31"),
                      ("avg_temp", "K33"), ("hotel_revenue", "K48")):
        put_input(db, key, num(k[cell].value), ref("f1", "2026水電費", cell))
    put_input(db, "invoice_count", num(wbV["f1"]["水費分析-請款附件"]["N79"].value), ref("f1", "水費分析-請款附件", "N79"))
    o79 = str(wbF["f1"]["電費分析-請款附件"]["O79"].value)
    m = re.match(r"=\((\d+)\+", o79)
    put_input(db, "thai_other_fee", float(m.group(1)) if m else None, ref("f1", "電費分析-請款附件", "O79"), "公式 =(90913+228071)*1.05 的第一項，來源待確認")
    put_input(db, "override.thai_kwh", num(wbV["f2"][SHEET_F2_BILL]["K30"].value), ref("f2", SHEET_F2_BILL, "K30"),
              "② K30 為人工輸入 31,592；算法待協理確認（專櫃表泰市場合計 32,259）。確認後可刪除此覆寫，改用系統校正值。")
    evr = wbV["evr"]["2026年度充電樁營收 "]
    before = sum(num(evr[f"H{r}"].value) or 0 for r in (10, 11, 12))
    put_input(db, "ev_half_year_before", before, ref("evr", "2026年度充電樁營收", "H10:H12"), "2026 下半年（7～9 月）充電樁電費＋回饋金")
    for key, rel in FILES.items():
        put_input(db, f"excel.{key}", None, None, None, text=rel)


def import_ev_csv(db, path):
    import csv
    from datetime import datetime
    with open(path, encoding="cp950", newline="") as f:
        rows = [r for r in csv.reader(f, delimiter="\t") if r and r[0].strip()]
    for r in rows[1:]:
        try:
            day = datetime.strptime(r[0].strip(), "%Y/%m/%d").date()
        except ValueError:
            continue
        kwh = num(r[1]) if len(r) > 1 else None
        row = db.query(M.UtilityEvDaily).filter(M.UtilityEvDaily.day == day).first()
        if row is None:
            row = M.UtilityEvDaily(day=day, period=PERIOD)
            db.add(row)
        row.kwh = kwh or 0
        row.source_ref = f"{os.path.basename(path)}｜{r[0].strip()}"


def import_ev(db, wbV):
    if not FILES.get("ev"):
        print(f"[utility] {PERIOD} 沒有已設定的充電樁檔，略過充電樁匯入")
        return
    ev_path = os.path.join(BASE_DIR_FOR_EV, FILES["ev"]) if BASE_DIR_FOR_EV else None
    if ev_path and ev_path.lower().endswith(".csv"):
        return import_ev_csv(db, ev_path)
    ws = wbV["ev"][wbV["ev"].sheetnames[0]]
    for r in range(2, 33):
        d = ws[f"A{r}"].value
        if d is None:
            continue
        day = d.date() if hasattr(d, "date") else d
        row = db.query(M.UtilityEvDaily).filter(M.UtilityEvDaily.day == day).first()
        if row is None:
            row = M.UtilityEvDaily(day=day, period=PERIOD)
            db.add(row)
        row.kwh = num(ws[f"B{r}"].value) or 0
        row.source_ref = ref("ev", wbV["ev"].sheetnames[0], f"B{r}")


def import_base_stations(db, base):
    import docx
    meters = {
        "CHT": upsert_meter(db, "CHT", "中華電信基地台", "external", route="external", side="external", parent_code="ACB1", group_key="ext",
                            billing_group="CHT", price_summer=7.17, price_nonsummer=7.17, route_seq=1, floor="RF",
                            excel_ref=f"{FNAME['cht']}（內文）"),
        "TWM-RF": upsert_meter(db, "TWM-RF", "台灣大哥大基地台（RF 頂樓）", "external", route="external", side="external", parent_code="ACB1",
                               group_key="ext", billing_group="TWM", price_summer=7.17, price_nonsummer=7.17, route_seq=2, floor="RF",
                               excel_ref=f"{FNAME['twm']}（表格）"),
        "TWM-B1": upsert_meter(db, "TWM-B1", "台灣大哥大基地台（B1F）", "external", route="external", side="external", parent_code="ACB1",
                               group_key="ext", billing_group="TWM", price_summer=7.17, price_nonsummer=7.17, route_seq=3, floor="B1",
                               excel_ref=f"{FNAME['twm']}（表格）"),
    }
    s_prev = get_session(db, "external", date(PYP, PM, 25), PREV, True)
    s_end = get_session(db, "external", date(2026, MONTH, 25), PERIOD, True)
    txt = "\n".join(p.text for p in docx.Document(os.path.join(base, FILES["cht"])).paragraphs)
    v = [float(x) for x in re.findall(r"抄表度數為(\d+)度", txt)]
    put_reading(db, meters["CHT"], s_prev, v[0], f"{FNAME['cht']}｜內文：{PM}月25日抄表度數")
    put_reading(db, meters["CHT"], s_end, v[1], f"{FNAME['cht']}｜內文：{MONTH}月25日抄表度數")
    d = docx.Document(os.path.join(base, FILES["twm"]))
    cells = " ".join(c.text for t in d.tables for r in t.rows for c in r.cells)
    def grab(pat):
        return float(re.search(pat, cells).group(1))
    put_reading(db, meters["TWM-RF"], s_prev, grab(rf"RF頂樓{PM}月25日抄表度數:(\d+)"), f"{FNAME['twm']}｜表格：RF頂樓{PM}月25日")
    put_reading(db, meters["TWM-RF"], s_end, grab(rf"RF頂樓{MONTH}月25日抄表度數:(\d+)"), f"{FNAME['twm']}｜表格：RF頂樓{MONTH}月25日")
    put_reading(db, meters["TWM-B1"], s_prev, grab(rf"B1F {PM}月25日抄表度數:(\d+)"), f"{FNAME['twm']}｜表格：B1F {PM}月25日")
    put_reading(db, meters["TWM-B1"], s_end, grab(rf"B1F {MONTH}月25日抄表度數:(\d+)"), f"{FNAME['twm']}｜表格：B1F {MONTH}月25日")


# ── 對數檢查點（Excel 上的計算結果） ─────────────────────────────────────────
KD_THAI = "Excel ① AE15 白鐵箱讀數 133,600 為抄錯（專櫃表 113,360），且 AE16 被手改為 133,600；Portal 採 113,360。請款不受影響（② K30 為人工值 31,592）。"
KD_ACBOX = "④ 以人工修正後的空調箱合計 6,842 計算（AH-R34 月底讀數 64,012 應為 6,401）；Portal 照抄表檔原值，並在讀數驗證標示 R06。"
CHECKPOINTS = [
    ("usage.MOF", "MOF 月度數", "f3", SHEET_F3, "C16", None, 0.5),
    ("cal1.sum", "ACB1＋CAM＋ACB3", "f3", SHEET_F3, "G26", None, 0.5),
    ("cal1.ACB1", "ACB1 第一段校正後", "f3", SHEET_F3, "D29", None, 0.01),
    ("cal1.CAM", "CAM 第一段校正後", "f3", SHEET_F3, "E29", None, 0.01),
    ("cal1.ACB3", "ACB3 第一段校正後", "f3", SHEET_F3, "F29", None, 0.01),
    ("cal2.thai_raw", "泰市場 6 分錶合計", "f3", SHEET_F3, "AF23", KD_THAI, 0.5),
    ("cal2.thai", "泰市場校正後", "f3", SHEET_F3, "N37", KD_THAI, 0.5),
    ("cal3.ACMP1", "ACMP1 第三段校正後", "f3", SHEET_F3, "D44", None, 0.05),
    ("cal3.ACMP2", "ACMP2 第三段校正後", "f3", SHEET_F3, "G44", None, 0.05),
    ("pub.total", "公共用電小計", "f3", SHEET_F3, "AV23", None, 0.5),
    ("f3.mall", "商場總度數（抄表檔）", "f3", SHEET_F3, "K49", KD_THAI, 0.5),
    ("f3.hotel", "飯店總度數（抄表檔）", "f3", SHEET_F3, "Q49", KD_THAI, 0.5),
    ("f3.total", "商場＋飯店（抄表檔）", "f3", SHEET_F3, "S49", None, 0.5),
    ("ac.box_total", "空調箱總計（抄表檔）", "f3", AC_SHEET, "D8", None, 0.5),
    ("bill.kwh", "台電計費度數", "f2", SHEET_F2_BILL, "K13", None, 0.5),
    ("bill.flow", "流動電費", "f2", SHEET_F2_BILL, "L13", None, 0.5),
    ("bill.avg_price", "平均單價", "f2", SHEET_F2_BILL, "J13", None, 0.0000001),
    ("bill.calc_total", "台電帳單（驗算）", "f2", SHEET_F2_BILL, "J53", None, 0.01),
    ("b.acb1", "商場電錶 ACB1（請款）", "f2", SHEET_F2_BILL, "K28", None, 0.5),
    ("b.acb3", "飯店電錶 ACB3（請款）", "f2", SHEET_F2_BILL, "M28", None, 0.5),
    ("b.cam", "CAM（請款）", "f2", SHEET_F2_BILL, "I32", None, 0.5),
    ("b.acmp1", "商場空調 ACMP1（請款）", "f2", SHEET_F2_BILL, "K31", None, 0.5),
    ("b.acmp2", "飯店空調 ACMP2（請款）", "f2", SHEET_F2_BILL, "M31", None, 0.5),
    ("b.wash", "商場 1F 水洗機（請款）", "f2", SHEET_F2_BILL, "K32", None, 0.5),
    ("b.esp", "商場 3F 靜電機（請款）", "f2", SHEET_F2_BILL, "K33", None, 0.5),
    ("b.thai", "泰市場使用度數（請款）", "f2", SHEET_F2_BILL, "K30", None, 0.5),
    ("b.pub_hotel", "公共用電（飯店負擔）", "f2", SHEET_F2_BILL, "L23", None, 0.5),
    ("b.mall_kwh", "商場請款度數", "f2", SHEET_F2_BILL, "K35", None, 0.5),
    ("b.hotel_kwh", "飯店請款度數", "f2", SHEET_F2_BILL, "M35", None, 0.5),
    ("fee.hotel_basic", "飯店基本電費", "f2", SHEET_F2_BILL, "L39", None, 0.01),
    ("fee.mall_basic", "商場基本電費", "f2", SHEET_F2_BILL, "K39", None, 0.01),
    ("fee.mall_flow", "商場流動電費", "f2", SHEET_F2_BILL, "K41", None, 0.01),
    ("fee.hotel_flow", "飯店流動電費", "f2", SHEET_F2_BILL, "L41", None, 0.01),
    ("fee.mall", "商場電費", "f2", SHEET_F2_BILL, "K53", None, 0.5),
    ("fee.hotel", "飯店電費（向飯店請款）", "f2", SHEET_F2_BILL, "L53", None, 0.5),
    ("esg.mall_kwh", "商場度數（ESG）", "f2", SHEET_F2_BILL, "E33", None, 0.5),
    ("esg.hotel_kwh", "飯店度數（ESG）", "f2", SHEET_F2_BILL, "G33", None, 0.5),
    ("esg.mall_fee", "商場電費（ESG）", "f2", SHEET_F2_BILL, "E49", None, 0.5),
    ("esg.hotel_fee", "飯店電費（ESG）", "f2", SHEET_F2_BILL, "F49", None, 0.5),
    ("esg.carbon", "碳排量", "f2", "飯店商場電費指標總表-Fion更新", "K91", None, 0.5),
    ("esg.dui", "全棟 DUI", "f2", "飯店商場電費指標總表-Fion更新", "T91", None, 0.001),
    ("esg.eui_hotel", "飯店 EUI", "f2", "飯店商場電費指標總表-Fion更新", "X91", None, 0.001),
    ("esg.eui_mall", "商場 EUI", "f2", "飯店商場電費指標總表-Fion更新", "AB91", None, 0.001),
    ("tenant.mgl", "專櫃 1MGL 度數", "f4", "2026年電表", "BP67", None, 0.05),
    ("tenant.mel", "專櫃 1MEL 度數", "f4", "2026年電表", "BQ67", None, 0.05),
    ("tenant.fee_mall", "專櫃電費小計", "f4", "2026年電表", "BT67", None, 0.5),
    ("tenant.thai_kwh", "泰市場分錶度數", "f4", "2026年電表", "BQ77", None, 0.5),
    ("tenant.thai_fee", "泰市場電費", "f4", "2026年電表", "BT77", None, 0.01),
    ("tenant.fee_total", "專櫃＋泰市場電費", "f4", "2026年電表", "BT78", None, 0.01),
    ("tw.kwh", "專櫃用水度數", "f4", "2026年水費", "AH39", None, 0.5),
    ("tw.fee", "專櫃水費", "f4", "2026年水費", "AI39", None, 0.5),
    ("tw.thai_kwh", "泰市場用水（收費）", "f4", "2026年水費", "AH42", None, 0.5),
    ("tw.thai_fee", "泰市場水費（收費）", "f4", "2026年水費", "AI42", None, 0.5),
    ("tw.total_fee", "商場水費收費合計", "f4", "2026年水費", "AI43", None, 0.5),
    ("w.mall_kwh", "商場用水（校正後）", "w", SHEET_W_READ, "J16", None, 0.5),
    ("w.hotel_cal", "飯店用水（校正後）", "w", SHEET_W_READ, "F16", None, 0.5),
    ("w.hotel_kwh", "飯店用水（扣泰市場）", "w", SHEET_W_READ, "F19", None, 0.5),
    ("w.thai_kwh", "泰市場用水", "w", SHEET_W_READ, "H19", None, 0.5),
    ("w.unit", "水費平均單價", "w", SHEET_W_BILL, "F13", None, 0.00001),
    ("w.mall_fee", "商場水費應繳", "w", SHEET_W_BILL, "G18", None, 0.01),
    ("w.hotel_fee", "飯店水費應繳", "w", SHEET_W_BILL, "Q18", None, 0.01),
    ("w.thai_fee", "泰市場水費應繳", "w", SHEET_W_BILL, "G26", None, 0.01),
    ("w.check_total", "水費驗算總額", "w", SHEET_W_BILL, "Q29", None, 0.5),
    ("ev.kwh", "充電樁 10 月電量", "ev", None, "B33", None, 0.01),
    ("ev.total", "充電樁電費＋回饋金", "evr", "2026年度充電樁營收 ", "H13", None, 0.01),
    ("ev.half_total", "充電樁下半年合計", "evr", "2026年度充電樁營收 ", "H17", None, 0.01),
    ("an.mall_meter", "商場電錶度數（ACB1－公設65%）", "f1", "電費分析-請款附件", "F170", None, 0.5),
    ("ext.base_kwh", "基地台度數", "f1", "電費分析-請款附件", "I170", None, 0.5),
    ("ev.kwh", "充電樁度數（電量分析）", "f1", "電費分析-請款附件", "J170", None, 0.01),
    ("an.public_kwh", "商場公區度數", "f1", "電費分析-請款附件", "K170", None, 0.05),
    ("ac.box_total", "空調箱度數（電量分析）", "f1", "電費分析-請款附件", "P170", KD_ACBOX, 0.5),
    ("ac.chiller", "冰水主機度數（電量分析）", "f1", "電費分析-請款附件", "Q170", KD_ACBOX, 0.5),
    ("an.ext_fee", "基地台＋充電樁金額", "f1", "電費分析-請款附件", "J79", None, 0.01),
    ("an.tenant_fee_taxed", "專櫃金額（含稅）", "f1", "電費分析-請款附件", "K79",
     "Excel 用營業提供的專櫃電費 1,553,923；Portal 用專櫃計收表算出的 1,553,925.13（差 2.13×1.05）。", 0.01),
    ("ac.chiller", "冰水主機（商場空調度數記錄）", "f1", "商場空調度數記錄", "N50", "Excel N50 公式引用 9 月 ACMP1（141,557）；另見空調箱說明。" + KD_ACBOX, 0.5),
    ("claim.water_total", "春大直水費（含泰市場）", "f1", "水費分析-請款附件", "C79", None, 0.5),
    ("an.tenant_water_taxed", "專櫃水費（含稅）", "f1", "水費分析-請款附件", "E79", None, 0.01),
    ("an.water_public_kwh", "公共用水度", "f1", "水費分析-請款附件", "G160", None, 0.5),
    ("an.water_kpo", "管理部 KPO（公共用水）", "f1", "水費分析-請款附件", "T160", None, 0.01),
    ("claim.power_hotel", "請款單：飯店分攤電費", "f1", CLAIM_POWER, "H6", None, 0.5),
    ("claim.power_mall", "請款單：春大直電費", "f1", CLAIM_POWER, "C11", None, 0.5),
    ("claim.power_mall_kwh", "請款單：春大直度數", "f1", CLAIM_POWER, "G11", None, 0.5),
    ("claim.power_total_kwh", "請款單：總度數", "f1", CLAIM_POWER, "F11", "請款單誤植 405,400（應為 705,400）。", 0.5),
    ("claim.water_mall", "請款單：商場水費", "f1", CLAIM_WATER, "H7", "請款單 G7 汙水下水道費誤植 24,303（應為 24,305），合計少 1 元。", 0.5),
    ("claim.water_thai", "請款單：泰市場水費", "f1", CLAIM_WATER, "H8", None, 0.5),
    ("b.hotel_kwh", "飯店用電度數（2026水電費）", "f1", "2026水電費 ", "K43", None, 0.5),
    ("b.mall_raw", "商場總用電量（2026水電費）", "f1", "2026水電費 ", "K60", None, 0.5),
]


def import_checkpoints(db, wbV):
    db.query(M.UtilityExcelCheckpoint).filter(M.UtilityExcelCheckpoint.period == PERIOD).delete()
    C = tenant_cols(wbV["f4"]["2026年電表"], MONTH)
    W = water_cols(wbV["f4"]["2026年水費"], MONTH)
    OVR = {
        "tenant.mgl": f"{C['use_mgl']}67", "tenant.mel": f"{C['use_mel']}67", "tenant.fee_mall": f"{C['fee']}67",
        "tenant.thai_kwh": f"{C['use_mel']}77", "tenant.thai_fee": f"{C['fee']}77", "tenant.fee_total": f"{C['fee']}78",
        "tw.kwh": f"{W['use']}39", "tw.fee": f"{W['fee']}39", "tw.thai_kwh": f"{W['use']}42",
        "tw.thai_fee": f"{W['fee']}42", "tw.total_fee": f"{W['fee']}43",
    }
    for key, label, fk, sheet, cell, kd, tol in CHECKPOINTS:
        cell = OVR.get(key, cell)
        if fk not in wbV:  # 9月的充電樁檔是 csv，無法用 openpyxl 讀；略過這些對數點
            print(f"[utility] 略過對數點 {key}（來源 {fk} 非 xlsx）")
            continue
        ws = wbV[fk][sheet or wbV[fk].sheetnames[0]]
        val = num(ws[cell].value)
        sname = (sheet or wbV[fk].sheetnames[0]).strip()
        CKPT_REPORT.append((key, label, FNAME[fk], f"{sname}!{cell}", val, "缺值" if val is None else "ok"))
        db.add(M.UtilityExcelCheckpoint(period=PERIOD, node_key=key, label=label, excel_file=FNAME[fk],
                                        excel_cell=f"{sname}!{cell}", excel_value=val, tolerance=tol, known_diff=kd))
    bs = [("ext.cht_kwh", "中華電信基地台度數", "cht", 1564), ("ext.cht_fee", "中華電信電費", "cht", 11213),
          ("ext.twm_kwh", "台灣大哥大基地台度數", "twm", 1524), ("ext.twm_fee", "台灣大哥大電費", "twm", 10927)]
    for key, label, fk, val in bs:
        db.add(M.UtilityExcelCheckpoint(period=PERIOD, node_key=key, label=label, excel_file=FNAME[fk], excel_cell="內文",
                                        excel_value=val, tolerance=0.5))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=r"C:\OneDrive\_Ragic\myDoc\20261128商場與飯店水電管理")
    ap.add_argument("--period", default=PERIOD, help="月份，例如 2026-08（已在模組載入時讀取，這裡只為通過參數檢查）")
    ap.add_argument("--dry-run", action="store_true", help="跑完整匯入與對數但最後 rollback，不寫入資料庫")
    args = ap.parse_args()
    args.dir = resolve_dir(args.dir)
    global BASE_DIR_FOR_EV
    BASE_DIR_FOR_EV = args.dir
    engine.echo = False
    Base.metadata.create_all(bind=engine, tables=[t.__table__ for t in (
        M.UtilityMeter, M.UtilityParam, M.UtilitySession, M.UtilityReading, M.UtilityBill, M.UtilityMonthlyInput,
        M.UtilityEvDaily, M.UtilityClose, M.UtilityExcelCheckpoint, M.UtilityAuditLog)])
    wbF, wbV = load(args.dir)
    db = SessionLocal()
    try:
        S.seed_default_params(db)
        meters = import_f3(db, wbF, wbV)
        import_tenants(db, wbF, wbV, meters)
        import_water_bill(db, wbV, meters)
        import_tou_prices(db, wbV)
        import_power_bill(db, wbV)
        import_inputs(db, wbF, wbV)
        import_ev(db, wbV)
        import_base_stations(db, args.dir)
        import_checkpoints(db, wbV)
        db.flush()  # 先寫入讀數，ensure_sessions 才不會把只有外部讀數的場次刪掉
        S.ensure_sessions(db, PERIOD)
        if args.dry_run:
            print("[utility] 對數點 Excel 值（dry-run，未寫入）：")
            for key, label, fname, cellref, val, status in CKPT_REPORT:
                print(f"  {status:4s} {key:<22s} {label[:14]:<14s} {str(val):>14s}  {fname[:30]} {cellref}")
            n_missing = sum(1 for r in CKPT_REPORT if r[5] == "缺值")
            print(f"[utility] 共 {len(CKPT_REPORT)} 個對數點，缺值 {n_missing} 個")
            db.rollback()
            print("[utility] --dry-run：已 rollback，資料庫未變更")
            return
        db.commit()
        n_m = db.query(M.UtilityMeter).count()
        n_r = db.query(M.UtilityReading).count()
        print(f"[utility] 匯入完成：電錶 {n_m}、讀數 {n_r}、檢查點 {db.query(M.UtilityExcelCheckpoint).count()}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
