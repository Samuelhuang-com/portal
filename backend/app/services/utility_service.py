"""
商場與飯店水電管理 — 資料存取、驗證、組裝（docs/SPEC_utility_billing.md）

職責：
  - 參數解析（依生效月份）
  - 由讀數算出各錶本期用量，組成 CalcInput 交給 utility_calc_service.calculate()
  - 讀數輸入的即時驗證（§6.1 V-R*）與大西瓜加總驗證（§6.3 V-S*）
  - 本月任務、場次、帳單、每月輸入、月結、Excel 對數
所有函式都吃同步 Session（CLAUDE.md §5：不可改回 async）。
"""
from __future__ import annotations

import calendar
import os
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.utility import (
    UtilityAuditLog, UtilityBill, UtilityClose, UtilityEvDaily, UtilityExcelCheckpoint, UtilityMeter, UtilityTenantPrice,
    UtilityMonthlyInput, UtilityParam, UtilityReading, UtilitySession, UtilityTenantWaterPrice,
)
from app.services import utility_calc_service as calc

# ── 參數預設值（主檔可改；匯入時寫入 utility_params） ───────────────────────────
DEFAULT_PARAMS: list[tuple[str, Any, str]] = [
    ("public_hotel_ratio", 0.65, "公共電盤：飯店負擔比例（樓地板面積）"),
    ("acmp2_thai_ratio", 0.10, "飯店空調 ACMP2：泰市場比例"),
    ("hotel_contract_kw", 1200, "飯店契約容量 kW"),
    ("contract_kw", 1750, "全棟契約容量 kW"),
    ("hotel_basic_factor", 0.65, "飯店基本電費係數"),
    ("basic_price_summer", 223.6, "夏月經常契約單價 元/kW"),
    ("basic_price_nonsummer", 166.9, "非夏月經常契約單價 元/kW"),
    ("ebill_mall", -6, "電子帳單扣減：商場"),
    ("ebill_hotel", -4, "電子帳單扣減：飯店"),
    ("ct_ratio", 2000, "電錶記錄：CT 倍率（Excel「*2000」，用於 電錶 日用量 ×倍率）"),
    ("avg_price_decimals", 7, "平均單價小數位數"),
    ("second_calibration", "bill_kwh_ratio", "第二次校正：bill_kwh_ratio＝×計費度數÷MOF 度數；none＝不做（待確認）"),
    ("power_tail_to", "mall", "電費度數尾差歸屬（mall／hotel，待確認）"),
    ("esg_tail_to", "hotel", "ESG 口徑度數尾差歸屬"),
    ("water_basic_mall_ratio", 0.35, "台水基本費：商場比例"),
    ("water_conservation_rate", 0.5, "水源保育與回饋費 元/度"),
    ("water_sewer_rate", 5, "汙水下水道使用費 元/度"),
    ("water_fee_adjust", -1, "水費各方尾差調整（現行 -1，待確認）"),
    ("water_kpo_price", 25.5, "管理部 KPO 公共用水單價"),
    ("ext_price_base_station", 7.17, "基地台電費單價 元/度"),
    ("ev_price", 6.13, "充電樁電費單價 元/度"),
    ("ev_feedback_rate", 1, "充電樁回饋金 元/度"),
    ("carbon_factor", 0.466, "碳排係數 kg/度"),
    ("area_hotel", 14696.96, "飯店面積 m²"),
    ("area_mall", 7654.61, "商場面積 m²"),
    ("thr_daily_ratio", 3, "驗證：日均用量為上一場次幾倍以上警示"),
    ("thr_yoy_pct", 0.30, "驗證：與去年同月差異比例警示"),
    ("thr_sum_pct", 0.03, "驗證：分錶加總與上層錶差異比例警示"),
    ("thr_cam_split_pct", 0.10, "驗證：空調分錶加總與 CAM 差異比例警示"),
    ("thr_water_pct", 0.05, "驗證：商場＋飯店水錶與總水錶差異比例警示"),
    # 建議抄表日（2026-11-30）：只提醒、不強制；逗號分隔日數，L＝月底
    ("suggest_days.building", "1,15,25,L", "建議抄表日：全棟定期抄表（L＝月底）"),
    ("suggest_days.tenant_power", "25", "建議抄表日：專櫃電抄表"),
    ("suggest_days.tenant_water", "25", "建議抄表日：專櫃水抄表"),
    ("suggest_days.tenant_mid", "15", "建議抄表日：專櫃季節切換加抄（僅 5、10 月）"),
    ("suggest_days.external", "25", "建議抄表日：基地台抄表"),
    ("suggest_days.water_bill", "L", "建議抄表日：台水計費讀數"),
]
TEXT_PARAMS = {"second_calibration", "power_tail_to", "esg_tail_to", "suggest_days.building", "suggest_days.tenant_power", "suggest_days.tenant_water",
               "suggest_days.tenant_mid", "suggest_days.external", "suggest_days.water_bill"}

INPUT_FIELDS: list[tuple[str, str]] = [
    ("revenue_actual", "商場營業額－實際（未稅）"),
    ("revenue_budget", "商場營業額－預算（未稅）"),
    ("chiller_fee", "空調冰水主機收費（未稅）"),
    ("tenant_power_fee_reported", "營業提供：專櫃電費收費"),
    ("tenant_water_fee_reported", "營業提供：專櫃水費收費"),
    ("power_budget", "電費預算"),
    ("water_budget", "水費預算"),
    ("hotel_revenue", "飯店營收"),
    ("occupancy", "飯店住房率"),
    ("invoice_count", "發票張數"),
    ("avg_temp", "台北市月均溫（℃）"),
    ("thai_other_fee", "泰市場其他收費（電費分析 O79，待確認）"),
    ("ev_half_year_before", "充電樁本半年度本月以前合計（元）"),
    ("override.thai_kwh", "人工覆寫：泰市場請款度數（② K30）"),
]

# 「營業與其他資料」各項目的預設說明（備註欄未填時顯示；使用者填寫的備註優先）
INPUT_FIELD_NOTES: dict[str, str] = {
    "revenue_actual": "商場當月實際營業額（未稅），手動輸入。",
    "revenue_budget": "商場當月營業額預算（未稅），手動輸入。",
    "chiller_fee": "空調冰水主機當月收費（未稅），手動輸入。",
    "tenant_power_fee_reported": "營業回報的專櫃電費收費金額，手動輸入。",
    "tenant_water_fee_reported": "營業回報的專櫃水費收費金額，手動輸入。",
    "power_budget": "當月電費預算，手動輸入。",
    "water_budget": "當月水費預算，手動輸入。",
    "hotel_revenue": "飯店當月營收，手動輸入。",
    "occupancy": "飯店當月住房率，手動輸入。",
    "invoice_count": "當月發票張數，手動輸入。",
    "avg_temp": "臺北平均溫度（℃），由中央氣象署月統計「臺北」列自動抓取，唯讀。",
    "thai_other_fee": "泰市場空調冰水主機收費（未稅），合約固定金額。",
    "ev_half_year_before": "充電樁本半年度（本月以前）收費合計（元），手動輸入。",
    "override.thai_kwh": "泰市場請款度數的人工覆寫（對應 ② K30）；填值會取代系統計算值。",
}

POWER_BILL_FIELDS = [
    ("mof_kwh", "MOF 度數（台電）"), ("basic_fee", "基本電費（含稅）"), ("pf_adjust", "功率因數調整費"),
    ("price_adjust", "電價調整金額"), ("outage_deduct", "停電扣減"), ("ebill_deduct", "電子帳單扣減"),
    ("total_amount", "帳單金額"), ("demand_peak", "尖峰需量 kW"), ("demand_semi", "半尖峰需量 kW"),
    ("demand_sat", "週六半尖峰需量 kW"), ("demand_off", "離峰需量 kW"), ("pf_percent", "功率因數 %"),
]
WATER_BILL_FIELDS = [
    ("kwh", "帳單度數"), ("water_fee", "用水費"), ("basic_fee", "基本費"), ("ebill_rebate", "電子帳單回饋金"),
    ("total", "帳單總金額"), ("bill_from", "計費起日"), ("bill_to", "計費迄日"),
]
TOU_BANDS = [
    "週一~週五 (尖峰夏月)", "週一~週五 (半尖峰夏月)", "週一~週五 (半尖峰非夏月)", "離峰夏月",
    "離峰非夏月", "週六 (半尖峰夏月)", "週六 (半尖峰非夏月)",
]

TASK_LABELS = {
    "building": "全棟定期抄表", "tenant_power": "專櫃電抄表", "tenant_water": "專櫃水抄表", "tenant_mid": "專櫃季節切換加抄",
    "external": "基地台抄表", "water_bill": "台水計費讀數（飯店）",
}


# ── 現行 Excel／Word 檔（相對於 settings.UTILITY_EXCEL_DIR） ─────────────────────
# key 也用在 source_ref 的檔名對照、前端「來源檔」連結。
EXCEL_FILES: dict[str, tuple[str, str]] = {
    "f1": ("2026年水費/2026水電費用統計及請款單.xlsx", "3.1 水電費用統計及請款單（營業資料、分析、請款單）"),
    "f2": ("2026年電費/202610向飯店請款電費資料/2026年電錶記錄及費用計算.xlsx", "3.2 電錶記錄及費用計算（台電帳單、分攤計價、ESG）"),
    "f3": ("2026年電錶記錄-加入飯店表照抄for 核算用/0_2026年10月電錶記錄-加入飯店表照抄for 核算用.xlsx", "3.3 全棟抄表檔（三段比例校正、空調箱）"),
    "f4": ("2026專櫃水電費計收表/202610專櫃水電費計收表.xlsx", "3.4 專櫃水電費計收表"),
    "w": ("2026年水費/202610自來水from飯店/115Y10月自來水實際費用-新式計算式.xlsx", "台水帳單與水費分攤"),
    "cht": ("2026年中華電信基地台電錶計費-每月25號/2026年10月份中華電信基地台電錶.docx", "中華電信基地台（每月 25 日）"),
    "twm": ("2026年台哥大基地台電錶計費-每月25號/2026年10月份台灣大哥大基地台電錶.docx", "台灣大哥大基地台（每月 25 日）"),
    "ev": ("2026年源點充電椿計費-每月31號/20261103充電樁10月用電量.xlsx", "源點充電樁每日電量（每月底）"),
    "evr": ("2026年源點充電椿計費-每月31號/2026源點充樁營收.xlsx", "源點充電樁營收"),
}


# ── 現行 Excel 的伺服器路徑（主檔設定 › 現行 Excel 檔；2026-11-29 21:12） ─────────────
# 根目錄：utility_params key=excel.dir（value_text；effective_from 固定 2000-01），沒設定時退回 .env UTILITY_EXCEL_DIR。
# 各檔相對路徑：key=excel.file.<f1…>，依 effective_from 分版本（檔名每月不同，例如 0_2026年11月…），
# 沒設定時用 EXCEL_FILES 的預設。下載只允許根目錄內、白名單副檔名的檔案。
EXCEL_DIR_KEY = "excel.dir"
EXCEL_FILE_KEY = "excel.file."
EXCEL_DIR_EFF = "2000-01"
EXCEL_EXTS = {".xlsx", ".xlsm", ".xls", ".docx", ".doc", ".pdf", ".csv"}


def excel_dir(db: Session) -> tuple[str, str]:
    """回傳 (根目錄, 來源 portal／env／none)。"""
    from app.core.config import settings
    r = db.query(UtilityParam).filter(UtilityParam.key == EXCEL_DIR_KEY).first()
    if r is not None and (r.value_text or "").strip():
        return r.value_text.strip(), "portal"
    env = (settings.UTILITY_EXCEL_DIR or "").strip()
    return (env, "env") if env else ("", "none")


def excel_file_versions(db: Session) -> dict[str, list[dict[str, Any]]]:
    """key → [{effective_from, relative, updated_by, updated_at}]（新到舊）。"""
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in EXCEL_FILES}
    rows = (db.query(UtilityParam).filter(UtilityParam.key.like(EXCEL_FILE_KEY + "%"))
            .order_by(UtilityParam.effective_from.desc()).all())
    for r in rows:
        k = r.key[len(EXCEL_FILE_KEY):]
        if k in out and r.value_text:
            out[k].append({"effective_from": r.effective_from, "relative": r.value_text, "updated_by": r.updated_by,
                           "updated_at": r.updated_at})
    return out


def excel_file_rel(db: Session, key: str, period: Optional[str] = None,
                   versions: Optional[dict[str, list[dict[str, Any]]]] = None) -> tuple[str, Optional[str]]:
    """回傳 (相對路徑, 生效月份；None＝預設值)。period 為 None 時取最新版本。"""
    vs = (versions if versions is not None else excel_file_versions(db)).get(key, [])
    v = next((x for x in vs if period is None or x["effective_from"] <= period), None)
    return (v["relative"], v["effective_from"]) if v else (EXCEL_FILES[key][0], None)


def safe_excel_path(base: str, rel: str) -> Optional[str]:
    """根目錄內、白名單副檔名才回傳完整路徑（防路徑穿越）。"""
    if not base or not rel:
        return None
    full = os.path.realpath(os.path.join(base, rel.replace("\\", "/").lstrip("/")))
    root = os.path.realpath(base)
    if not (full == root or full.startswith(root.rstrip(os.sep) + os.sep)):
        return None
    if os.path.splitext(full)[1].lower() not in EXCEL_EXTS:
        return None
    return full


def check_relative(rel: str) -> str:
    rel = (rel or "").strip().strip('"').replace("\\", "/")
    if not rel or os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel) or ".." in rel.split("/"):
        raise ValueError("請填根目錄下的相對路徑（例如 2026年電費/xxx.xlsx），不可用絕對路徑或 ..")
    if os.path.splitext(rel)[1].lower() not in EXCEL_EXTS:
        raise ValueError(f"只允許 {', '.join(sorted(EXCEL_EXTS))} 檔")
    return rel


# ── 基本工具 ─────────────────────────────────────────────────────────────────
def f(x) -> Optional[float]:
    if x is None:
        return None
    if isinstance(x, Decimal):
        return float(x)
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def check_period(period: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period or ""):
        raise ValueError("期別格式需為 YYYY-MM")
    return period


def next_period(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{y + 1}-01" if m == 12 else f"{y}-{m + 1:02d}"


def prev_period(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def last_day(period: str) -> date:
    y, m = map(int, period.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def default_summer_weight(period: str) -> float:
    m = int(period.split("-")[1])
    return {5: 0.5, 6: 1.0, 7: 1.0, 8: 1.0, 9: 1.0, 10: 0.5}.get(m, 0.0)


def audit(db: Session, entity: str, entity_id: Any, field: str | None, old: Any, new: Any, reason: str | None, user: str | None):
    db.add(UtilityAuditLog(entity=entity, entity_id=str(entity_id), field=field,
                           old_value=None if old is None else str(old), new_value=None if new is None else str(new),
                           reason=reason, user_name=user))


# ── 參數 ─────────────────────────────────────────────────────────────────────
def get_params(db: Session, period: str) -> dict[str, Any]:
    out: dict[str, Any] = {k: v for k, v, _ in DEFAULT_PARAMS}
    rows = (db.query(UtilityParam).filter(UtilityParam.effective_from <= period, ~UtilityParam.key.like("excel.%"),
                                         ~UtilityParam.key.like(TOU_KEY + "%"))
            .order_by(UtilityParam.key, UtilityParam.effective_from).all())
    for r in rows:
        if r.key == "summer_weight":
            continue
        out[r.key] = r.value_text if r.key in TEXT_PARAMS else f(r.value_num)
    sw = db.query(UtilityParam).filter(UtilityParam.key == "summer_weight", UtilityParam.effective_from == period).first()
    out["summer_weight"] = f(sw.value_num) if sw else default_summer_weight(period)
    return out


def seed_default_params(db: Session, effective_from: str = "2026-01", user: str = "system-seed"):
    for key, val, label in DEFAULT_PARAMS:
        if db.query(UtilityParam).filter(UtilityParam.key == key, UtilityParam.effective_from == effective_from).first():
            continue
        db.add(UtilityParam(key=key, effective_from=effective_from, label=label, updated_by=user,
                            value_text=val if key in TEXT_PARAMS else None,
                            value_num=None if key in TEXT_PARAMS else val))


# ── 場次 ─────────────────────────────────────────────────────────────────────
# 使用者手動存下的空白抄表日（寫在 session.notes）；清空白場次時要保留（2026-12-28）
KEEP_BLANK = "空白抄表日（手動保留）"


def ensure_sessions(db: Session, period: str) -> list[UtilitySession]:
    """回傳本月已有的抄表場次。2026-11-30 起不再預先開日期（依日期登打）：有輸入才建立，沒有讀數的場次清掉。"""
    for sess in db.query(UtilitySession).filter(UtilitySession.period == period).all():
        if sess.notes != KEEP_BLANK and db.query(UtilityReading.id).filter(UtilityReading.session_id == sess.id).first() is None:
            db.delete(sess)
    db.flush()
    return db.query(UtilitySession).filter(UtilitySession.period == period).order_by(UtilitySession.read_date, UtilitySession.task_type).all()


def month_end_session(db: Session, period: str, task_type: str) -> Optional[UtilitySession]:
    """該類別當月「最後一筆」有讀數的場次（不限月底那一天；2026-11-30 決定）。"""
    rows = (db.query(UtilitySession).filter(UtilitySession.period == period, UtilitySession.task_type == task_type)
            .order_by(UtilitySession.read_date.desc()).all())
    for sess in rows:
        if db.query(UtilityReading.id).filter(UtilityReading.session_id == sess.id,
                                              UtilityReading.cumulative_value.isnot(None)).first() is not None:
            return sess
    return None


def _readings_by_meter(db: Session, session: Optional[UtilitySession]) -> dict[int, UtilityReading]:
    if session is None:
        return {}
    return {r.meter_id: r for r in db.query(UtilityReading).filter(UtilityReading.session_id == session.id)}


def meter_usage(db: Session, period: str, task_type: str, meters: list[UtilityMeter]) -> dict[str, Optional[float]]:
    cur = _readings_by_meter(db, month_end_session(db, period, task_type))
    prv = _readings_by_meter(db, month_end_session(db, prev_period(period), task_type))
    out: dict[str, Optional[float]] = {}
    for mt in meters:
        a, b = cur.get(mt.id), prv.get(mt.id)
        if a is None or b is None or a.cumulative_value is None or b.cumulative_value is None:
            out[mt.code] = None
            continue
        out[mt.code] = (f(a.cumulative_value) - f(b.cumulative_value)) * (f(mt.multiplier) or 1.0)
    return out


def get_inputs(db: Session, period: str) -> dict[str, Optional[float]]:
    return {r.key: f(r.value_num) for r in db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period)}


def get_bill(db: Session, period: str, bill_type: str) -> dict[str, Any]:
    b = db.query(UtilityBill).filter(UtilityBill.period == period, UtilityBill.bill_type == bill_type).first()
    data = dict(b.data or {}) if b else {}
    if bill_type == "power":
        data, _ = apply_tou_prices(db, period, data)
    return data


# ── 三段式電費單價（主檔，依生效月份；2026-11-29 20:42） ────────────────────────
# 存在 utility_params：key = tou_price.1～tou_price.7（順序同 TOU_BANDS），同一個 effective_from 為一個版本；
# source_ref 放台電公告說明。某月份使用「生效月份 ≤ 該月」的最新版本。
TOU_KEY = "tou_price."


def tou_versions(db: Session) -> list[dict[str, Any]]:
    rows = (db.query(UtilityParam).filter(UtilityParam.key.like(TOU_KEY + "%"))
            .order_by(UtilityParam.effective_from.desc(), UtilityParam.key).all())
    by: dict[str, dict[str, Any]] = {}
    for r in rows:
        try:
            i = int(r.key[len(TOU_KEY):]) - 1
        except ValueError:
            continue
        if not 0 <= i < len(TOU_BANDS):
            continue
        v = by.setdefault(r.effective_from, {"effective_from": r.effective_from, "prices": [None] * len(TOU_BANDS),
                                             "note": r.source_ref, "updated_by": r.updated_by, "updated_at": r.updated_at})
        v["prices"][i] = f(r.value_num)
        if r.updated_at and (v["updated_at"] is None or r.updated_at > v["updated_at"]):
            v["updated_at"], v["updated_by"] = r.updated_at, r.updated_by
    return list(by.values())


def tenant_price_map(db: Session, period: str) -> dict[str, tuple[Optional[float], Optional[float]]]:
    """專櫃單價版本：每支電錶在該月適用的（夏, 非夏）；沒有版本的電錶不在表內（沿用電錶欄位）。"""
    rows = (db.query(UtilityTenantPrice).filter(UtilityTenantPrice.effective_from <= period)
            .order_by(UtilityTenantPrice.effective_from.desc(), UtilityTenantPrice.id.desc()).all())
    latest: dict[str, Any] = {}
    for r in rows:
        latest.setdefault(r.tenant_code, r)
    out: dict[str, tuple[Optional[float], Optional[float]]] = {}
    for m in db.query(UtilityMeter).filter(UtilityMeter.tenant_code.isnot(None)).all():
        v = latest.get(m.tenant_code)
        if v is None:
            continue
        if m.kind == "tenant_power":   # 2026-12-01：水費單價改由 utility_tenant_water_prices 管理（日期生效）
            out[m.code] = (f(v.price_summer), f(v.price_nonsummer))
    return out


def tenant_water_price_map(db: Session, period: str) -> dict[str, Optional[float]]:
    """專櫃水單價：每個專櫃在該期適用的單價＝生效日不晚於「期末抄表日」的最新版本（2026-12-01 裁示）。
    該期沒有專櫃水月底場次時，以該月最後一天為期末抄表日。"""
    end_s = month_end_session(db, period, "tenant_water")
    if end_s is not None:
        ref = end_s.read_date
    else:
        y, mth = int(period[:4]), int(period[5:7])
        ref = date(y, mth, calendar.monthrange(y, mth)[1])
    rows = (db.query(UtilityTenantWaterPrice).filter(UtilityTenantWaterPrice.effective_date <= ref)
            .order_by(UtilityTenantWaterPrice.effective_date.desc(), UtilityTenantWaterPrice.id.desc()).all())
    out: dict[str, Optional[float]] = {}
    for r in rows:
        out.setdefault(r.tenant_code, f(r.water_price))
    return out


def tou_version_for(db: Session, period: str) -> Optional[dict[str, Any]]:
    return next((v for v in tou_versions(db) if v["effective_from"] <= period), None)


def apply_tou_prices(db: Session, period: str, data: dict[str, Any]) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
    """把啟用中的單價帶入帳單七段（依順序對應）；沒有版本時保留帳單原值。"""
    ver = tou_version_for(db, period)
    if ver is None:
        return data, None
    old = list(data.get("tou") or [])
    tou = []
    for i, band in enumerate(TOU_BANDS):
        row = dict(old[i]) if i < len(old) else {"band": band, "kwh": None}
        row.setdefault("band", band)
        row["price"] = ver["prices"][i]
        tou.append(row)
    data["tou"] = tou
    return data, ver


def save_tou_version(db: Session, effective_from: str, prices: list[float], note: Optional[str], user: Optional[str]) -> None:
    check_period(effective_from)
    if len(prices) != len(TOU_BANDS) or any(p is None or p <= 0 for p in prices):
        raise ValueError(f"七個時段單價都必須大於 0（共 {len(TOU_BANDS)} 個）")
    closed = [c.period for c in db.query(UtilityClose).filter(UtilityClose.status == "closed", UtilityClose.period >= effective_from)]
    if closed:
        raise ValueError(f"{'、'.join(sorted(closed))} 已月結，生效月份不可早於或等於已月結月份（需先解鎖）")
    before = {v["effective_from"]: v for v in tou_versions(db)}.get(effective_from)
    for i, (band, price) in enumerate(zip(TOU_BANDS, prices), start=1):
        key = f"{TOU_KEY}{i}"
        r = db.query(UtilityParam).filter(UtilityParam.key == key, UtilityParam.effective_from == effective_from).first()
        if r is None:
            r = UtilityParam(key=key, effective_from=effective_from, label=f"三段式電費單價：{band}")
            db.add(r)
        old = before["prices"][i - 1] if before else None
        if old != price:
            audit(db, "tou_price", effective_from, band, old, price, note, user)
        r.value_num, r.source_ref, r.updated_by = price, note, user
    db.flush()


def _season_is_summer(d: date) -> bool:
    return (d.month, d.day) >= (5, 16) and (d.month, d.day) <= (10, 15)


def is_thai_tenant(mt: UtilityMeter) -> bool:
    """專櫃電主檔中的泰市場列（收費群組 4F-1～4F-6）。"""
    return bool(re.match(r"4F-\d", mt.billing_group or ""))


# ── 組 CalcInput ────────────────────────────────────────────────────────────────
def build_calc_input(db: Session, period: str) -> calc.CalcInput:
    meters = db.query(UtilityMeter).filter(UtilityMeter.is_active.is_(True)).all()
    by_kind: dict[str, list[UtilityMeter]] = {}
    for mt in meters:
        by_kind.setdefault(mt.kind, []).append(mt)
    building = [mt for mt in meters if mt.route == "building" and mt.kind in ("power", "water")]
    usage = meter_usage(db, period, "building", [mt for mt in building if mt.kind == "power"])
    acbox = meter_usage(db, period, "building", by_kind.get("ac_box", []))
    water_meters = [mt for mt in meters if mt.kind == "water"]
    wb_usage = meter_usage(db, period, "water_bill", water_meters)
    if all(x is None for x in wb_usage.values()):
        wb_usage = meter_usage(db, period, "building", water_meters)
    ext_usage = meter_usage(db, period, "external", by_kind.get("external", []))
    usage.update({k: v for k, v in ext_usage.items()})
    # 全棟水錶（每月 4 次抄表的月用量，供 V-S09 與 Dashboard；計費仍用台水計費期間 wb_usage）
    usage.update(meter_usage(db, period, "building", water_meters))

    # 專櫃電：含季節切換加抄的分段
    end_s = month_end_session(db, period, "tenant_power")
    prev_s = month_end_session(db, prev_period(period), "tenant_power")
    # 專櫃季節加抄（10/15 等）：有 tenant_mid 場次時，前段依加抄日的季節計費、後段依月底季節計費（與現行 Excel 一致）。
    # 2026-12-08 決定恢復（原 2026-11-30 裁示暫不採用）。
    mid_s = (db.query(UtilitySession).filter(UtilitySession.period == period, UtilitySession.task_type == "tenant_mid")
             .order_by(UtilitySession.read_date.desc()).first())
    if mid_s is not None and db.query(UtilityReading.id).filter(UtilityReading.session_id == mid_s.id).first() is None:
        mid_s = None
    cur, prv, mid = _readings_by_meter(db, end_s), _readings_by_meter(db, prev_s), _readings_by_meter(db, mid_s)
    segs: list[calc.TenantSegment] = []
    group_price: dict[str, float] = {}
    tenant_power = by_kind.get("tenant_power", [])
    tp = tenant_price_map(db, period)
    def _ps(mt: UtilityMeter) -> Optional[float]:
        return tp[mt.code][0] if mt.code in tp else f(mt.price_summer)
    def _pn(mt: UtilityMeter) -> Optional[float]:
        return tp[mt.code][1] if mt.code in tp else f(mt.price_nonsummer)
    for mt in tenant_power:
        if mt.billing_group and mt.billing_group not in group_price and mt.deduct_group is None:
            group_price[mt.billing_group] = _pn(mt) or _ps(mt) or 0.0
    for mt in tenant_power:
        is_thai = is_thai_tenant(mt)
        a, b, c = cur.get(mt.id), prv.get(mt.id), mid.get(mt.id)
        if a is None or b is None or a.cumulative_value is None or b.cumulative_value is None:
            continue
        phase = "MEL" if mt.code.endswith(":MEL") else "MGL"
        pieces: list[tuple[float, float]] = []
        if c is not None and c.cumulative_value is not None and mid_s is not None:
            before_summer = _season_is_summer(mid_s.read_date)
            p_before = (_ps(mt) if before_summer else _pn(mt)) or 0.0
            p_after = (_pn(mt) if before_summer else _ps(mt)) or 0.0
            pieces.append((f(c.cumulative_value) - f(b.cumulative_value), p_before))
            pieces.append((f(a.cumulative_value) - f(c.cumulative_value), p_after))
        else:
            summer = _season_is_summer(end_s.read_date) if end_s else False
            pieces.append((f(a.cumulative_value) - f(b.cumulative_value),
                           (_ps(mt) if summer else _pn(mt)) or 0.0))
        for use, price in pieces:
            segs.append(calc.TenantSegment(mt.billing_group or mt.tenant_code or mt.code, mt.code, use, price,
                                           bool(mt.fee_round), is_thai, phase))
            if mt.deduct_group:
                segs.append(calc.TenantSegment(mt.deduct_group, mt.code, -use, group_price.get(mt.deduct_group, price),
                                               True, False, phase))
    # 泰市場電費只算一次（2026-12-28）：專櫃電 4F 各列有讀數時以它為準；都沒有讀數的月份才用全棟泰市場分錶
    thai_from_tenant = any(s.is_thai for s in segs)
    for mt in ([] if thai_from_tenant else meters):
        if mt.billing_group == "THAI" and mt.kind == "power":
            use = usage.get(mt.code)
            if use is not None:
                segs.append(calc.TenantSegment("THAI", mt.code, use, f(mt.price_nonsummer) or 0.0, False, True, "THAI"))
    overrides = {}
    for r in db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period,
                                                 UtilityMonthlyInput.key.like("tenant_fee_override:%")):
        overrides[r.key.split(":", 1)[1]] = f(r.value_num)

    # 專櫃水
    tw_usage = meter_usage(db, period, "tenant_water", by_kind.get("tenant_water", []))
    tw_price = tenant_water_price_map(db, period)
    tw_groups: dict[str, dict] = {}
    thai_water_price = None  # 泰市場水錶單價（該水錶本月沒抄時，「帶入」改用全棟水錶 W-THAI 計算）
    for mt in by_kind.get("tenant_water", []):
        if "泰市場" in (mt.billing_group or mt.code):
            wp0 = tw_price.get(mt.tenant_code) if mt.tenant_code else None
            thai_water_price = wp0 if wp0 is not None else _pn(mt)
        use = tw_usage.get(mt.code)
        if use is None:
            continue
        gname = mt.billing_group or mt.code
        wp = tw_price.get(mt.tenant_code) if mt.tenant_code else None
        g = tw_groups.setdefault(gname, {"code": gname, "usage": 0.0, "price": (wp if wp is not None else _pn(mt)) or 0.0,
                                         # 泰市場水錶（群組 thai_water 或名稱含「泰市場」）不計入專櫃水費（2026-12-28）
                                         "is_thai": mt.group_key == "thai_water" or "泰市場" in gname})
        g["usage"] += use

    ev_rows = db.query(UtilityEvDaily).filter(UtilityEvDaily.period == period).all()
    ev = sum(f(r.kwh) or 0.0 for r in ev_rows) if ev_rows else None
    inputs = get_inputs(db, period)
    return calc.CalcInput(
        thai_water_price=thai_water_price,
        period=period,
        usage={k: v for k, v in usage.items()},
        acbox_usage=acbox,
        tenant_segments=segs,
        tenant_fee_override=overrides,
        tenant_water=list(tw_groups.values()),
        water_bill_usage=wb_usage,
        ext_usage=ext_usage,
        ev_kwh=ev,
        bill_power=get_bill(db, period, "power"),
        bill_water=get_bill(db, period, "water"),
        inputs=inputs,
        params=get_params(db, period),
        ev_half_year_before=inputs.get("ev_half_year_before") or 0.0,
    )


THAI6_CODES = ["4HEPA", "4HEPB", "4HERD", "4HERE", "B1HELD", "THAI-EXT"]
THAI6_LABEL = {"THAI-EXT": "泰市場另接"}


def thai_formula_note(nodes: dict) -> str | None:
    """「人工覆寫：泰市場請款度數」的備註：依目前抄錶用量動態組出六分錶加總公式；資料不足時回傳 None。"""
    parts, total = [], 0.0
    for c in THAI6_CODES:
        n = nodes.get(f"usage.{c}")
        if n is None or n.value is None:
            return None
        parts.append(f"{THAI6_LABEL.get(c, c)} {n.value:,.0f}")
        total += n.value
    return " + ".join(parts) + f" = {total:,.0f}（泰市場六分錶合計）"


def run_calc(db: Session, period: str) -> dict[str, calc.Node]:
    return calc.calculate(build_calc_input(db, period))


# ── 讀數驗證（§6.1） ───────────────────────────────────────────────────────────
WARN_TEXT = {
    "R03": "讀數小於上次（若錶已跨一輪請勾選「跨一輪」；換錶請填備註）",
    "R03R": "跨一輪：已依錶面最大值換算",
    "R05": "與去年同月用量差異超過門檻",
    "R06": "日均用量與上一場次差距過大",
    "R07": "本次用量為 0",
    "R08": "讀數與同場次另一顆錶完全相同（可能抄錯欄）",
    "R09": "讀數位數與上次不同",
    "R10": "面值超過錶頭最大值（換算已停用，請確認錶頭最大值或讀數）",
}


def previous_reading(db: Session, meter_id: int, before: date, task_type: Optional[str] = None) -> Optional[tuple[UtilityReading, UtilitySession]]:
    """同一電錶、同一抄表類別的前一筆有效累計值（2026-11-30：不跨類別比對，避免全棟與台水互相干擾）。"""
    q = (db.query(UtilityReading, UtilitySession)
         .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
         .filter(UtilityReading.meter_id == meter_id, UtilitySession.read_date < before,
                 UtilityReading.cumulative_value.isnot(None)))
    if task_type:
        q = q.filter(UtilitySession.task_type == task_type)
    row = q.order_by(UtilitySession.read_date.desc()).first()
    return (row[0], row[1]) if row else None


def evaluate_reading(db: Session, mt: UtilityMeter, sess: UtilitySession, rd: UtilityReading, params: dict) -> tuple[str, list[str]]:
    """依 §6.1 回傳 (status, codes)。status: ok／warn／error／unreadable／empty。"""
    if rd.unreadable_reason:
        return "unreadable", []
    if rd.face_value is None:
        return "empty", []
    codes: list[str] = []
    prev = previous_reading(db, mt.id, sess.read_date, sess.task_type)
    cum = f(rd.cumulative_value)
    if prev:
        p_rd, p_sess = prev
        p_cum = f(p_rd.cumulative_value)
        if cum is not None and p_cum is not None and cum < p_cum:
            over = ["R10"] if (_over_max(mt.max_reading, f(rd.face_value)) or _over_max(mt.max_reading, f(p_rd.face_value))) else []
            return "error", over + ["R03"]
        if rd.rollover:
            codes.append("R03R")
        use = (cum - p_cum) if (cum is not None and p_cum is not None) else None
        days = (sess.read_date - p_sess.read_date).days or 1
        if use is not None:
            if use == 0 and not mt.allow_zero:
                pp = previous_reading(db, mt.id, p_sess.read_date, sess.task_type)
                if pp and f(pp[0].cumulative_value) is not None and p_cum - f(pp[0].cumulative_value) > 0:
                    codes.append("R07")
            pp = previous_reading(db, mt.id, p_sess.read_date, sess.task_type)
            if pp and f(pp[0].cumulative_value) is not None:
                p_use = p_cum - f(pp[0].cumulative_value)
                p_days = (p_sess.read_date - pp[1].read_date).days or 1
                if p_use > 0 and use > 0:
                    ratio = (use / days) / (p_use / p_days)
                    thr = float(params.get("thr_daily_ratio") or 3)
                    if ratio > thr or ratio < 1 / thr:
                        codes.append("R06")
        if rd.face_value is not None and p_rd.face_value is not None:
            wrapped = _can_wrap(mt.max_reading, f(p_rd.face_value), f(rd.face_value)) and f(rd.face_value) < f(p_rd.face_value)   # 錶頭歸零自動換算，不是位數異常
            if len(str(int(abs(f(rd.face_value))))) != len(str(int(abs(f(p_rd.face_value))))) and not rd.rollover and not wrapped:
                codes.append("R09")
    if _over_max(mt.max_reading, f(rd.face_value)) or (prev and _over_max(mt.max_reading, f(prev[0].face_value))):
        codes.append("R10")
    same = (db.query(UtilityReading).filter(UtilityReading.session_id == sess.id, UtilityReading.id != rd.id,
                                            UtilityReading.face_value == rd.face_value).first())
    if same is not None and f(rd.face_value) and f(rd.face_value) > 1000:
        codes.append("R08")
    status = "warn" if any(c in ("R05", "R06", "R07", "R08", "R10") for c in codes) else "ok"
    return status, codes


def _wrap_step(mx: float) -> float:
    """錶頭歸零後下一個最小刻度的增量：整數錶為 1，最大值為一位小數（如 99999.9）則為 0.1。
    以最大值去掉尾隨 0 後的小數位數決定，避免小數錶的換算少算／多算。"""
    exp = Decimal(str(mx)).normalize().as_tuple().exponent
    return float(Decimal(1).scaleb(exp)) if exp < 0 else 1.0


def _over_max(mx: Optional[float], face: Optional[float]) -> bool:
    """面值超過錶頭最大值（資料異常，R10）。未設定最大值或面值為空時不判定。"""
    return bool(mx) and face is not None and face > mx


def _can_wrap(mx: Optional[float], p_face: Optional[float], face: Optional[float]) -> bool:
    """可以套用歸零換算的條件：有設定最大值，且上期與本期面值都不超過最大值（2026-12-16）。"""
    return bool(mx) and p_face is not None and face is not None and p_face <= mx and face <= mx


def _step_cumulative(p_face: Optional[float], p_cum: Optional[float], face: Optional[float],
                     mx: Optional[float], rollover: bool) -> tuple[Optional[float], bool]:
    """由上一筆（面值、累計）推算本筆累計；回傳 (累計, 是否跨輪)。
    面值變小（錶頭歸零）或使用者勾選跨輪時，依錶頭最大值換算：累計 = 上期累計 + (最大值+刻度-上期面值) + 本期面值（刻度見 _wrap_step）。
    2026-12-16：上期或本期面值超過最大值時不套用換算（避免出現負的換算項），改用一般差額並由 R10 警示。
    未設定錶頭最大值時無法換算，跨輪維持舊行為（累計＝面值）。"""
    if face is None:
        return None, bool(rollover)
    if p_face is None or p_cum is None:          # 第一筆：累計＝面值
        return face, bool(rollover)
    if _can_wrap(mx, p_face, face):
        if bool(rollover) or face < p_face:
            step = _wrap_step(mx)
            return p_cum + (mx + step - p_face) + face, True
    elif rollover and not mx:
        return face, True
    return p_cum + (face - p_face), False


def rechain_meter(db: Session, mt: UtilityMeter, task_type: Optional[str], from_date: date) -> None:
    """自 from_date（含）起，依前一筆累計重算該電錶每筆累計值，確保換算鏈不斷（2026-12-08）。
    只寫累計值，不改使用者勾選的 rollover 旗標；狀態（V-R）由呼叫端重新驗證。"""
    prev = previous_reading(db, mt.id, from_date, task_type)
    p_face = f(prev[0].face_value) if prev else None
    p_cum = f(prev[0].cumulative_value) if prev else None
    mx = f(mt.max_reading)
    q = (db.query(UtilityReading)
         .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
         .filter(UtilityReading.meter_id == mt.id, UtilitySession.read_date >= from_date))
    if task_type:
        q = q.filter(UtilitySession.task_type == task_type)
    for rd in q.order_by(UtilitySession.read_date).all():
        face = f(rd.face_value)
        cum, _wrapped = _step_cumulative(p_face, p_cum, face, mx, bool(rd.rollover))
        rd.cumulative_value = cum
        if cum is not None:
            p_face, p_cum = face, cum
    db.flush()


def apply_reading(db: Session, mt: UtilityMeter, sess: UtilitySession, face: Optional[float], *, rollover: bool = False,
                  unreadable_reason: Optional[str] = None, note: Optional[str] = None, user: Optional[str] = None,
                  source_ref: Optional[str] = None, params: Optional[dict] = None) -> UtilityReading:
    rd = db.query(UtilityReading).filter(UtilityReading.session_id == sess.id, UtilityReading.meter_id == mt.id).first()
    old = None
    if rd is None:
        rd = UtilityReading(session_id=sess.id, meter_id=mt.id)
        db.add(rd)
    else:
        old = f(rd.face_value)
    rd.face_value = face
    rd.unreadable_reason = unreadable_reason or None
    rd.rollover = bool(rollover)
    rd.note = note
    rd.entered_by = user
    rd.entered_at = datetime.now()
    if source_ref is not None:
        rd.source_ref = source_ref
    db.flush()
    rechain_meter(db, mt, sess.task_type, sess.read_date)   # 本筆與之後各筆的累計一併重算
    st, codes = evaluate_reading(db, mt, sess, rd, params or get_params(db, sess.period))
    rd.status = st
    rd.warn_codes = ",".join(codes) or None
    if old is not None and old != face:
        audit(db, "reading", rd.id, "face_value", old, face, note, user)
    return rd


# ── 加總驗證（§6.3） ──────────────────────────────────────────────────────────
def sum_checks(nodes: dict[str, calc.Node], params: dict, water_total: Optional[float]) -> list[dict]:
    def val(k):
        n = nodes.get(k)
        return None if n is None or n.value is None else float(n.value)

    def pct(a, b):
        return None if (a is None or not b) else (a - b) / b

    out = []

    def add(code, label, a, b, level, ok, detail):
        out.append({"code": code, "label": label, "left": a, "right": b, "diff": None if a is None or b is None else a - b,
                    "pct": pct(a, b), "status": "ok" if ok else level, "detail": detail})

    u = lambda c: val(f"usage.{c}")  # noqa: E731
    s1 = val("cal1.sum")
    mof = u("MOF")
    p = pct(s1, mof)
    add("V-S01", "ACB1＋CAM＋ACB3 vs MOF 用量", s1, mof, "warn", p is not None and abs(p) <= params["thr_sum_pct"], "警示門檻 ±%g%%" % (params["thr_sum_pct"] * 100))
    p = pct(u("ACB2"), u("CAM"))
    add("V-S02", "ACB2 vs CAM", u("ACB2"), u("CAM"), "warn", p is not None and abs(p) <= params["thr_sum_pct"], "警示門檻 ±%g%%" % (params["thr_sum_pct"] * 100))
    s3 = val("cal3.sum")
    p = pct(s3, u("CAM"))
    add("V-S03", "ACMP1＋01L01＋03L01＋ACMP2 vs CAM", s3, u("CAM"), "warn", p is not None and abs(p) <= params["thr_cam_split_pct"], "警示門檻 ±%g%%" % (params["thr_cam_split_pct"] * 100))
    t = val("cal2.thai_raw")
    add("V-S04", "泰市場 6 分錶合計 ≤ ACB3", t, u("ACB3"), "error", t is not None and u("ACB3") is not None and t <= u("ACB3"), "子錶不可大於上層錶")
    bx = val("ac.box_total")
    add("V-S05", "空調箱合計 ≤ ACMP1", bx, u("ACMP1"), "error", bx is not None and u("ACMP1") is not None and bx <= u("ACMP1"), "子錶不可大於上層錶")
    sub = (val("pub.total") or 0) + (val("ext.base_kwh") or 0) + (val("ev.kwh") or 0)
    add("V-S06", "公共電盤＋基地台＋充電樁 ≤ ACB1", sub, u("ACB1"), "error", u("ACB1") is not None and sub <= u("ACB1"), "子錶不可大於上層錶")
    mk, hk, bk = val("b.mall_kwh"), val("b.hotel_kwh"), val("bill.kwh")
    add("V-S07", "商場＋飯店請款度數＝帳單計費度數", None if mk is None or hk is None else mk + hk, bk, "error",
        mk is not None and hk is not None and bk is not None and abs(mk + hk - bk) < 0.5, "必須相等")
    fc = val("fee.check")
    # 商場、飯店電費各自 ROUND（同現行 Excel K53／L53），可能差 1 元尾差：≤1 元為警示（不擋月結），>1 元才是錯誤。
    # 尾差歸屬待確認（SPEC §13 第 3 項）；2026-11-29 21:36 月結版本測試時發現。
    s8 = None if fc is None else (val("fee.mall") or 0) + (val("fee.hotel") or 0)
    s8_level = "error" if fc is None or abs(fc) > 1.5 else "warn"
    add("V-S08", "商場＋飯店電費＝帳單金額", s8, val("bill.total_amount"), s8_level, fc is not None and abs(fc) < 0.5,
        "必須相等；差 1 元以內為兩邊各自四捨五入的尾差（歸屬待確認），超過 1 元為錯誤")
    wm, wh = val("usage.W-MALL"), val("usage.W-HOTEL")
    ws = None if wm is None or wh is None else wm + wh
    p = pct(ws, water_total)
    add("V-S09", "商場＋飯店水錶 vs 總水錶", ws, water_total, "warn", p is not None and abs(p) <= params["thr_water_pct"], "警示門檻 ±%g%%" % (params["thr_water_pct"] * 100))
    return out


# ── Excel 對數（SPEC §6.5）─────────────────────────────────────────────────────
def compare_checkpoints(db: Session, period: str, nodes: Optional[dict[str, calc.Node]] = None) -> dict[str, Any]:
    """把 Portal 計算結果逐一對 Excel 檢查點。

    status：match（在容差內）／known（不一致但已登記原因）／mismatch（不一致且無說明）／missing（Portal 無此節點）
    """
    from app.models.utility import UtilityExcelCheckpoint
    nodes = nodes if nodes is not None else run_calc(db, period)
    rows = []
    cnt = {"match": 0, "known": 0, "mismatch": 0, "missing": 0}
    for cp in db.query(UtilityExcelCheckpoint).filter(UtilityExcelCheckpoint.period == period).order_by(UtilityExcelCheckpoint.id).all():
        nd = nodes.get(cp.node_key)
        pv = None if nd is None else nd.value
        xv = f(cp.excel_value)
        tol = f(cp.tolerance) or 0.5
        if pv is None:
            st = "missing"
            diff = None
        else:
            diff = None if xv is None else pv - xv
            ok = diff is not None and abs(diff) <= tol + 1e-9
            st = "match" if ok else ("known" if cp.known_diff else "mismatch")
        cnt[st] += 1
        rows.append({
            "node_key": cp.node_key, "label": cp.label, "excel_file": cp.excel_file, "excel_cell": cp.excel_cell,
            "excel_value": xv, "portal_value": pv, "diff": diff, "tolerance": tol, "status": st,
            "known_diff": cp.known_diff, "formula": None if nd is None else nd.formula,
            "portal_excel_ref": None if nd is None else nd.excel,
        })
    return {"period": period, "summary": cnt, "total": len(rows), "rows": rows}


def revalidate_readings(db: Session, period: str) -> list[dict]:
    """重跑該月所有讀數的單筆驗證（V-R），回寫 status／warn_codes，回傳有警示的清單。"""
    params = get_params(db, period)
    out = []
    rows = (db.query(UtilityReading, UtilitySession, UtilityMeter)
            .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
            .join(UtilityMeter, UtilityMeter.id == UtilityReading.meter_id)
            .filter(UtilitySession.period == period).order_by(UtilitySession.read_date, UtilityMeter.route_seq).all())
    for rd, sess, mt in rows:
        st, codes = evaluate_reading(db, mt, sess, rd, params)
        rd.status, rd.warn_codes = st, ",".join(codes) or None
        if codes:
            out.append({"meter": mt.code, "name": mt.name, "read_date": sess.read_date.isoformat(), "task_type": sess.task_type,
                        "face_value": f(rd.face_value), "status": st, "codes": codes,
                        "text": "；".join(WARN_TEXT.get(c, c) for c in codes), "source_ref": rd.source_ref, "note": rd.note})
    db.flush()
    return out


def full_verify(db: Session, period: str) -> dict[str, Any]:
    """三層驗證一次跑完：① 讀數（V-R）② 加總（V-S）③ Excel 對數。"""
    nodes = run_calc(db, period)
    params = get_params(db, period)
    wt = nodes.get("usage.W-TOTAL")
    checks = sum_checks(nodes, params, None if wt is None else wt.value)
    ld = last_day(period)
    for t, label in (("building", "全棟"),):   # 台水計費期間依台水帳單（例 10/30），不檢查
        me = month_end_session(db, period, t)
        if me is not None and me.read_date != ld and date.today() > ld:
            checks.append({"code": "V-S10", "label": f"{label}月底未抄（最後一筆 {me.read_date.isoformat()}）", "left": None,
                           "right": None, "diff": None, "pct": None, "status": "warn",
                           "detail": "月用量以當月最後一筆計算；若應抄到月底請補登"})
    return {
        "period": period,
        "readings": revalidate_readings(db, period),
        "sum_checks": checks,
        "excel": compare_checkpoints(db, period, nodes),
    }


# ── 專櫃名稱依生效月份（2026-12-08）────────────────────────────────────────────
def tenant_name_versions(db: Session, tenant_code: str) -> list:
    from app.models.utility import UtilityTenantName
    return (db.query(UtilityTenantName).filter(UtilityTenantName.tenant_code == tenant_code)
            .order_by(UtilityTenantName.effective_from, UtilityTenantName.id).all())


def name_at(versions: list, period: str, fallback: Optional[str] = None) -> Optional[str]:
    """某月份適用的名稱：生效月份不晚於該月的最近版本；早於第一筆版本者沿用最早版本。"""
    if not versions:
        return fallback
    hit = [v for v in versions if v.effective_from <= period]
    return (hit[-1] if hit else versions[0]).brand_name


def tenant_name_map(db: Session, period: str) -> dict[str, Optional[str]]:
    """全部專櫃在某月份的名稱（月表、報表用）。沒有名稱版本的專櫃沿用電錶上的名稱。"""
    from app.models.utility import UtilityMeter, UtilityTenantName
    out: dict[str, Optional[str]] = {}
    for v in db.query(UtilityTenantName).order_by(UtilityTenantName.tenant_code, UtilityTenantName.effective_from, UtilityTenantName.id).all():
        out.setdefault(v.tenant_code, None)
    by_code: dict[str, list] = {}
    for v in db.query(UtilityTenantName).order_by(UtilityTenantName.effective_from, UtilityTenantName.id).all():
        by_code.setdefault(v.tenant_code, []).append(v)
    for code, vs in by_code.items():
        out[code] = name_at(vs, period)
    for m in db.query(UtilityMeter).filter(UtilityMeter.tenant_code.isnot(None)).all():
        if m.tenant_code not in by_code:
            out.setdefault(m.tenant_code, m.brand_name)
    return out
