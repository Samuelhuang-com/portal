"""
商場與飯店水電管理 Router — /api/v1/utility/*（docs/SPEC_utility_billing.md §8）

權限（role_permissions.PERMISSION_DEFINITIONS 群組「商場與飯店水電管理」）：
  utility_view        查看（Dashboard、報表、ESG、對數）
  utility_read_entry  抄表輸入（全棟／專櫃／基地台／台水計費讀數）
  utility_bill_entry  帳單與外部資料輸入（台電、台水、充電樁、營業資料）
  utility_close       月結／解鎖
  utility_admin       主檔設定
另可用 .env UTILITY_ALLOWED_EMAILS 限定人員（留空＝不限制）。
"""
from __future__ import annotations

import json
import os
from datetime import datetime as _dt
import uuid
from datetime import date, datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.dependencies import get_current_user, get_user_permissions
from app.models.user import User
from app.models.utility import (
    UtilityAuditLog, UtilityBill, UtilityClose, UtilityCloseVersion, UtilityEvDaily, UtilityMeter, UtilityMonthlyInput, UtilityParam,
    UtilityReading, UtilitySession,
)
from app.services import utility_calc_service as calc
from app.services import utility_matrix_service as MX
from app.services import utility_service as S
from app.services import utility_cwa_temp as UTS
from app.services import utility_ev_sync as EVS


def _allowed_emails() -> set[str]:
    raw = (settings.UTILITY_ALLOWED_EMAILS or "").replace(";", ",")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def _allowlist(current_user: User = Depends(get_current_user)) -> User:
    allow = _allowed_emails()
    if allow and (current_user.email or "").lower() not in allow:
        raise HTTPException(403, "此功能目前只開放給指定人員（UTILITY_ALLOWED_EMAILS）")
    return current_user




def _need(*keys: str):
    def checker(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        perms = get_user_permissions(current_user.id, db)
        if "*" in perms or any(k in perms for k in keys):
            return current_user
        raise HTTPException(403, f"權限不足（需要 {' 或 '.join(keys)}）")
    return checker


VIEW = ("utility_view", "utility_read_entry", "utility_bill_entry", "utility_close", "utility_admin")


def _uname(u: User) -> str:
    return getattr(u, "full_name", None) or u.email


def _period(p: str) -> str:
    try:
        return S.check_period(p)
    except ValueError as e:
        raise HTTPException(422, str(e))


def _closed(db: Session, period: str) -> bool:
    c = db.query(UtilityClose).filter(UtilityClose.period == period).first()
    return bool(c and c.status == "closed")


def _guard_open(db: Session, period: str):
    if _closed(db, period):
        raise HTTPException(409, f"{period} 已月結鎖定，需先由月結權限人員解鎖")


# 檔名 → (檔案代號, 生效月份, 相對路徑, 是否存在)；每個請求前依 DB 設定刷新（30 秒快取）
_FILE_INDEX: dict[str, Any] = {"at": 0.0, "base": "", "by_name": {}}


def _refresh_file_index(db: Session, force: bool = False) -> None:
    import time
    if not force and time.time() - _FILE_INDEX["at"] < 30:
        return
    base, _ = S.excel_dir(db)
    vers = S.excel_file_versions(db)
    by_name: dict[str, dict] = {}
    for k, (rel, _desc) in S.EXCEL_FILES.items():
        cands = [(rel, None)] + [(v["relative"], v["effective_from"]) for v in reversed(vers.get(k, []))]
        for r, eff in cands:
            full = S.safe_excel_path(base, r)
            by_name[os.path.basename(r)] = {"key": k, "eff": eff, "relative": r,
                                            "downloadable": bool(full and os.path.isfile(full))}
    _FILE_INDEX.update(at=time.time(), base=base, by_name=by_name)


def _file_index_dep(db: Session = Depends(get_db)) -> None:
    _refresh_file_index(db)


from app.models.utility import UtilityInputItem  # noqa: E402  營業與其他資料項目（名稱、順序、新增項目）
from app.models.utility import UtilityAuditLog, UtilityClose, UtilityTenantName, UtilityTenantPrice, UtilityTenantWaterPrice  # noqa: E402  專櫃單價版本、名稱版本與異動紀錄

router = APIRouter(dependencies=[Depends(_allowlist), Depends(_file_index_dep)])


def _excel_link(src: Optional[str]) -> Optional[dict]:
    """把 source_ref「檔名｜Sheet!儲存格」轉成前端可用的連結資訊（含伺服器上是否找得到、可否下載）。"""
    if not src:
        return None
    fname, _, cell = src.partition("｜")
    hit = _FILE_INDEX["by_name"].get(fname.strip())
    key = hit["key"] if hit else next((k for k, (rel, _) in S.EXCEL_FILES.items() if os.path.basename(rel) == fname.strip()), None)
    return {"text": src, "file_key": key, "file": fname.strip(), "cell": cell.strip() or None,
            "eff": hit["eff"] if hit else None, "relative": hit["relative"] if hit else None,
            "downloadable": bool(hit and hit["downloadable"])}


# ── 存取與期間 ────────────────────────────────────────────────────────────────
@router.get("/access")
def access(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    perms = get_user_permissions(current_user.id, db)
    star = "*" in perms
    return {"allowed": True, "permissions": {k: star or k in perms for k in VIEW},
            "allowlist_active": bool(_allowed_emails())}


@router.get("/periods", dependencies=[Depends(_need(*VIEW))])
def periods(db: Session = Depends(get_db)):
    ps = sorted({p for (p,) in db.query(UtilitySession.period).distinct()} |
                {p for (p,) in db.query(UtilityBill.period).distinct()}, reverse=True)
    closes = {c.period: c for c in db.query(UtilityClose).all()}
    return [{"period": p, "status": closes[p].status if p in closes else "open",
             "closed_at": closes[p].closed_at if p in closes else None} for p in ps]


# ── Dashboard（大西瓜） ───────────────────────────────────────────────────────
@router.get("/dashboard", dependencies=[Depends(_need(*VIEW))])
def dashboard(period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    nodes = S.run_calc(db, period)
    params = S.get_params(db, period)
    wt = nodes.get("usage.W-TOTAL")
    checks = S.sum_checks(nodes, params, None if wt is None else wt.value)
    meters = db.query(UtilityMeter).filter(UtilityMeter.is_active.is_(True)).order_by(UtilityMeter.route_seq).all()
    # 每支錶最新一筆讀數的狀態
    status: dict[int, dict] = {}
    rows = (db.query(UtilityReading, UtilitySession).join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
            .filter(UtilitySession.period == period).order_by(UtilitySession.read_date).all())
    for rd, ss in rows:
        status[rd.meter_id] = {"status": rd.status, "codes": (rd.warn_codes or "").split(",") if rd.warn_codes else [],
                               "read_date": ss.read_date.isoformat(), "session_id": ss.id}
    v = lambda k: None if nodes.get(k) is None else nodes[k].value  # noqa: E731
    meter_out = []
    for mt in meters:
        if mt.kind in ("tenant_power", "tenant_water"):
            continue
        meter_out.append({
            "id": mt.id, "code": mt.code, "name": mt.name, "kind": mt.kind, "side": mt.side, "parent_code": mt.parent_code,
            "group_key": mt.group_key, "floor": mt.floor, "usage": v(f"usage.{mt.code}"),
            # 2026-12-30：ACB2 與 CAM 同為總空調，調整後度數取 CAM 校正後（＝四支空調分錶校正後合計）；只影響顯示
            "calibrated": v("cal1.CAM") if mt.code == "ACB2" else v(f"cal1.{mt.code}") or v(f"cal3.{mt.code}"), "excel_ref": _excel_link(mt.excel_ref),
            **status.get(mt.id, {"status": "empty", "codes": []}),
        })
    tenant = {"power_kwh": (v("tenant.mgl") or 0) + (v("tenant.mel") or 0) + (v("tenant.thai_kwh") or 0), "power_fee": v("tenant.fee_total"),
              "water_kwh": (v("tw.kwh") or 0) + (v("tw.thai_kwh") or 0), "water_fee": v("tw.total_fee"),
              "meters": sum(1 for m in meters if m.kind == "tenant_power")}
    kpi = {k: v(k) for k in ("bill.kwh", "bill.total_amount", "bill.avg_price", "b.mall_kwh", "b.hotel_kwh", "fee.mall", "fee.hotel",
                             "w.bill_total", "claim.water_total", "ext.base_kwh", "ev.kwh", "esg.carbon", "tenant.fee_total")}
    # 2026-12-08 依「電錶架構圖」補齊：ACMP2 拆泰市場／飯店、飯店大錶殘值、商場／飯店總度數（抄表檔公式）
    thai_raw = sum((v(f"usage.{c}") or 0) for c in S.calc.THAI6)
    kpi.update({k: v(k) for k in ("cal3.ACMP2_THAI", "cal3.ACMP2_HOTEL", "f3.mall", "f3.hotel", "f3.total", "cal1.ACB3", "cal1.ACB1", "pub.total",
                             "cal2.thai", "cal3.ACMP1", "cal3.01L01", "cal3.03L01", "cal3.ACMP2", "cal1.CAM")})
    # 飯店大錶度數＝ACB3－泰市場6錶（校正後；2026-12-11 改為校正後數字，與 f3.hotel 一致）
    kpi["hotel.residual"] = (None if v("cal1.ACB3") is None or v("cal2.thai") is None
                             else v("cal1.ACB3") - v("cal2.thai"))
    kpi["thai6.raw"] = thai_raw
    return {"period": period, "closed": _closed(db, period), "kpi": kpi, "meters": meter_out, "tenant": tenant,
            "sum_checks": checks, "tasks": _task_summary(db, period)}


def _task_summary(db: Session, period: str) -> list[dict]:
    sess = S.ensure_sessions(db, period)
    db.commit()
    out = []
    for s in sess:
        meters = _route_meters(db, s.task_type, s.period)
        rds = {r.meter_id: r for r in db.query(UtilityReading).filter(UtilityReading.session_id == s.id)}
        filled = sum(1 for m in meters if m.id in rds and (rds[m.id].face_value is not None or rds[m.id].unreadable_reason))
        warn = sum(1 for r in rds.values() if r.status in ("warn", "error"))
        out.append({"id": s.id, "task_type": s.task_type, "task_label": S.TASK_LABELS.get(s.task_type, s.task_type),
                    "read_date": s.read_date.isoformat(), "is_month_end": s.is_month_end, "status": s.status,
                    "total": len(meters), "filled": filled, "warn": warn, "submitted_by": s.submitted_by})
    return out


# ── 抄表工作台 ────────────────────────────────────────────────────────────────
ROUTE_KINDS = {
    "building": ("building", ("power", "water", "ac_box")),
    "water_bill": (None, ("water",)),
    "tenant_power": ("tenant", ("tenant_power",)),   # 2026-12-01 拆分：專櫃電
    "tenant_water": ("tenant", ("tenant_water",)),   # 2026-12-01 拆分：專櫃水
    "tenant_mid": ("tenant", ("tenant_power",)),
    "external": ("external", ("external",)),
}


def _route_meters(db: Session, task_type: str, period: Optional[str] = None) -> list[UtilityMeter]:
    return MX.route_meters(db, task_type, period)


@router.get("/tasks", dependencies=[Depends(_need(*VIEW))])
def tasks(period: str = Query(...), db: Session = Depends(get_db)):
    return _task_summary(db, _period(period))


def _reading_row(db: Session, mt: UtilityMeter, ss: UtilitySession, rd: Optional[UtilityReading]) -> dict:
    prev = S.previous_reading(db, mt.id, ss.read_date, ss.task_type)
    p_rd, p_ss = prev if prev else (None, None)
    use = None
    if rd is not None and rd.cumulative_value is not None and p_rd is not None and p_rd.cumulative_value is not None:
        use = (float(rd.cumulative_value) - float(p_rd.cumulative_value)) * float(mt.multiplier or 1)
    codes = (rd.warn_codes or "").split(",") if rd is not None and rd.warn_codes else []
    return {
        "meter_id": mt.id, "code": mt.code, "name": mt.name, "kind": mt.kind, "side": mt.side, "floor": mt.floor,
        "location": mt.location, "group_key": mt.group_key, "tenant_code": mt.tenant_code, "brand_name": mt.brand_name,
        "multiplier": S.f(mt.multiplier), "decimals": mt.decimals, "max_reading": S.f(mt.max_reading),
        "prev_value": None if p_rd is None else S.f(p_rd.face_value), "prev_date": None if p_ss is None else p_ss.read_date.isoformat(),
        "face_value": None if rd is None else S.f(rd.face_value), "rollover": bool(rd and rd.rollover),
        "unreadable_reason": None if rd is None else rd.unreadable_reason, "note": None if rd is None else rd.note,
        "usage": use, "status": "empty" if rd is None else rd.status, "codes": codes,
        "warn_text": "；".join(S.WARN_TEXT.get(c, c) for c in codes),
        "entered_by": None if rd is None else rd.entered_by, "entered_at": None if rd is None else rd.entered_at,
        "source": _excel_link(rd.source_ref if rd is not None else None), "excel_ref": _excel_link(mt.excel_ref),
    }


# ── 月表輸入（依日期登打，2026-11-30） ─────────────────────────────────────────
def _matrix_out(db: Session, period: str, task: str) -> dict:
    m = MX.get_matrix(db, period, task)
    for row in m["rows"] + ([m["start"]] if m["start"] else []):
        for c in row["cells"].values():
            c["source"] = _excel_link(c.pop("source_ref"))
    for mt in m["meters"]:
        mt["excel_ref"] = _excel_link(mt["excel_ref"])
    return m


@router.get("/matrix", dependencies=[Depends(_need(*VIEW))])
def get_matrix(period: str = Query(...), task_type: str = Query("building"), db: Session = Depends(get_db)):
    try:
        out = _matrix_out(db, _period(period), task_type)
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.commit()
    return out


class MatrixCellIn(BaseModel):
    face: Optional[float] = None
    rollover: bool = False
    unreadable_reason: Optional[str] = Field(None, max_length=100)
    note: Optional[str] = Field(None, max_length=500)


class MatrixRowIn(BaseModel):
    date: str
    keep: bool = False   # 新增的抄表日：沒有讀數也保留
    cells: dict[str, Optional[MatrixCellIn]] = {}


class MatrixMoveIn(BaseModel):
    from_: str = Field(..., alias="from")
    to: str

    model_config = {"populate_by_name": True}


class MatrixIn(BaseModel):
    rows: list[MatrixRowIn] = []
    moves: list[MatrixMoveIn] = []
    deletes: list[str] = []


class TenantNameIn(BaseModel):
    brand_name: Optional[str] = Field(None, max_length=120)
    effective_from: Optional[str] = None         # 名稱生效月份 YYYY-MM；未填＝改最新一筆名稱版本（無版本則用最早生效月）


def _set_tenant_name(db: Session, tenant_code: str, ms: list[UtilityMeter], brand_name: Optional[str],
                     effective_from: Optional[str], uname: str) -> None:
    """專櫃名稱依生效月份（2026-12-08）：寫入／覆寫該生效月份的版本；已月結月份不可變更。
    電錶上的 brand_name 同步為最新版本（列表與舊畫面用）；月表依各月份的名稱版本顯示。"""
    name = (brand_name or "").strip() or None
    versions = S.tenant_name_versions(db, tenant_code)
    if effective_from:
        eff = _period(effective_from)
    elif versions:
        eff = versions[-1].effective_from
    else:
        eff = min((m.active_from or "2000-01") for m in ms)
    closed = _last_closed_period(db)
    if closed and eff <= closed:
        raise HTTPException(422, f"{closed} 已月結，名稱生效月須晚於 {closed}")
    old = S.name_at(versions, eff, fallback=ms[0].brand_name) if versions else ms[0].brand_name
    ver = next((v for v in versions if v.effective_from == eff), None)
    if ver is None:
        ver = UtilityTenantName(tenant_code=tenant_code, effective_from=eff)
        db.add(ver)
    ver.brand_name, ver.updated_by = name, uname
    db.flush()
    latest = S.tenant_name_versions(db, tenant_code)[-1]
    for m in ms:
        m.brand_name = latest.brand_name
    if old != name:
        S.audit(db, "tenant_name", tenant_code, f"名稱生效 {eff}", old, name, "專櫃名稱（依生效月份）", uname)


@router.put("/tenants/{tenant_code}/name")
def put_tenant_name(tenant_code: str, body: TenantNameIn, db: Session = Depends(get_db),
                    user: User = Depends(_need("utility_read_entry", "utility_admin"))):
    """專櫃名稱（依生效月份）；與月表存檔一起送出（2026-11-30 17:50）。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    _set_tenant_name(db, tenant_code, ms, body.brand_name, body.effective_from, _uname(user))
    db.commit()
    return {"ok": True, "updated": len(ms)}


class TenantCreateIn(BaseModel):
    tenant_code: str = Field(..., min_length=1, max_length=40)
    brand_name: Optional[str] = Field(None, max_length=120)
    period: str                                  # 生效月份 YYYY-MM
    has_mgl: bool = True
    has_mel: bool = True
    has_water: bool = False
    price_summer: Optional[float] = Field(None, ge=0)     # 夏季電費單價（手動輸入）
    price_nonsummer: Optional[float] = Field(None, ge=0)  # 非夏季電費單價（手動輸入）
    water_price: Optional[float] = Field(None, ge=0)      # 水費單價
    water_effective_date: Optional[str] = None           # 水費生效日 YYYY-MM-DD；未填＝生效月份 1 日


class TenantStatusIn(BaseModel):
    active_to: Optional[str] = None              # 最後有效月份；None＝啟用（取消停用）


def _tenant_suffix(m: UtilityMeter) -> str:
    return "水" if m.kind == "tenant_water" else m.code.split(":")[-1]


@router.get("/tenants", dependencies=[Depends(_need(*VIEW))])
def list_tenants(db: Session = Depends(get_db)):
    """專櫃主檔：依專櫃代碼彙整電錶（含生效／停用月份）。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code.isnot(None)).order_by(UtilityMeter.route_seq, UtilityMeter.code).all()
    out: dict[str, dict] = {}
    for m in ms:
        t = out.setdefault(m.tenant_code, {"tenant_code": m.tenant_code, "brand_name": m.brand_name,
                                           "active_from": m.active_from, "active_to": m.active_to, "meters": []})
        t["meters"].append({"id": m.id, "code": m.code, "suffix": _tenant_suffix(m), "kind": m.kind,
                            "price_summer": S.f(m.price_summer), "price_nonsummer": S.f(m.price_nonsummer),
                            "is_active": m.is_active, "active_from": m.active_from, "active_to": m.active_to})
    return list(out.values())


@router.post("/tenants")
def create_tenant(body: TenantCreateIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    """新增專櫃：建立 MGL／MEL（電錶）與水錶，自生效月份起有效；既有讀數不動。"""
    code = body.tenant_code.strip()
    period = _period(body.period)
    if not code:
        raise HTTPException(422, "請輸入專櫃代碼")
    if not (body.has_mgl or body.has_mel or body.has_water):
        raise HTTPException(422, "至少要選一支電錶")
    if (body.has_mgl or body.has_mel) and (body.price_summer is None or body.price_nonsummer is None):
        raise HTTPException(422, "請輸入夏季與非夏季電費單價")
    if body.has_water and body.water_price is None:
        raise HTTPException(422, "請輸入水費單價")
    specs: list[tuple[str, str, str]] = []   # (錶號, kind, 尾碼)
    if body.has_mgl:
        specs.append((f"T-E:{code}:MGL", "tenant_power", "MGL"))
    if body.has_mel:
        specs.append((f"T-E:{code}:MEL", "tenant_power", "MEL"))
    if body.has_water:
        specs.append((f"TW:{code}", "tenant_water", "水"))
    if db.query(UtilityMeter).filter(UtilityMeter.tenant_code == code).first():
        # 專櫃已存在（可能只有另一種電錶，例如僅有水錶的 1-03，電錶頁不會顯示）→ 改走「為既有專櫃新增電錶」，
        # 由該端點檢查重複的電錶種類並沿用既有專櫃，不再以「已存在」直接擋下
        kinds = [k for k, on in (("MGL", body.has_mgl), ("MEL", body.has_mel), ("水", body.has_water)) if on]
        return add_tenant_meters(code, TenantMeterAddIn(
            kinds=kinds, period=body.period, price_summer=body.price_summer,
            price_nonsummer=body.price_nonsummer, water_price=body.water_price,
            water_effective_date=body.water_effective_date), db, user)
    if db.query(UtilityMeter).filter(UtilityMeter.code.in_([c for c, _, _ in specs])).first():
        raise HTTPException(409, f"專櫃 {code} 已存在")
    seq = max((m.route_seq or 0 for m in db.query(UtilityMeter).filter(UtilityMeter.route == "tenant").all()), default=0)
    created = []
    for mcode, kind, suffix in specs:
        seq += 1
        is_water = kind == "tenant_water"
        price_s = body.water_price if is_water else body.price_summer
        price_n = body.water_price if is_water else body.price_nonsummer
        m = UtilityMeter(
            code=mcode, name=f"{code} {body.brand_name or ''} {suffix}".replace("  ", " ").strip(), kind=kind,
            route="tenant", side="mall", parent_code=None if is_water else "ACB1",
            group_key="tenant_water" if is_water else "tenant", tenant_code=code, brand_name=(body.brand_name or None),
            billing_group=code, price_summer=price_s, price_nonsummer=price_n, fee_round=True,
            route_seq=seq, multiplier=1, decimals=0, is_active=True, active_from=period, active_to=None,
        )
        db.add(m)
        S.audit(db, "meter", mcode, "create", None, period, f"新增專櫃 {code}", _uname(user))
        created.append(mcode)
    db.add(UtilityTenantPrice(tenant_code=code, effective_from=period,
                              price_summer=body.price_summer if (body.has_mgl or body.has_mel) else None,
                              price_nonsummer=body.price_nonsummer if (body.has_mgl or body.has_mel) else None,
                              water_price=None, updated_by=_uname(user)))
    if body.has_water:
        _upsert_water_price(db, code, _water_eff(body.water_effective_date, period), body.water_price, _uname(user))
    db.add(UtilityTenantName(tenant_code=code, effective_from=period, brand_name=(body.brand_name or None), updated_by=_uname(user)))
    db.commit()
    return {"ok": True, "created": created}


class TenantOrderIn(BaseModel):
    codes: list[str] = Field(..., description="全部專櫃代碼，依新順序排列")


@router.put("/tenants-order")
def reorder_tenants(body: TenantOrderIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    """調整專櫃順序：依 route_seq 重排，主檔與月表（專櫃）同步。不影響讀數與歷史。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code.isnot(None)).all()
    by_code: dict[str, list[UtilityMeter]] = {}
    for m in ms:
        by_code.setdefault(m.tenant_code, []).append(m)
    current = [c for c, _ in sorted(by_code.items(), key=lambda kv: (min((m.route_seq or 0) for m in kv[1]), kv[0]))]
    if len(body.codes) != len(set(body.codes)) or set(body.codes) != set(by_code):
        raise HTTPException(422, "專櫃順序需包含全部專櫃且不可重複，請重新整理後再試")
    old_order = ",".join(current)
    seq = 0
    for code in body.codes:
        for m in sorted(by_code[code], key=lambda x: x.code):
            seq += 1
            m.route_seq = seq
    new_order = ",".join(body.codes)
    if old_order != new_order:
        S.audit(db, "tenant_order", "*", "order", old_order, new_order, "專櫃順序調整", _uname(user))
    db.commit()
    return {"ok": True}


@router.put("/tenants/{tenant_code}/status")
def set_tenant_status(tenant_code: str, body: TenantStatusIn, db: Session = Depends(get_db),
                      user: User = Depends(_need("utility_admin"))):
    """停用（設定最後有效月份）或啟用（None）；不刪除任何讀數。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    to = _period(body.active_to) if body.active_to else None
    for m in ms:
        if to and m.active_from and to < m.active_from:
            raise HTTPException(422, f"停用月份不可早於生效月份 {m.active_from}")
    for m in ms:
        if m.active_to != to:
            S.audit(db, "meter", m.code, "active_to", m.active_to, to, "專櫃停用／啟用", _uname(user))
            m.active_to = to
    db.commit()
    return {"ok": True}


class PriceVersionIn(BaseModel):
    effective_from: str                          # 生效月份 YYYY-MM（僅電費；水費見 WaterPriceIn）
    price_summer: Optional[float] = Field(None, ge=0)
    price_nonsummer: Optional[float] = Field(None, ge=0)


class WaterPriceIn(BaseModel):
    effective_date: str                          # 生效日 YYYY-MM-DD（2026-12-01：水費可到年月日）
    water_price: float = Field(..., ge=0)


def _water_eff(s: Optional[str], period: str) -> date:
    """水費生效日：未填＝生效月份 1 日；格式須為 YYYY-MM-DD。"""
    if not s:
        return date(int(period[:4]), int(period[5:7]), 1)
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(422, "水費生效日格式須為 YYYY-MM-DD")


def _upsert_water_price(db: Session, tenant_code: str, eff: date, price: Optional[float], uname: str) -> None:
    """專櫃水單價版本：同一生效日覆寫，否則新增；寫異動紀錄。"""
    ver = (db.query(UtilityTenantWaterPrice).filter(UtilityTenantWaterPrice.tenant_code == tenant_code,
                                                    UtilityTenantWaterPrice.effective_date == eff).first())
    old = None if ver is None else S.f(ver.water_price)
    if ver is None:
        ver = UtilityTenantWaterPrice(tenant_code=tenant_code, effective_date=eff)
        db.add(ver)
    ver.water_price, ver.updated_by = price, uname
    S.audit(db, "tenant_price", tenant_code, f"水費生效 {eff.isoformat()}", old, price, "專櫃水費單價版本", uname)
    db.flush()


class TenantUpdateIn(BaseModel):
    brand_name: Optional[str] = Field(None, max_length=120)
    effective_from: Optional[str] = None         # 名稱生效月份 YYYY-MM（同 TenantNameIn）
    price: Optional[PriceVersionIn] = None


def _last_closed_period(db: Session) -> Optional[str]:
    c = db.query(UtilityClose.period).filter(UtilityClose.status == "closed").order_by(UtilityClose.period.desc()).first()
    return c[0] if c else None


def _mirror_latest_prices(db: Session, tenant_code: str, ms: list[UtilityMeter], uname: str) -> None:
    """電錶欄位＝最新單價版本（畫面用）；計費：電依生效月份版本，水依期末抄表日（tenant_water_price_map）。"""
    last = (db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code)
            .order_by(UtilityTenantPrice.effective_from.desc(), UtilityTenantPrice.id.desc()).first())
    last_w = (db.query(UtilityTenantWaterPrice).filter(UtilityTenantWaterPrice.tenant_code == tenant_code)
              .order_by(UtilityTenantWaterPrice.effective_date.desc(), UtilityTenantWaterPrice.id.desc()).first())
    for m in ms:
        if m.kind == "tenant_water":
            if last_w is None:
                continue
            want_s = want_n = last_w.water_price
        else:
            if last is None:
                continue
            want_s, want_n = last.price_summer, last.price_nonsummer
        for field, val in (("price_summer", want_s), ("price_nonsummer", want_n)):
            if S.f(getattr(m, field)) != S.f(val):
                S.audit(db, "meter", m.code, field, S.f(getattr(m, field)), S.f(val), "專櫃單價版本（最新）", uname)
                setattr(m, field, val)


@router.put("/tenants/{tenant_code}")
def update_tenant(tenant_code: str, body: TenantUpdateIn, db: Session = Depends(get_db),
                  user: User = Depends(_need("utility_admin"))):
    """專櫃名稱與單價版本。改價＝新增／覆寫一個生效月份的版本；已月結月份與舊版本不動。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    uname = _uname(user)
    if "brand_name" in body.model_fields_set:
        _set_tenant_name(db, tenant_code, ms, body.brand_name, body.effective_from, uname)
    if body.price is not None:
        p = body.price
        eff = _period(p.effective_from)
        closed = _last_closed_period(db)
        if closed and eff <= closed:
            raise HTTPException(422, f"{closed} 已月結，單價生效月須晚於 {closed}")
        if any(m.kind == "tenant_power" for m in ms) and (p.price_summer is None or p.price_nonsummer is None):
            raise HTTPException(422, "請輸入夏季與非夏季電費單價")
        ver = (db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code,
                                                   UtilityTenantPrice.effective_from == eff).first())
        old = None if ver is None else f"夏 {S.f(ver.price_summer)}／非夏 {S.f(ver.price_nonsummer)}"
        if ver is None:
            ver = UtilityTenantPrice(tenant_code=tenant_code, effective_from=eff)
            db.add(ver)
        ver.price_summer, ver.price_nonsummer, ver.water_price = p.price_summer, p.price_nonsummer, None
        ver.updated_by = uname
        S.audit(db, "tenant_price", tenant_code, f"生效 {eff}", old,
                f"夏 {p.price_summer}／非夏 {p.price_nonsummer}", "專櫃電費單價版本", uname)
        db.flush()
        _mirror_latest_prices(db, tenant_code, ms, uname)
    db.commit()
    return {"ok": True}


class TenantCodeIn(BaseModel):
    new_code: str = Field(..., min_length=1, max_length=40)


@router.put("/tenants/{tenant_code}/code")
def rename_tenant_code(tenant_code: str, body: TenantCodeIn, db: Session = Depends(get_db),
                       user: User = Depends(_need("utility_admin"))):
    """變更專櫃代碼（2026-12-10）：同步更新電錶（含電錶代碼中的專櫃段與收費群組）、名稱版本、電費／水費單價版本。
    讀數以電錶 ID 連結，不受影響；已月結快照與舊稽核紀錄保留舊代碼（歷史不改寫）。新代碼已存在則拒絕。"""
    new = body.new_code.strip()
    if not new or new == tenant_code:
        raise HTTPException(422, "新專櫃代碼不可空白，且必須與原代碼不同")
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    if db.query(UtilityMeter.id).filter(UtilityMeter.tenant_code == new).first() is not None:
        raise HTTPException(422, f"專櫃代碼 {new} 已存在")
    new_codes = {m.id: ":".join(new if p == tenant_code else p for p in m.code.split(":")) for m in ms}
    clash = [c for c in new_codes.values() if db.query(UtilityMeter.id).filter(UtilityMeter.code == c).first() is not None]
    if clash:
        raise HTTPException(422, f"電錶代碼 {clash[0]} 已存在")
    uname = _uname(user)
    for m in ms:
        old_code = m.code
        S.audit(db, "meter", new_codes[m.id], "code", old_code, new_codes[m.id], f"專櫃代碼 {tenant_code} → {new}", uname)
        m.code = new_codes[m.id]
        m.tenant_code = new
        if m.billing_group == tenant_code:
            m.billing_group = new
    for model in (UtilityTenantName, UtilityTenantPrice, UtilityTenantWaterPrice):
        db.query(model).filter(model.tenant_code == tenant_code).update({model.tenant_code: new}, synchronize_session=False)
    S.audit(db, "tenant_code", new, "tenant_code", tenant_code, new, "變更專櫃代碼（電錶代碼一併更新）", uname)
    db.commit()
    return {"ok": True, "tenant_code": new, "meters": len(ms)}


@router.put("/tenants/{tenant_code}/water-price")
def put_tenant_water_price(tenant_code: str, body: WaterPriceIn, db: Session = Depends(get_db),
                           user: User = Depends(_need("utility_admin"))):
    """專櫃水單價版本（生效日到年月日，2026-12-01）。改價＝新增／覆寫該生效日的版本；已月結月份不可生效。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    if not any(m.kind == "tenant_water" for m in ms):
        raise HTTPException(422, f"專櫃 {tenant_code} 沒有水錶")
    eff = _water_eff(body.effective_date, "")
    closed = _last_closed_period(db)
    if closed and eff.strftime("%Y-%m") <= closed:
        raise HTTPException(422, f"{closed} 已月結，水費生效日須晚於 {closed} 月")
    uname = _uname(user)
    _upsert_water_price(db, tenant_code, eff, body.water_price, uname)
    _mirror_latest_prices(db, tenant_code, ms, uname)
    db.commit()
    return {"ok": True}


class TenantMeterAddIn(BaseModel):
    kinds: list[str] = Field(..., description="要新增的電錶：MGL／MEL／水")
    period: str                                  # 生效月份 YYYY-MM
    price_summer: Optional[float] = Field(None, ge=0)
    price_nonsummer: Optional[float] = Field(None, ge=0)
    water_price: Optional[float] = Field(None, ge=0)
    water_effective_date: Optional[str] = None   # 水費生效日 YYYY-MM-DD；未填＝生效月份 1 日


@router.put("/tenants/{tenant_code}/meters")
def add_tenant_meters(tenant_code: str, body: TenantMeterAddIn, db: Session = Depends(get_db),
                      user: User = Depends(_need("utility_admin"))):
    """為既有專櫃新增電錶（MGL／MEL／水），自生效月份起有效；既有讀數與歷史不動。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    uname = _uname(user)
    want = list(dict.fromkeys(body.kinds))
    if not want or any(k not in ("MGL", "MEL", "水") for k in want):
        raise HTTPException(422, "請選擇要新增的電錶（MGL／MEL／水）")
    have = {_tenant_suffix(m) for m in ms}
    dup = [k for k in want if k in have]
    if dup:
        raise HTTPException(422, f"專櫃 {tenant_code} 已有 {'、'.join(dup)} 電錶")
    period = _period(body.period)
    closed = _last_closed_period(db)
    if closed and period <= closed:
        raise HTTPException(422, f"{closed} 已月結，新電錶生效月須晚於 {closed}")
    base = ms[0]
    if base.active_to and period > base.active_to:
        raise HTTPException(422, f"專櫃已於 {base.active_to} 停用，請先啟用再新增電錶")
    power = [k for k in want if k in ("MGL", "MEL")]
    water = "水" in want
    if power and (body.price_summer is None or body.price_nonsummer is None):
        raise HTTPException(422, "請輸入夏季與非夏季電費單價")
    if water and body.water_price is None:
        raise HTTPException(422, "請輸入水費單價")
    seq = max((m.route_seq or 0 for m in db.query(UtilityMeter).filter(UtilityMeter.route == "tenant").all()), default=0)
    brand = base.brand_name
    created = []
    for k in want:
        seq += 1
        is_water = k == "水"
        code = f"TW:{tenant_code}" if is_water else f"T-E:{tenant_code}:{k}"
        if db.query(UtilityMeter).filter(UtilityMeter.code == code).first():
            raise HTTPException(409, f"電錶 {code} 已存在")
        m = UtilityMeter(
            code=code, name=f"{tenant_code} {brand or ''} {k}".replace("  ", " ").strip(),
            kind="tenant_water" if is_water else "tenant_power", route="tenant", side="mall",
            parent_code=None if is_water else "ACB1", group_key="tenant_water" if is_water else "tenant",
            tenant_code=tenant_code, brand_name=brand, billing_group=tenant_code,
            price_summer=body.water_price if is_water else body.price_summer,
            price_nonsummer=body.water_price if is_water else body.price_nonsummer,
            fee_round=True, route_seq=seq, multiplier=1, decimals=0, is_active=True,
            active_from=period, active_to=base.active_to,
        )
        db.add(m)
        S.audit(db, "meter", code, "create", None, period, f"為既有專櫃新增電錶 {k}", uname)
        created.append(code)
    # 單價版本：電費依生效月份（同月覆寫，其餘沿用生效月前最近版本）；水費依生效日（獨立表）
    if power:
        ver = db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code,
                                                  UtilityTenantPrice.effective_from == period).first()
        prev = (db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code,
                                                    UtilityTenantPrice.effective_from <= period)
                .order_by(UtilityTenantPrice.effective_from.desc(), UtilityTenantPrice.id.desc()).first())
        if ver is None:
            ver = UtilityTenantPrice(tenant_code=tenant_code, effective_from=period, updated_by=uname,
                                     price_summer=prev.price_summer if prev else None,
                                     price_nonsummer=prev.price_nonsummer if prev else None, water_price=None)
            db.add(ver)
        ver.price_summer, ver.price_nonsummer = body.price_summer, body.price_nonsummer
        ver.updated_by, ver.updated_at = uname, datetime.now()
    if water:
        _upsert_water_price(db, tenant_code, _water_eff(body.water_effective_date, period), body.water_price, uname)
    db.flush()
    _mirror_latest_prices(db, tenant_code, db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all(), uname)
    db.commit()
    return {"ok": True, "created": created}


class MeterEffectiveIn(BaseModel):
    active_from: str                             # 電錶生效月份 YYYY-MM


@router.put("/tenants/{tenant_code}/meters/{mid}/effective")
def set_tenant_meter_effective(tenant_code: str, mid: int, body: MeterEffectiveIn, db: Session = Depends(get_db),
                               user: User = Depends(_need("utility_admin"))):
    """電錶生效月份（2026-12-08）：抄表工作台依此月份顯示該錶（route_meters）。
    規則：受影響的月份（舊與新之間）不可含已月結月份；往後移時，該錶在新生效月前已有讀數者不可隱藏（請先清讀數或停用）。"""
    mt = db.get(UtilityMeter, mid)
    if mt is None or mt.tenant_code != tenant_code:
        raise HTTPException(404, "找不到此專櫃的電錶")
    new = _period(body.active_from)
    old = mt.active_from
    if old == new:
        return {"ok": True, "changed": False}
    closed = _last_closed_period(db)
    if closed and min(old or "0000-00", new) <= closed:
        raise HTTPException(422, f"{closed} 已月結，此變更會影響已月結月份；生效月份請選 {closed} 之後")
    if mt.active_to and new > mt.active_to:
        raise HTTPException(422, f"電錶已於 {mt.active_to} 停用，生效月份不可晚於停用月份")
    if old is None or new > old:
        q = (db.query(UtilityReading).join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
             .filter(UtilityReading.meter_id == mid, UtilitySession.period < new, UtilityReading.status != "empty"))
        if old:
            q = q.filter(UtilitySession.period >= old)
        if q.first() is not None:
            raise HTTPException(422, f"{new} 之前已有此錶讀數，不可把生效月份往後移（會隱藏既有讀數）；請先清除讀數或改用停用")
    S.audit(db, "meter", mt.code, "active_from", old, new, f"電錶生效月份 → {new}", _uname(user))
    mt.active_from = new
    db.commit()
    return {"ok": True, "changed": True}


def _closed_hist_count(db: Session, mid: int) -> tuple[Optional[str], int]:
    """（最後月結月份, 該錶在已月結月份的讀數筆數）；筆數 >0 者不可刪除。"""
    closed = _last_closed_period(db)
    if not closed:
        return None, 0
    n = (db.query(UtilityReading).join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
         .filter(UtilityReading.meter_id == mid, UtilitySession.period <= closed).count())
    return closed, n


def _delete_meter_rows(db: Session, mt: UtilityMeter, uname: str) -> int:
    """刪除電錶與其未結帳讀數（逐筆寫稽核）。呼叫端需先檢查月結規則，並自行 commit。"""
    rds = db.query(UtilityReading).filter(UtilityReading.meter_id == mt.id).all()
    for rd in rds:
        S.audit(db, "reading", rd.id, "face_value", S.f(rd.face_value), None, f"刪除電錶 {mt.code}", uname)
        db.delete(rd)
    # UtilityReading 與 UtilityMeter 沒有 ORM relationship，工作單元不保證先刪讀數；
    # 不先 flush 的話，DELETE utility_meters 會先於讀數刪除而違反 RESTRICT 外鍵 → 500（2026-12-09）
    db.flush()
    S.audit(db, "meter", mt.code, "deleted", mt.code, None, f"刪除電錶（連同未結帳讀數 {len(rds)} 筆）", uname)
    db.delete(mt)
    return len(rds)


@router.delete("/tenants/{tenant_code}/meters/{mid}")
def delete_tenant_meter(tenant_code: str, mid: int, db: Session = Depends(get_db),
                        user: User = Depends(_need("utility_admin"))):
    """刪除電錶（2026-12-08）：已月結月份有此錶讀數者不可刪除（保留結帳後歷史，請改用停用）；
    未結帳月份的讀數一併刪除，逐筆寫入稽核紀錄。"""
    mt = db.get(UtilityMeter, mid)
    if mt is None or mt.tenant_code != tenant_code:
        raise HTTPException(404, "找不到此專櫃的電錶")
    closed, hist = _closed_hist_count(db, mid)
    if hist:
        raise HTTPException(422, f"{closed} 已月結，此電錶在已月結月份有 {hist} 筆讀數，不可刪除；請改用停用")
    n = _delete_meter_rows(db, mt, _uname(user))
    db.commit()
    return {"ok": True, "deleted_readings": n}


@router.delete("/meters/{mid}")
def delete_meter(mid: int, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    """刪除一般電錶（主檔設定「電錶主檔」TAB，2026-12-09）。規則同專櫃電錶：已月結月份有讀數不可刪、
    未結帳讀數隨刪並寫稽核；仍有下層電錶掛在此錶下者不可刪。專櫃電錶請用專櫃主檔的刪除。"""
    mt = db.get(UtilityMeter, mid)
    if mt is None:
        raise HTTPException(404, "找不到此電錶")
    if mt.tenant_code:
        raise HTTPException(422, "專櫃電錶請在專櫃電主檔／專櫃水主檔刪除")
    kids = [k[0] for k in db.query(UtilityMeter.code).filter(UtilityMeter.parent_code == mt.code, UtilityMeter.id != mt.id).all()]
    if kids:
        raise HTTPException(422, f"仍有下層電錶掛在此錶下（{', '.join(kids)}），請先改掉其上層錶或刪除下層電錶")
    closed, hist = _closed_hist_count(db, mid)
    if hist:
        raise HTTPException(422, f"{closed} 已月結，此電錶在已月結月份有 {hist} 筆讀數，不可刪除；請改用停用")
    n = _delete_meter_rows(db, mt, _uname(user))
    db.commit()
    return {"ok": True, "deleted_readings": n}


@router.delete("/tenants/{tenant_code}")
def delete_tenant(tenant_code: str, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    """刪除整個專櫃（2026-12-09 裁示）：刪除該專櫃所有電錶（電與水）、未結帳讀數、電費／水費單價版本與名稱版本。
    任一錶在已月結月份有讀數則整個專櫃不刪（請改用停用）。逐筆寫稽核紀錄。"""
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    price_n = db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code).count()
    water_n = db.query(UtilityTenantWaterPrice).filter(UtilityTenantWaterPrice.tenant_code == tenant_code).count()
    name_n = db.query(UtilityTenantName).filter(UtilityTenantName.tenant_code == tenant_code).count()
    if not ms and not (price_n or water_n or name_n):
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    for m in ms:
        closed, hist = _closed_hist_count(db, m.id)
        if hist:
            raise HTTPException(422, f"{m.code} 在 {closed} 已月結月份有 {hist} 筆讀數，整個專櫃不可刪除；請改用停用")
    uname = _uname(user)
    codes = [m.code for m in ms]
    total = sum(_delete_meter_rows(db, m, uname) for m in ms)
    db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code).delete(synchronize_session=False)
    db.query(UtilityTenantWaterPrice).filter(UtilityTenantWaterPrice.tenant_code == tenant_code).delete(synchronize_session=False)
    db.query(UtilityTenantName).filter(UtilityTenantName.tenant_code == tenant_code).delete(synchronize_session=False)
    S.audit(db, "tenant_price", tenant_code, None, None, None,
            f"刪除整個專櫃（電錶 {'、'.join(codes) or '無'}，未結帳讀數 {total} 筆，電單價版本 {price_n}、水單價版本 {water_n}、名稱版本 {name_n} 筆）", uname)
    db.commit()
    return {"ok": True, "deleted_meters": len(ms), "deleted_readings": total}


@router.get("/tenants/{tenant_code}/history", dependencies=[Depends(_need(*VIEW))])
def tenant_history(tenant_code: str, db: Session = Depends(get_db)):
    """專櫃歷史：單價版本（依生效月份）與異動紀錄（名稱、狀態、單價變更）。"""
    from sqlalchemy import or_
    ms = db.query(UtilityMeter).filter(UtilityMeter.tenant_code == tenant_code).all()
    if not ms:
        raise HTTPException(404, f"找不到專櫃 {tenant_code}")
    versions = (db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == tenant_code)
                .order_by(UtilityTenantPrice.effective_from.desc(), UtilityTenantPrice.id.desc()).all())
    water_versions = (db.query(UtilityTenantWaterPrice).filter(UtilityTenantWaterPrice.tenant_code == tenant_code)
                      .order_by(UtilityTenantWaterPrice.effective_date.desc(), UtilityTenantWaterPrice.id.desc()).all())
    codes = [m.code for m in ms]
    logs = (db.query(UtilityAuditLog)
            .filter(UtilityAuditLog.entity.in_(["meter", "tenant_price", "tenant_name", "tenant_code"]),
                    or_(UtilityAuditLog.entity_id.in_(codes), UtilityAuditLog.entity_id == tenant_code))
            .order_by(UtilityAuditLog.at.desc(), UtilityAuditLog.id.desc()).limit(300).all())
    return {
        "last_closed": _last_closed_period(db),
        "name_versions": [{"effective_from": v.effective_from, "brand_name": v.brand_name, "updated_by": v.updated_by,
                           "updated_at": v.updated_at.isoformat() if v.updated_at else None}
                          for v in reversed(S.tenant_name_versions(db, tenant_code))],
        "meters": [{"id": m.id, "code": m.code, "suffix": _tenant_suffix(m), "kind": m.kind,
                    "active_from": m.active_from, "active_to": m.active_to} for m in ms],
        "versions": [{"id": v.id, "effective_from": v.effective_from, "price_summer": S.f(v.price_summer),
                      "price_nonsummer": S.f(v.price_nonsummer),
                      "updated_by": v.updated_by, "updated_at": v.updated_at.isoformat() if v.updated_at else None}
                     for v in versions],
        "water_versions": [{"id": w.id, "effective_date": w.effective_date.isoformat(), "water_price": S.f(w.water_price),
                            "updated_by": w.updated_by, "updated_at": w.updated_at.isoformat() if w.updated_at else None}
                           for w in water_versions],
        "changes": [{"at": l.at.isoformat() if l.at else None, "entity": l.entity, "entity_id": l.entity_id,
                     "field": l.field, "old_value": l.old_value, "new_value": l.new_value, "reason": l.reason,
                     "user_name": l.user_name} for l in logs],
    }


def _start_dates(db: Session, period: str, task: str) -> set[date]:
    """月表「上月最後」起算列可寫入的日期：上月最後一筆（同類別，與 get_matrix 的 start 一致）；上月沒資料時為上月月底。"""
    prev = S.prev_period(period)
    out = {S.last_day(prev)}
    ps = S.month_end_session(db, prev, task)
    if ps is not None:
        out.add(ps.read_date)
    return out


@router.put("/matrix")
def put_matrix(body: MatrixIn, period: str = Query(...), task_type: str = Query("building"), db: Session = Depends(get_db),
               user: User = Depends(_need("utility_read_entry", "utility_admin"))):
    period = _period(period)
    rows = [{"date": r.date, "keep": r.keep, "cells": {k: (None if v is None else v.model_dump()) for k, v in r.cells.items()}} for r in body.rows]
    try:
        # 起算列（上月最後一天）可在本月月表直接輸入（2026-11-30 15:57）
        stat = MX.save_matrix(db, period, task_type, rows, [{"from": m.from_, "to": m.to} for m in body.moves], body.deletes,
                              _uname(user), allow_dates_outside=_start_dates(db, period, task_type))
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    db.commit()
    return {"stat": stat, "matrix": _matrix_out(db, period, task_type)}


MAX_UPLOAD = 20 * 1024 * 1024
XLSX_MIMES = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/octet-stream",
              "application/vnd.ms-excel.sheet.macroEnabled.12", ""}


async def _read_xlsx(file: UploadFile) -> tuple[bytes, str]:
    name = os.path.basename(file.filename or "upload.xlsx")
    if os.path.splitext(name)[1].lower() not in (".xlsx", ".xlsm"):
        raise HTTPException(422, "只接受 .xlsx／.xlsm")
    if (file.content_type or "") not in XLSX_MIMES:
        raise HTTPException(422, f"檔案類型不符：{file.content_type}")
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(422, "檔案超過 20 MB")
    if not data.startswith(b"PK"):
        raise HTTPException(422, "不是有效的 Excel 檔")
    return data, name


@router.post("/matrix/import/preview", dependencies=[Depends(_need("utility_read_entry", "utility_admin"))])
async def matrix_import_preview(period: str = Form(...), sheet: Optional[str] = Form(None), file: UploadFile = File(...),
                                db: Session = Depends(get_db)):
    data, name = await _read_xlsx(file)
    from starlette.concurrency import run_in_threadpool
    try:
        return await run_in_threadpool(MX.import_preview, db, data, name, _period(period), sheet or None)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/matrix/import/commit")
async def matrix_import_commit(period: str = Form(...), sheet: Optional[str] = Form(None), include_start: bool = Form(False),
                               file: UploadFile = File(...), db: Session = Depends(get_db),
                               user: User = Depends(_need("utility_read_entry", "utility_admin"))):
    data, name = await _read_xlsx(file)
    from starlette.concurrency import run_in_threadpool

    def work():
        try:
            r = MX.import_commit(db, data, name, _period(period), sheet or None, include_start, _uname(user))
        except ValueError as e:
            db.rollback()
            raise HTTPException(422, str(e))
        db.commit()
        return r
    return await run_in_threadpool(work)


# ── 單支錶的歷史度數（抄表工作台點錶號，2026-11-30 09:16） ──────────────────────
HISTORY_TASKS = {"building": ("building",), "tenant_power": ("tenant_power", "tenant_mid"), "tenant_water": ("tenant_water",),
                 "tenant_mid": ("tenant_power", "tenant_mid"),
                 "external": ("external",), "water_bill": ("water_bill",)}


@router.get("/meters/{mid}/history", dependencies=[Depends(_need(*VIEW))])
def meter_history(mid: int, task_type: Optional[str] = None, months: int = Query(24, ge=1, le=120),
                  db: Session = Depends(get_db)):
    """回傳這支錶歷次讀數與兩次之間的用量（×倍率）、天數、日均；並彙總每月（月底場次）用量。
    task_type：只取同一種抄表任務的場次（例：水錶同時有全棟 10/31 與台水計費 10/30，混在一起用量會失真）。"""
    mt = db.get(UtilityMeter, mid)
    if mt is None:
        raise HTTPException(404, "找不到電錶")
    tasks = HISTORY_TASKS.get(task_type or "", None)
    q = (db.query(UtilityReading, UtilitySession).join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
         .filter(UtilityReading.meter_id == mid))
    if tasks:
        q = q.filter(UtilitySession.task_type.in_(tasks))
    rows = q.order_by(UtilitySession.read_date, UtilitySession.id).all()
    if rows:
        last = rows[-1][1].read_date
        y, m = last.year, last.month - months
        while m <= 0:
            y, m = y - 1, m + 12
        start = date(y, m, 1)
        rows = [r for r in rows if r[1].read_date >= start]
    mult = S.f(mt.multiplier) or 1.0
    points: list[dict] = []
    prev = None
    for rd, ss in rows:
        cum = S.f(rd.cumulative_value)
        use = days = daily = None
        if prev is not None and cum is not None and prev[0] is not None:
            use = round((cum - prev[0]) * mult, 4)   # 只供圖表顯示，去掉浮點誤差
            days = (ss.read_date - prev[1]).days or None
            daily = round(use / days, 4) if days else None
        points.append({"read_date": ss.read_date.isoformat(), "period": ss.period, "task_type": ss.task_type,
                       "task_label": S.TASK_LABELS.get(ss.task_type, ss.task_type), "is_month_end": ss.is_month_end,
                       "face_value": S.f(rd.face_value), "cumulative": cum, "usage": use, "days": days, "daily": daily,
                       "status": rd.status, "codes": (rd.warn_codes or "").split(",") if rd.warn_codes else [],
                       "unreadable_reason": rd.unreadable_reason, "note": rd.note, "source": _excel_link(rd.source_ref)})
        if cum is not None:
            prev = (cum, ss.read_date)
    # 每月：月底場次之間的用量（＝計費用量）
    monthly: list[dict] = []
    me = [p for p in points if p["is_month_end"] and p["cumulative"] is not None]
    for a, b in zip(me, me[1:]):
        monthly.append({"period": b["period"], "read_date": b["read_date"], "usage": round((b["cumulative"] - a["cumulative"]) * mult, 4),
                        "days": (date.fromisoformat(b["read_date"]) - date.fromisoformat(a["read_date"])).days})
    return {"meter": {"id": mt.id, "code": mt.code, "name": mt.name, "kind": mt.kind, "multiplier": mult, "floor": mt.floor,
                      "brand_name": mt.brand_name}, "task_type": task_type, "points": points, "monthly": monthly}


@router.get("/sessions/{sid}/readings", dependencies=[Depends(_need(*VIEW))])
def session_readings(sid: int, db: Session = Depends(get_db)):
    ss = db.get(UtilitySession, sid)
    if ss is None:
        raise HTTPException(404, "找不到抄表場次")
    rds = {r.meter_id: r for r in db.query(UtilityReading).filter(UtilityReading.session_id == sid)}
    return {"session": {"id": ss.id, "period": ss.period, "task_type": ss.task_type, "task_label": S.TASK_LABELS.get(ss.task_type),
                        "read_date": ss.read_date.isoformat(), "status": ss.status, "is_month_end": ss.is_month_end,
                        "closed": _closed(db, ss.period)},
            "rows": [_reading_row(db, m, ss, rds.get(m.id)) for m in _route_meters(db, ss.task_type, ss.period)]}


class ReadingIn(BaseModel):
    meter_id: int
    face_value: Optional[float] = None
    rollover: bool = False
    unreadable_reason: Optional[str] = None
    note: Optional[str] = Field(None, max_length=500)


@router.put("/sessions/{sid}/readings")
def save_readings(sid: int, items: list[ReadingIn], db: Session = Depends(get_db),
                  user: User = Depends(_need("utility_read_entry", "utility_admin"))):
    ss = db.get(UtilitySession, sid)
    if ss is None:
        raise HTTPException(404, "找不到抄表場次")
    _guard_open(db, ss.period)
    params = S.get_params(db, ss.period)
    allowed = {m.id: m for m in _route_meters(db, ss.task_type, ss.period)}
    out = []
    for it in items:
        mt = allowed.get(it.meter_id)
        if mt is None:
            raise HTTPException(422, f"電錶 {it.meter_id} 不屬於此抄表路線")
        if it.face_value is not None and it.face_value < 0:
            raise HTTPException(422, f"{mt.code}：讀數不可為負數")
        rd = S.apply_reading(db, mt, ss, it.face_value, rollover=it.rollover, unreadable_reason=it.unreadable_reason,
                             note=it.note, user=_uname(user), source_ref="Portal 輸入", params=params)
        out.append(_reading_row(db, mt, ss, rd))
    if ss.status == "draft" and out:
        ss.status = "draft"
    db.commit()
    return {"rows": out}


@router.post("/sessions/{sid}/submit")
def submit_session(sid: int, db: Session = Depends(get_db), user: User = Depends(_need("utility_read_entry", "utility_admin"))):
    ss = db.get(UtilitySession, sid)
    if ss is None:
        raise HTTPException(404, "找不到抄表場次")
    _guard_open(db, ss.period)
    rds = {r.meter_id: r for r in db.query(UtilityReading).filter(UtilityReading.session_id == sid)}
    missing = [m.code for m in _route_meters(db, ss.task_type, ss.period)
               if m.id not in rds or (rds[m.id].face_value is None and not rds[m.id].unreadable_reason)]
    errors = [r for r in rds.values() if r.status == "error"]
    if missing:
        raise HTTPException(422, f"尚有 {len(missing)} 支錶未填：{'、'.join(missing[:10])}{'…' if len(missing) > 10 else ''}（無法抄讀請標註原因）")
    if errors:
        raise HTTPException(422, f"有 {len(errors)} 筆讀數錯誤（讀數倒退），請修正或勾選「已歸零」")
    ss.status, ss.submitted_by, ss.submitted_at = "submitted", _uname(user), datetime.now()
    db.commit()
    return {"ok": True}


# ── 帳單、每月輸入、充電樁 ─────────────────────────────────────────────────────
@router.get("/bills/{bill_type}", dependencies=[Depends(_need(*VIEW))])
def get_bill(bill_type: str, period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    if bill_type not in ("power", "water"):
        raise HTTPException(404)
    b = db.query(UtilityBill).filter(UtilityBill.period == period, UtilityBill.bill_type == bill_type).first()
    fields = S.POWER_BILL_FIELDS if bill_type == "power" else S.WATER_BILL_FIELDS
    data = dict(b.data or {}) if b else {}
    if bill_type == "power" and not data.get("tou"):
        data["tou"] = [{"band": t, "price": None, "kwh": None} for t in S.TOU_BANDS]
    refs = (b.source_refs or {}) if b else {}
    tou_ver = None
    if bill_type == "power":
        data, ver = S.apply_tou_prices(db, period, data)
        if ver:
            tou_ver = {"effective_from": ver["effective_from"], "note": ver["note"]}
    return {"period": period, "bill_type": bill_type, "fields": [{"key": k, "label": l} for k, l in fields], "data": data,
            "tou_price_version": tou_ver,
            "sources": {k: _excel_link(v) for k, v in refs.items()}, "updated_by": b.updated_by if b else None,
            "updated_at": b.updated_at if b else None, "closed": _closed(db, period)}


@router.put("/bills/{bill_type}")
def put_bill(bill_type: str, body: dict[str, Any], period: str = Query(...), db: Session = Depends(get_db),
             user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    period = _period(period)
    _guard_open(db, period)
    if bill_type not in ("power", "water"):
        raise HTTPException(404)
    keys = {k for k, _ in (S.POWER_BILL_FIELDS if bill_type == "power" else S.WATER_BILL_FIELDS)} | {"tou"}
    bad = set(body) - keys
    if bad:
        raise HTTPException(422, f"不認得的欄位：{', '.join(sorted(bad))}")
    b = db.query(UtilityBill).filter(UtilityBill.period == period, UtilityBill.bill_type == bill_type).first()
    if b is None:
        b = UtilityBill(period=period, bill_type=bill_type, data={}, source_refs={})
        db.add(b)
    old = dict(b.data or {})
    if "tou" in body and S.tou_version_for(db, period):
        # 已有啟用中的三段式電費單價：單價一律取主檔，帳單只存度數
        kwh_only = [{"band": t.get("band"), "kwh": t.get("kwh")} for t in (body["tou"] or [])]
        body["tou"] = S.apply_tou_prices(db, period, {"tou": kwh_only})[0]["tou"]
    new = {**old, **body}
    refs = dict(b.source_refs or {})
    for k in body:
        if old.get(k) != body[k]:
            S.audit(db, f"bill.{bill_type}", period, k, old.get(k), body[k], None, _uname(user))
            refs[k] = "Portal 輸入"
    b.data, b.source_refs, b.updated_by = new, refs, _uname(user)
    db.commit()
    return get_bill(bill_type, period, db)


def _thai_auto_value(nodes: dict) -> Optional[float]:
    """系統計算的泰市場請款度數（與計算引擎 b.thai 無覆寫時相同：泰市場校正後 × 第二次校正倍率，取整數）。"""
    a, f = nodes.get("cal2.thai"), nodes.get("b.factor")
    if a is None or f is None or a.value is None or f.value is None:
        return None
    return round(a.value * f.value)


def _half_start_month(period: str) -> int:
    """本半年度的第一個月（1 月或 7 月）。"""
    return 1 if int(period[5:7]) <= 6 else 7


def _ev_half_before(db: Session, period: str) -> Optional[float]:
    """本半年度、本月以前各月的充電樁電費＋回饋金（依各月單價）。任一個月沒有每日電量 → None，避免少算。"""
    total = 0.0
    for m in range(_half_start_month(period), int(period[5:7])):
        ym = f"{period[:4]}-{m:02d}"
        rows = db.query(UtilityEvDaily).filter(UtilityEvDaily.period == ym).all()
        if not rows:
            return None
        params = S.get_params(db, ym)
        price, back = params.get("ev_price"), params.get("ev_feedback_rate")
        rate = float(6.13 if price is None else price) + float(1 if back is None else back)
        total += sum(S.f(r.kwh) or 0.0 for r in rows) * rate
    return round(total, 4)


def _ev_half_note(period: str) -> str:
    first, m = _half_start_month(period), int(period[5:7])
    if first == m:
        return f"{m} 月是本半年度第一個月，之前沒有金額（填 0）。"
    span = f"{first} 月" if first == m - 1 else f"{first}～{m - 1} 月"
    return f"本半年度 {m} 月以前（{span}）的充電樁電費＋回饋金合計。"


def _auto_value(db: Session, period: str, nodes: dict, key: str, label: str) -> tuple[Optional[float], Optional[str]]:
    """「營業與其他資料」可由系統算出的建議值（只顯示，使用者按「帶入」並存檔才寫入）。回傳 (值, 顯示名稱)。"""
    def node(k: str) -> Optional[float]:
        n = nodes.get(k)
        return None if n is None or not n.value else round(n.value)

    if key == "override.thai_kwh":
        return _thai_auto_value(nodes), None
    if key == "ev_half_year_before":
        return _ev_half_before(db, period), None
    if key == "thai_other_fee":  # 合約固定金額：帶最近一個月已填的值
        r = (db.query(UtilityMonthlyInput)
             .filter(UtilityMonthlyInput.key == key, UtilityMonthlyInput.period < period,
                     UtilityMonthlyInput.value_num.isnot(None))
             .order_by(UtilityMonthlyInput.period.desc()).first())
        return (None, None) if r is None else (S.f(r.value_num), f"上期（{r.period}）")
    if key.startswith("custom:") and "泰市場扣款" in label:  # 未校正抄錶度數 × 單價（未稅）
        if "水費" in label:
            n = nodes.get("tw.thai_charge")
            if not n or not n.value:
                return None, None
            src = "全棟泰市場水錶×單價" if str(getattr(n, "formula", "")).startswith("全棟") else None
            return node("tw.thai_charge"), src
        if "電費" in label:
            # 抄錶不齊或有分錶沒單價時不給建議值，避免帶入少算的金額
            kwh, raw, unpriced = (nodes.get(k) for k in ("tenant.thai_kwh", "cal2.thai_raw", "tenant.thai_unpriced_kwh"))
            if kwh is None or raw is None or abs((kwh.value or 0) - (raw.value or 0)) > 0.5 or (unpriced and unpriced.value):
                return None, None
            return node("tenant.thai_fee"), None
    return None, None


@router.get("/inputs", dependencies=[Depends(_need(*VIEW))])
def get_inputs(period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    rows = {r.key: r for r in db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period)}
    try:
        nodes = S.run_calc(db, period)
        thai_note = S.thai_formula_note(nodes)
    except Exception:  # 計算失敗時退回已存備註
        nodes, thai_note = {}, None
    items = _ensure_input_items(db)
    autos = {it.key: _auto_value(db, period, nodes, it.key, it.label) for it in items}
    out = [{"key": it.key, "label": it.label, "default_label": it.default_label, "is_custom": bool(it.is_custom),
            "value": S.f(rows[it.key].value_num) if it.key in rows else None,
            "auto_value": autos[it.key][0], "auto_label": autos[it.key][1],
            "note": (thai_note if it.key == "override.thai_kwh" and thai_note else None) or
                    (_ev_half_note(period) if it.key == "ev_half_year_before" else None) or ((rows[it.key].note or S.INPUT_FIELD_NOTES.get(it.key)) if it.key in rows else S.INPUT_FIELD_NOTES.get(it.key)),
            "source": _excel_link(rows[it.key].source_ref) if it.key in rows else None,
            "updated_by": rows[it.key].updated_by if it.key in rows else None} for it in items]
    order = _override_order(rows)
    overrides = [{"key": k, "label": f"人工金額：{k.split(':', 1)[1]}", "value": S.f(r.value_num), "note": r.note,
                  "source": _excel_link(r.source_ref), "updated_by": r.updated_by}
                 for k, r in rows.items() if k.startswith("tenant_fee_override:")]
    overrides.sort(key=lambda o: (order.index(o["key"]) if o["key"] in order else len(order), o["key"]))
    ext_prices = {k.split(":", 1)[1]: S.f(r.value_num) for k, r in rows.items() if k.startswith("ext_price:")}
    return {"period": period, "fields": out, "overrides": overrides, "closed": _closed(db, period), "ext_prices": ext_prices}


class InputIn(BaseModel):
    key: str
    value: Optional[float] = None
    note: Optional[str] = Field(None, max_length=500)


@router.put("/inputs")
def put_inputs(items: list[InputIn], period: str = Query(...), db: Session = Depends(get_db),
               user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    period = _period(period)
    _guard_open(db, period)
    valid = {k for k, _ in S.INPUT_FIELDS} | {r.key for r in db.query(UtilityInputItem).all()}
    for it in items:
        if it.key == "avg_temp":
            raise HTTPException(422, "台北市月均溫由中央氣象署自動抓取，不可手動修改")
        if it.key not in valid and not it.key.startswith(("tenant_fee_override:", "ext_price:")):
            raise HTTPException(422, f"不認得的欄位：{it.key}")
        r = db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period, UtilityMonthlyInput.key == it.key).first()
        if r is None:
            r = UtilityMonthlyInput(period=period, key=it.key)
            db.add(r)
        if S.f(r.value_num) != it.value:
            S.audit(db, "input", period, it.key, S.f(r.value_num), it.value, it.note, _uname(user))
            r.source_ref = "Portal 輸入"
        r.value_num, r.note, r.updated_by = it.value, it.note, _uname(user)
    db.commit()
    return get_inputs(period, db)


@router.post("/inputs/avg-temp/sync")
def sync_avg_temp(period: str = Query(...), db: Session = Depends(get_db),
                  user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    """立即向中央氣象署抓取該月臺北平均溫度並寫入（唯讀欄位的唯一寫入途徑）。"""
    period = _period(period)
    _guard_open(db, period)
    try:
        UTS.sync_period(db, period, user=_uname(user))
    except Exception as exc:
        raise HTTPException(502, f"氣象署抓取失敗：{exc}")
    return get_inputs(period, db)


OVERRIDE_ORDER_KEY = "_override_order"   # 每月一列，value_text 存人工金額的顯示順序（JSON）


def _override_order(rows: dict) -> list[str]:
    r = rows.get(OVERRIDE_ORDER_KEY)
    if r is None or not r.value_text:
        return []
    try:
        v = json.loads(r.value_text)
        return [str(x) for x in v] if isinstance(v, list) else []
    except ValueError:
        return []


class OverrideOrderIn(BaseModel):
    keys: list[str]


@router.put("/inputs/overrides/order")
def reorder_input_overrides(body: OverrideOrderIn, period: str = Query(...), db: Session = Depends(get_db),
                            user: User = Depends(_need("utility_admin", "utility_bill_entry"))):
    period = _period(period)
    _guard_open(db, period)
    if any(not k.startswith("tenant_fee_override:") for k in body.keys):
        raise HTTPException(422, "排序只能套用在人工金額項目")
    r = db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period, UtilityMonthlyInput.key == OVERRIDE_ORDER_KEY).first()
    if r is None:
        r = UtilityMonthlyInput(period=period, key=OVERRIDE_ORDER_KEY)
        db.add(r)
    r.value_text = json.dumps(body.keys, ensure_ascii=False)
    r.updated_by = _uname(user)
    db.commit()
    return get_inputs(period, db)


@router.delete("/inputs/items/{key}")
def delete_input_item(key: str, period: str = Query(...), db: Session = Depends(get_db),
                      user: User = Depends(_need("utility_admin", "utility_bill_entry"))):
    """刪除自訂項目（custom:*）及其各月數值。任一已月結的月份有此項目數值時拒絕刪除。"""
    period = _period(period)
    _guard_open(db, period)
    if not key.startswith("custom:"):
        raise HTTPException(422, "只能刪除自訂項目")
    item = db.query(UtilityInputItem).filter(UtilityInputItem.key == key).first()
    if item is None:
        raise HTTPException(404, "找不到此項目")
    periods = [p for (p,) in db.query(UtilityMonthlyInput.period).filter(UtilityMonthlyInput.key == key).distinct()]
    closed = sorted(p for p in periods if _closed(db, p))
    if closed:
        raise HTTPException(409, f"{'、'.join(closed)} 已月結，不可刪除此項目")
    for r in db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.key == key).all():
        S.audit(db, "input", r.period, key, S.f(r.value_num), None, "刪除自訂項目", _uname(user))
        db.delete(r)
    S.audit(db, "input_item", "-", key, item.label, None, "刪除自訂項目", _uname(user))
    db.delete(item)
    db.commit()
    return get_inputs(period, db)


@router.delete("/inputs/override")
def delete_input_override(key: str = Query(...), period: str = Query(...), db: Session = Depends(get_db),
                          user: User = Depends(_need("utility_admin", "utility_bill_entry"))):
    """刪除人工金額（tenant_fee_override:*）。月結後鎖定，不可刪除。"""
    period = _period(period)
    _guard_open(db, period)
    if not key.startswith("tenant_fee_override:"):
        raise HTTPException(422, "只能刪除人工金額項目")
    r = db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.period == period, UtilityMonthlyInput.key == key).first()
    if r is None:
        raise HTTPException(404, "找不到此項目")
    S.audit(db, "input", period, key, S.f(r.value_num), None, "刪除人工金額", _uname(user))
    db.delete(r)
    db.commit()
    return get_inputs(period, db)


# ── 營業與其他資料：項目名稱、順序（伺服器共用）、新增項目 ──
INPUT_EDIT_KEYS = ("utility_admin", "utility_bill_entry")


def _ensure_input_items(db: Session) -> list[UtilityInputItem]:
    """補齊預設項目（S.INPUT_FIELDS）到 utility_input_items，回傳依順序排列的清單。"""
    rows = {r.key: r for r in db.query(UtilityInputItem).all()}
    changed = False
    for i, (k, l) in enumerate(S.INPUT_FIELDS):
        if k not in rows:
            r = UtilityInputItem(key=k, label=l, default_label=l, sort_order=i * 10, is_custom=False)
            db.add(r)
            rows[k] = r
            changed = True
    if changed:
        db.commit()
    return sorted(rows.values(), key=lambda r: (r.sort_order, r.id or 0))


class InputItemLabelIn(BaseModel):
    label: str = Field(..., min_length=1, max_length=120)


class InputItemOrderIn(BaseModel):
    keys: list[str]


@router.patch("/inputs/items/{key}")
def rename_input_item(key: str, body: InputItemLabelIn, db: Session = Depends(get_db),
                      user: User = Depends(_need("utility_admin", "utility_bill_entry"))):
    label = body.label.strip()
    if not label:
        raise HTTPException(422, "項目名稱不可為空")
    _ensure_input_items(db)
    r = db.query(UtilityInputItem).filter(UtilityInputItem.key == key).first()
    if r is None:
        raise HTTPException(404, "找不到此項目")
    S.audit(db, "input_item", "-", key, r.label, label, None, _uname(user))
    r.label, r.updated_by = label, _uname(user)
    db.commit()
    return {"ok": True}


@router.put("/inputs/items/order")
def reorder_input_items(body: InputItemOrderIn, db: Session = Depends(get_db),
                        user: User = Depends(_need("utility_admin", "utility_bill_entry"))):
    items = _ensure_input_items(db)
    by_key = {r.key: r for r in items}
    listed = [k for k in dict.fromkeys(body.keys) if k in by_key]
    rest = [r.key for r in items if r.key not in set(listed)]
    for i, k in enumerate(listed + rest):
        by_key[k].sort_order = i * 10
        by_key[k].updated_by = _uname(user)
    db.commit()
    return {"ok": True}


@router.post("/inputs/items")
def add_input_item(body: InputItemLabelIn, db: Session = Depends(get_db),
                   user: User = Depends(_need("utility_admin", "utility_bill_entry"))):
    label = body.label.strip()
    if not label:
        raise HTTPException(422, "項目名稱不可為空")
    items = _ensure_input_items(db)
    key = "custom:" + uuid.uuid4().hex[:8]
    max_sort = max([r.sort_order for r in items] or [0])
    db.add(UtilityInputItem(key=key, label=label, default_label=None, sort_order=max_sort + 10,
                            is_custom=True, updated_by=_uname(user)))
    S.audit(db, "input_item", "-", key, None, label, None, _uname(user))
    db.commit()
    return {"key": key}


@router.get("/ev", dependencies=[Depends(_need(*VIEW))])
def get_ev(period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    y, m = map(int, period.split("-"))
    rows = {r.day: r for r in db.query(UtilityEvDaily).filter(UtilityEvDaily.period == period)}
    days = [date(y, m, d) for d in range(1, S.last_day(period).day + 1)]
    out = [{"day": d.isoformat(), "kwh": S.f(rows[d].kwh) if d in rows else None,
            "source": _excel_link(rows[d].source_ref) if d in rows else None} for d in days]
    return {"period": period, "rows": out, "total": round(sum(r["kwh"] or 0 for r in out), 3), "closed": _closed(db, period)}


class EvIn(BaseModel):
    day: date
    kwh: Optional[float] = Field(None, ge=0)


@router.put("/ev")
def put_ev(items: list[EvIn], period: str = Query(...), db: Session = Depends(get_db),
           user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    period = _period(period)
    _guard_open(db, period)
    for it in items:
        if it.day.strftime("%Y-%m") != period:
            raise HTTPException(422, f"{it.day} 不在 {period}")
        r = db.query(UtilityEvDaily).filter(UtilityEvDaily.day == it.day).first()
        if r is None:
            r = UtilityEvDaily(day=it.day, period=period)
            db.add(r)
        if S.f(r.kwh) != it.kwh:
            S.audit(db, "ev", it.day.isoformat(), "kwh", S.f(r.kwh), it.kwh, None, _uname(user))
            r.source_ref = "Portal 輸入"
        r.kwh = it.kwh or 0
    db.commit()
    return get_ev(period, db)


# ── 充電椿 CPMS 同步（設定頁「同步充電樁」TAB）：預覽 → 確認寫入 ───────────────
@router.post("/ev/cpms/preview")
def ev_cpms_preview(period: str = Query(...), db: Session = Depends(get_db),
                    user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    """讀取同步 Server 上已下載的 CPMS CSV（由排程的 sync_tool 負責下載），回傳與現有資料的差異，不寫入。"""
    period = _period(period)
    if EVS.is_closed(db, period):
        raise HTTPException(409, f"{period} 已月結鎖定，無法同步")
    from app.core.config import settings as _cfg
    path = _cfg.EV_CPMS_CSV_PATH
    if not os.path.isfile(path):
        raise HTTPException(404, f"找不到 CPMS 檔案：{path}（請先執行 CPMS 下載作業）")
    with open(path, "rb") as f:
        raw = f.read()
    try:
        daily, skipped = EVS.parse_csv_text(EVS.decode_csv_bytes(raw))
        file_period = EVS.derive_period(daily.keys())
    except ValueError as e:
        raise HTTPException(422, str(e))
    if file_period != period:
        raise HTTPException(422, f"CPMS 檔案是 {file_period} 的資料，與所選期間 {period} 不符")
    plan = EVS.build_plan(db, period, daily)
    plan["skipped"] = skipped
    plan["daily"] = [{"day": d.isoformat(), "kwh": v} for d, v in sorted(daily.items())]
    plan["source_path"] = path
    plan["source_updated_at"] = _dt.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    return plan


@router.post("/ev/cpms/apply")
def ev_cpms_apply(items: list[EvIn], period: str = Query(...), db: Session = Depends(get_db),
                  user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    """寫入預覽確認過的每日用電量（只寫新增與變更的日期；既有但 CSV 沒有的日期保留）。"""
    period = _period(period)
    daily = {}
    for it in items:
        if it.day.strftime("%Y-%m") != period:
            raise HTTPException(422, f"{it.day} 不在 {period}")
        if it.kwh is not None:
            daily[it.day] = round(it.kwh, 3)
    try:
        n = EVS.apply_daily(db, period, daily, f"CPMS 同步 {period}", _uname(user))
    except EVS.EvClosedError as e:
        raise HTTPException(409, str(e))
    return {"period": period, "written": n}


# ── 計算、追溯、驗證 ──────────────────────────────────────────────────────────
def _node_out(n: calc.Node) -> dict:
    d = n.as_dict()
    d["excel_link"] = _excel_link(n.excel)
    return d


@router.get("/calc", dependencies=[Depends(_need(*VIEW))])
def run_calc(period: str = Query(...), group: Optional[str] = None, db: Session = Depends(get_db)):
    period = _period(period)
    c = db.query(UtilityClose).filter(UtilityClose.period == period).first()
    if c and c.status == "closed" and c.result:
        nodes = {k: calc.Node(**{f: v.get(f) for f in ("key", "label", "value", "formula", "inputs", "excel", "unit", "group")})
                 for k, v in c.result.items()}
        snap = True
    else:
        nodes, snap = S.run_calc(db, period), False
    items = [_node_out(n) for n in nodes.values() if group is None or n.group == group]
    return {"period": period, "snapshot": snap, "groups": sorted({n.group for n in nodes.values()}), "nodes": items}


@router.get("/trace/{node_key}", dependencies=[Depends(_need(*VIEW))])
def trace(node_key: str, period: str = Query(...), depth: int = Query(3, ge=1, le=6), db: Session = Depends(get_db)):
    nodes = S.run_calc(db, _period(period))
    if node_key not in nodes:
        raise HTTPException(404, f"沒有節點 {node_key}")

    def walk(k: str, d: int) -> dict:
        n = nodes.get(k)
        if n is None:
            return {"key": k, "label": k, "value": None, "children": []}
        out = _node_out(n)
        out["children"] = [walk(i, d - 1) for i in n.inputs] if d > 0 else []
        return out
    return walk(node_key, depth)


@router.get("/verify", dependencies=[Depends(_need(*VIEW))])
def verify(period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    res = S.full_verify(db, period)
    db.commit()
    for r in res["excel"]["rows"]:
        r["excel_link"] = _excel_link(f"{r['excel_file']}｜{r['excel_cell']}")
    for r in res["readings"]:
        r["source"] = _excel_link(r.get("source_ref"))
    return res


# ── 月結與報表 ────────────────────────────────────────────────────────────────
class CloseIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)


@router.post("/close")
def close_period(period: str = Query(...), body: CloseIn = CloseIn(), db: Session = Depends(get_db),
                 user: User = Depends(_need("utility_close", "utility_admin"))):
    period = _period(period)
    if _closed(db, period):
        raise HTTPException(409, f"{period} 已月結；要重新月結請先解鎖（需填原因）")
    res = S.full_verify(db, period)
    errs = [x for x in res["sum_checks"] if x["status"] == "error"]
    if errs:
        raise HTTPException(422, "加總驗證有錯誤，無法月結：" + "、".join(f"{x['code']} {x['label']}" for x in errs))
    nodes = S.run_calc(db, period)
    c = db.query(UtilityClose).filter(UtilityClose.period == period).first() or UtilityClose(period=period)
    db.add(c)
    vers = db.query(UtilityCloseVersion).filter(UtilityCloseVersion.period == period)
    if c.result and vers.count() == 0:
        # 本功能上線前已月結過：先把舊快照補成第 1 版，免得被覆蓋後無從比較
        db.add(UtilityCloseVersion(period=period, version_no=1, result=c.result, closed_by=c.closed_by, closed_at=c.closed_at,
                                   reopen_reason=c.reopen_reason, close_note="（版本功能上線前的月結）"))
        db.flush()
    next_no = (db.query(func.max(UtilityCloseVersion.version_no)).filter(UtilityCloseVersion.period == period).scalar() or 0) + 1
    now = datetime.now()
    c.status, c.result, c.closed_by, c.closed_at = "closed", calc.nodes_to_dict(nodes), _uname(user), now
    db.add(UtilityCloseVersion(period=period, version_no=next_no, result=c.result, closed_by=_uname(user), closed_at=now,
                               close_note=(body.reason or "").strip() or None))
    for s in db.query(UtilitySession).filter(UtilitySession.period == period):
        s.status = "locked"
    S.audit(db, "close", period, "status", "open", "closed", body.reason, _uname(user))
    db.commit()
    return {"ok": True, "version_no": next_no, "warnings": [x for x in res["sum_checks"] if x["status"] == "warn"]}


@router.post("/reopen")
def reopen_period(body: CloseIn, period: str = Query(...), db: Session = Depends(get_db),
                  user: User = Depends(_need("utility_close", "utility_admin"))):
    period = _period(period)
    if not (body.reason or "").strip():
        raise HTTPException(422, "解鎖必須填寫原因")
    c = db.query(UtilityClose).filter(UtilityClose.period == period).first()
    if c is None or c.status != "closed":
        raise HTTPException(409, "此月份未月結")
    c.status, c.reopen_reason = "open", body.reason
    last = (db.query(UtilityCloseVersion).filter(UtilityCloseVersion.period == period)
            .order_by(UtilityCloseVersion.version_no.desc()).first())
    if last is not None and last.reopened_at is None:
        last.reopened_by, last.reopened_at, last.reopen_reason = _uname(user), datetime.now(), body.reason
    for s in db.query(UtilitySession).filter(UtilitySession.period == period, UtilitySession.status == "locked"):
        s.status = "submitted"
    S.audit(db, "close", period, "status", "closed", "open", body.reason, _uname(user))
    db.commit()
    return {"ok": True}


CLAIM_KEYS = [
    ("電費", [("claim.power_hotel", "向飯店請款電費"), ("claim.power_mall", "春大直（商場）電費"), ("b.hotel_kwh", "飯店請款度數"),
             ("b.mall_kwh", "商場請款度數"), ("bill.total_amount", "台電帳單金額"), ("bill.kwh", "台電計費度數")]),
    ("水費", [("w.hotel_fee", "飯店水費"), ("claim.water_mall", "商場水費"), ("claim.water_thai", "泰市場水費"),
             ("claim.water_total", "春大直水費（含泰市場）"), ("w.bill_total", "台水帳單金額")]),
    ("專櫃與外部", [("tenant.fee_total", "專櫃＋泰市場電費"), ("tw.total_fee", "專櫃＋泰市場水費"), ("ext.cht_fee", "中華電信基地台"),
                ("ext.twm_fee", "台灣大哥大基地台"), ("ev.total", "充電樁電費＋回饋金")]),
    ("ESG", [("esg.mall_kwh", "商場度數"), ("esg.hotel_kwh", "飯店度數"), ("esg.carbon", "碳排量 kg"), ("esg.dui", "全棟 DUI"),
             ("esg.eui_hotel", "飯店 EUI"), ("esg.eui_mall", "商場 EUI")]),
]


# ── 歷次月結版本與差異（2026-11-29 21:36） ─────────────────────────────────────
def _ver_out(v: UtilityCloseVersion) -> dict:
    r = v.result or {}
    pick = lambda k: (r.get(k) or {}).get("value")  # noqa: E731
    return {"version_no": v.version_no, "closed_by": v.closed_by, "closed_at": v.closed_at, "close_note": v.close_note,
            "reopened_by": v.reopened_by, "reopened_at": v.reopened_at, "reopen_reason": v.reopen_reason,
            "summary": {k: pick(k) for k in ("claim.power_hotel", "claim.power_mall", "claim.water_total", "w.hotel_fee",
                                              "tenant.fee_total", "tw.total_fee", "b.mall_kwh", "b.hotel_kwh")}}


@router.get("/close-versions", dependencies=[Depends(_need(*VIEW))])
def close_versions(period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    vs = (db.query(UtilityCloseVersion).filter(UtilityCloseVersion.period == period)
          .order_by(UtilityCloseVersion.version_no.desc()).all())
    c = db.query(UtilityClose).filter(UtilityClose.period == period).first()
    legacy = bool(c and c.result and not vs)
    return {"period": period, "closed": _closed(db, period), "versions": [_ver_out(v) for v in vs], "legacy_snapshot": legacy}


def _version_nodes(db: Session, period: str, which: str) -> tuple[dict, str]:
    if which == "live":
        return calc.nodes_to_dict(S.run_calc(db, period)), "目前即時計算"
    if which == "legacy":
        c = db.query(UtilityClose).filter(UtilityClose.period == period).first()
        if c is None or not c.result:
            raise HTTPException(404, "沒有月結快照")
        return c.result, "月結快照"
    try:
        no = int(which)
    except ValueError:
        raise HTTPException(422, "版本請填數字、live 或 legacy")
    v = db.query(UtilityCloseVersion).filter(UtilityCloseVersion.period == period, UtilityCloseVersion.version_no == no).first()
    if v is None or not v.result:
        raise HTTPException(404, f"沒有第 {no} 版")
    return v.result, f"第 {no} 版"


@router.get("/close-versions/compare", dependencies=[Depends(_need(*VIEW))])
def compare_versions(period: str = Query(...), a: str = Query(...), b: str = Query(...), db: Session = Depends(get_db)):
    """a＝基準（舊），b＝比較（新）；回傳請款項目對照與所有變動的計算節點。"""
    period = _period(period)
    na, la = _version_nodes(db, period, a)
    nb, lb = _version_nodes(db, period, b)

    def val(n: dict, k: str):
        x = n.get(k)
        return None if x is None else x.get("value")

    def row(k: str, label: Optional[str] = None) -> dict:
        x = nb.get(k) or na.get(k) or {}
        va, vb = val(na, k), val(nb, k)
        diff = None if va is None or vb is None else vb - va
        return {"key": k, "label": label or x.get("label", k), "group": x.get("group", ""), "unit": x.get("unit", ""),
                "a": va, "b": vb, "diff": diff,
                "changed": (va is None) != (vb is None) or (diff is not None and abs(diff) > 1e-6)}

    claims = [{"title": t, "items": [row(k, lbl) for k, lbl in keys]} for t, keys in CLAIM_KEYS]
    changes = [r for r in (row(k) for k in sorted(set(na) | set(nb))) if r["changed"]]
    changes.sort(key=lambda r: (r["group"], r["key"]))
    return {"period": period, "a": {"id": a, "label": la}, "b": {"id": b, "label": lb}, "claims": claims,
            "changes": changes, "changed_count": len(changes), "node_count": len(set(na) | set(nb))}


@router.get("/reports", dependencies=[Depends(_need(*VIEW))])
def reports(period: str = Query(...), db: Session = Depends(get_db)):
    period = _period(period)
    nodes = S.run_calc(db, period)
    out = []
    for title, keys in CLAIM_KEYS:
        out.append({"title": title, "items": [{**_node_out(nodes[k]), "label": lbl} if k in nodes else
                                              {"key": k, "label": lbl, "value": None} for k, lbl in keys]})
    return {"period": period, "closed": _closed(db, period), "sections": out}


# ── 主檔設定 ────────────────────────────────────────────────────────────────
@router.get("/meters", dependencies=[Depends(_need(*VIEW))])
def meters(db: Session = Depends(get_db)):
    cols = ("id", "code", "name", "kind", "side", "parent_code", "group_key", "floor", "location", "route", "route_seq",
            "tenant_code", "brand_name", "billing_group", "deduct_group", "fee_round", "allow_zero", "is_active", "notes", "decimals", "is_taipower")
    out = []
    for m in db.query(UtilityMeter).order_by(UtilityMeter.route, UtilityMeter.route_seq).all():
        d = {c: getattr(m, c) for c in cols}
        d.update(multiplier=S.f(m.multiplier), max_reading=S.f(m.max_reading), price_summer=S.f(m.price_summer),
                 price_nonsummer=S.f(m.price_nonsummer), excel_ref=_excel_link(m.excel_ref))
        out.append(d)
    return out


class MeterIn(BaseModel):
    name: Optional[str] = None
    location: Optional[str] = None
    floor: Optional[str] = None
    route_seq: Optional[int] = None
    multiplier: Optional[float] = Field(None, gt=0)
    max_reading: Optional[float] = Field(None, gt=0)
    price_summer: Optional[float] = Field(None, ge=0)
    price_nonsummer: Optional[float] = Field(None, ge=0)
    billing_group: Optional[str] = None
    allow_zero: Optional[bool] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


@router.put("/meters/{mid}")
def update_meter(mid: int, body: MeterIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    m = db.get(UtilityMeter, mid)
    if m is None:
        raise HTTPException(404)
    for k, v in body.model_dump(exclude_unset=True).items():
        old = getattr(m, k)
        if (S.f(old) if isinstance(v, float) else old) != v:
            S.audit(db, "meter", m.code, k, old, v, None, _uname(user))
            setattr(m, k, v)
    db.commit()
    return {"ok": True}


@router.get("/params", dependencies=[Depends(_need(*VIEW))])
def params(db: Session = Depends(get_db)):
    labels = {k: l for k, _, l in S.DEFAULT_PARAMS}
    rows = (db.query(UtilityParam).filter(~UtilityParam.key.like(S.TOU_KEY + "%"), ~UtilityParam.key.like("excel.%"))
            .order_by(UtilityParam.key, UtilityParam.effective_from).all())
    return [{"id": r.id, "key": r.key, "label": r.label or labels.get(r.key), "effective_from": r.effective_from,
             "value": r.value_text if r.key in S.TEXT_PARAMS else S.f(r.value_num), "is_text": r.key in S.TEXT_PARAMS,
             "updated_by": r.updated_by, "updated_at": r.updated_at} for r in rows]


class ParamIn(BaseModel):
    key: str
    effective_from: str
    value: Any


@router.put("/params")
def put_param(body: ParamIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    eff = _period(body.effective_from)
    labels = {k: l for k, _, l in S.DEFAULT_PARAMS}
    if body.key not in labels and body.key != "summer_weight":
        raise HTTPException(422, f"不認得的參數：{body.key}")
    r = db.query(UtilityParam).filter(UtilityParam.key == body.key, UtilityParam.effective_from == eff).first()
    if r is None:
        r = UtilityParam(key=body.key, effective_from=eff, label=labels.get(body.key, "夏月權重（該月覆寫）"))
        db.add(r)
    old = r.value_text if body.key in S.TEXT_PARAMS else S.f(r.value_num)
    if body.key in S.TEXT_PARAMS:
        r.value_text = str(body.value)
    else:
        try:
            r.value_num = float(body.value)
        except (TypeError, ValueError):
            raise HTTPException(422, "參數值必須是數字")
    r.updated_by = _uname(user)
    S.audit(db, "param", f"{body.key}@{eff}", "value", old, body.value, None, _uname(user))
    db.commit()
    return {"ok": True}


# ── 基本電費設定（主檔設定 TAB，2026-12-30） ────────────────────────────────
@router.get("/basic-fee-settings", dependencies=[Depends(_need(*VIEW))])
def get_basic_fee_settings(period: str = Query(...), db: Session = Depends(get_db)):
    """基本電費的設定值、三種季別算法與該年 12 個月的帶入結果。數字與分攤計價表同一來源（utility_params）。"""
    period = _period(period)
    year = period[:4]
    labels = {k: l for k, _, l in S.DEFAULT_PARAMS}
    keys = list(US.BASIC_FEE_KEYS)
    rows = (db.query(UtilityParam).filter(UtilityParam.key.in_(keys))
            .order_by(UtilityParam.effective_from.desc(), UtilityParam.key).all())
    bills = {b.period: (b.data or {}).get("basic_fee") for b in
             db.query(UtilityBill).filter(UtilityBill.bill_type == "power", UtilityBill.period.like(f"{year}-%")).all()}
    overrides = {r.effective_from for r in db.query(UtilityParam).filter(
        UtilityParam.key == "summer_weight", UtilityParam.effective_from.like(f"{year}-%")).all()}
    closed = {c.period for c in db.query(UtilityClose).filter(UtilityClose.status == "closed").all()}
    months = []
    for m in range(1, 13):
        p = f"{year}-{m:02d}"
        months.append({"period": p, "closed": p in closed, "override": p in overrides,
                       **US.basic_fee_month(S.get_params(db, p), bills.get(p))})
    current = US.basic_fee_settings(S.get_params(db, period))
    return {"period": period, "current": {k: current[f] for k, f in US.BASIC_FEE_KEYS.items()},
            "current_season": US.season_label(current["w"]), "seasons": US.basic_fee_seasons(current), "months": months,
            "latest_closed": max(closed) if closed else None,
            "history": [{"id": r.id, "key": r.key, "label": labels.get(r.key) or r.label, "effective_from": r.effective_from,
                         "value": S.f(r.value_num), "updated_by": r.updated_by, "updated_at": r.updated_at} for r in rows]}


class BasicFeeSettingsIn(BaseModel):
    effective_from: str
    basic_price_nonsummer: float = Field(gt=0)
    basic_price_summer: float = Field(gt=0)
    contract_kw: float = Field(gt=0)
    hotel_contract_kw: float = Field(gt=0)
    hotel_basic_factor: float = Field(gt=0, le=1)


@router.put("/basic-fee-settings")
def put_basic_fee_settings(body: BasicFeeSettingsIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    """從生效月份起套用；只寫入有變動的值，之前的月份不變。已月結月份不可變更。"""
    eff = _period(body.effective_from)
    last = db.query(UtilityClose).filter(UtilityClose.status == "closed").order_by(UtilityClose.period.desc()).first()
    if last and eff <= last.period:
        raise HTTPException(422, f"{last.period} 已月結，生效月份須晚於 {last.period}")
    labels = {k: l for k, _, l in S.DEFAULT_PARAMS}
    now = S.get_params(db, eff)
    changed = []
    for key in US.BASIC_FEE_KEYS:
        new, old = getattr(body, key), S.f(now.get(key))
        if old == new:
            continue
        r = db.query(UtilityParam).filter(UtilityParam.key == key, UtilityParam.effective_from == eff).first()
        if r is None:
            r = UtilityParam(key=key, effective_from=eff, label=labels[key])
            db.add(r)
        r.value_num, r.updated_by = new, _uname(user)
        S.audit(db, "param", f"{key}@{eff}", "value", old, new, "基本電費設定", _uname(user))
        changed.append(key)
    db.commit()
    return {"ok": True, "changed": changed}


# ── 三段式電費單價（主檔設定 TAB，2026-11-29 20:42） ─────────────────────────
@router.get("/tou-prices", dependencies=[Depends(_need(*VIEW))])
def tou_prices(period: Optional[str] = None, db: Session = Depends(get_db)):
    vers = S.tou_versions(db)
    active = S.tou_version_for(db, _period(period)) if period else (vers[0] if vers else None)
    closed = sorted(c.period for c in db.query(UtilityClose).filter(UtilityClose.status == "closed"))
    return {"bands": S.TOU_BANDS, "versions": vers, "active_effective_from": active["effective_from"] if active else None,
            "period": period, "closed_periods": closed}


class TouIn(BaseModel):
    effective_from: str
    prices: list[float]
    note: Optional[str] = Field(None, max_length=300)


@router.post("/tou-prices")
def save_tou(body: TouIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    try:
        S.save_tou_version(db, _period(body.effective_from), body.prices, body.note, _uname(user))
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.commit()
    affected = sorted({p for (p,) in db.query(UtilityBill.period).filter(UtilityBill.bill_type == "power",
                                                                        UtilityBill.period >= body.effective_from)})
    return {"ok": True, "affected_periods": [p for p in affected if S.tou_version_for(db, p)["effective_from"] == body.effective_from]}


@router.get("/audit", dependencies=[Depends(_need(*VIEW))])
def audit_logs(limit: int = Query(200, le=1000), db: Session = Depends(get_db)):
    rows = db.query(UtilityAuditLog).order_by(UtilityAuditLog.id.desc()).limit(limit).all()
    return [{"id": r.id, "entity": r.entity, "entity_id": r.entity_id, "field": r.field, "old": r.old_value, "new": r.new_value,
             "reason": r.reason, "user": r.user_name, "at": r.at} for r in rows]


# ── 現行 Excel 檔（來源連結、伺服器路徑設定、下載；2026-11-29 21:12） ─────────────────
def _file_row(db: Session, base: str, key: str, period: Optional[str], vers: dict) -> dict:
    rel, eff = S.excel_file_rel(db, key, period, vers)
    full = S.safe_excel_path(base, rel)
    exists = bool(full and os.path.isfile(full))
    st = os.stat(full) if exists else None
    return {"key": key, "name": os.path.basename(rel), "desc": S.EXCEL_FILES[key][1], "relative": rel, "effective_from": eff,
            "default_relative": S.EXCEL_FILES[key][0], "display_path": os.path.join(base, rel.replace("/", os.sep)) if base else rel,
            "exists": exists, "downloadable": exists, "size": st.st_size if st else None,
            "mtime": datetime.fromtimestamp(st.st_mtime) if st else None,
            "history": vers.get(key, [])}


@router.get("/excel-files", dependencies=[Depends(_need(*VIEW))])
def excel_files(period: Optional[str] = None, db: Session = Depends(get_db)):
    """period 給定時列出該月份適用的檔案；未給時列最新設定。"""
    base, src = S.excel_dir(db)
    vers = S.excel_file_versions(db)
    p = _period(period) if period else None
    return {"base_dir": base, "base_source": src, "base_exists": bool(base and os.path.isdir(base)),
            "env_dir": settings.UTILITY_EXCEL_DIR or "", "period": p,
            "files": [_file_row(db, base, k, p, vers) for k in S.EXCEL_FILES]}


class ExcelDirIn(BaseModel):
    path: str = Field("", max_length=400)


@router.put("/excel-settings/dir")
def set_excel_dir(body: ExcelDirIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    path = body.path.strip().strip('"')
    if path and not os.path.isabs(path):
        raise HTTPException(422, "請填伺服器上的完整路徑，例如 C:\\Portal_Data\\utility_excel")
    if path and not os.path.isdir(path):
        raise HTTPException(422, f"伺服器上找不到資料夾：{path}（請先建立資料夾並把檔案複製進去）")
    r = db.query(UtilityParam).filter(UtilityParam.key == S.EXCEL_DIR_KEY).first()
    if r is None:
        r = UtilityParam(key=S.EXCEL_DIR_KEY, effective_from=S.EXCEL_DIR_EFF, label="現行 Excel 根目錄（伺服器）")
        db.add(r)
    S.audit(db, "excel_dir", "-", "path", r.value_text, path or None, None, _uname(user))
    r.value_text, r.updated_by = path or None, _uname(user)
    db.commit()
    _refresh_file_index(db, force=True)
    return excel_files(None, db)


class ExcelFileIn(BaseModel):
    effective_from: str
    relative: str = Field(..., max_length=400)


@router.put("/excel-files/{key}")
def set_excel_file(key: str, body: ExcelFileIn, db: Session = Depends(get_db), user: User = Depends(_need("utility_admin"))):
    if key not in S.EXCEL_FILES:
        raise HTTPException(404)
    eff = _period(body.effective_from)
    try:
        rel = S.check_relative(body.relative)
    except ValueError as e:
        raise HTTPException(422, str(e))
    pkey = S.EXCEL_FILE_KEY + key
    r = db.query(UtilityParam).filter(UtilityParam.key == pkey, UtilityParam.effective_from == eff).first()
    if r is None:
        r = UtilityParam(key=pkey, effective_from=eff, label=f"現行 Excel 檔：{S.EXCEL_FILES[key][1]}")
        db.add(r)
    S.audit(db, "excel_file", f"{key}@{eff}", "relative", r.value_text, rel, None, _uname(user))
    r.value_text, r.updated_by = rel, _uname(user)
    db.commit()
    _refresh_file_index(db, force=True)
    base, _ = S.excel_dir(db)
    full = S.safe_excel_path(base, rel)
    return {"ok": True, "exists": bool(full and os.path.isfile(full)), "path": full}


@router.get("/excel-files/{key}/download", dependencies=[Depends(_need(*VIEW))])
def excel_download(key: str, eff: Optional[str] = None, period: Optional[str] = None, db: Session = Depends(get_db)):
    """eff：指定版本（生效月份；'default'＝預設檔名）；否則依 period，再否則取最新。"""
    if key not in S.EXCEL_FILES:
        raise HTTPException(404, "檔案不存在")
    base, _ = S.excel_dir(db)
    if not base:
        raise HTTPException(404, "尚未設定伺服器路徑（主檔設定 › 現行 Excel 檔）")
    vers = S.excel_file_versions(db)
    if eff == "default":
        rel = S.EXCEL_FILES[key][0]
    elif eff:
        rel = next((v["relative"] for v in vers.get(key, []) if v["effective_from"] == eff), None) or S.EXCEL_FILES[key][0]
    else:
        rel, _ = S.excel_file_rel(db, key, _period(period) if period else None, vers)
    full = S.safe_excel_path(base, rel)
    if not full or not os.path.isfile(full):
        raise HTTPException(404, f"伺服器上找不到檔案：{rel}")
    return FileResponse(full, filename=os.path.basename(full))


# ── 電錶記錄及費用計算（仿現行 Excel 兩張工作表）────────────────────────────────
from app.services import utility_sheet as US  # noqa: E402


def _meter_sheet_data(db: Session, period: str) -> dict:
    period = _period(period)
    nodes = {k: n.value for k, n in S.run_calc(db, period).items()}
    bill = S.get_bill(db, period, "power")
    matrix = _matrix_out(db, period, "building")
    params = S.get_params(db, period)
    db.commit()
    out = US.render(nodes, bill, matrix, params, period=period)
    out["period"] = period
    return out




@router.get("/calib-table", dependencies=[Depends(_need(*VIEW))])
def calib_table(period: str = Query(...), db: Session = Depends(get_db)):
    """度數校正表（唯讀）：版型依 202610抄錶ACB123；欄位在上，列為 使用度數／使用度數比／度數差／度數校正。
    數字全部來自計算節點。方案 A：泰市場六錶與 4AHR、4HARF 視為已是校正後（原值＝校正後）。
    欄位 kind：full＝四列全有；valueOnly＝只有 使用度數／度數校正（如 MOF、差異、CAM、商場／飯店總度數）。"""
    period = _period(period)
    nodes = S.run_calc(db, period)
    v = lambda k: None if nodes.get(k) is None else nodes[k].value  # noqa: E731
    # 數值以「電錶記錄及費用計算」（_meter_sheet_data／utility_sheet.render）為準；校正表只讀該表的格子
    _sheets = _meter_sheet_data(db, period)["sheets"]
    basic_screen = US.basic_fee_screen(_sheets[US.SHEET_B], S.get_params(db, period))
    sa = _sheets[US.SHEET_A]
    sv = lambda cell: (sa.get(cell) or {}).get("v")  # noqa: E731
    neg = lambda x: None if x is None else -x  # noqa: E731

    def minus(a, b):
        return None if a is None or b is None else a - b

    def div(a, b):
        return None if a is None or not b else a / b

    def add(*xs):
        return None if any(x is None for x in xs) else sum(xs)

    def grid(title, cols, total_raw, note=""):
        """cols：[(key, 欄名, 原值, 校正後, kind)]，kind 預設 full。"""
        cols = [c if len(c) == 5 else (*c, "full") for c in cols]
        full = [c for c in cols if c[4] == "full"]
        rows = [
            {"label": "使用度數", "kind": "num", "values": {k: r for k, _, r, _, _ in cols}},
            {"label": "使用度數比", "kind": "pct", "values": {k: div(r, total_raw) for k, _, r, _, _ in full}},
            {"label": "度數差", "kind": "num", "values": {k: minus(c, r) for k, _, r, c, _ in full}},
            {"label": "度數校正", "kind": "num", "values": {k: c for k, _, _, c, _ in cols}},
        ]
        if not full:
            rows = [rows[0], rows[3]]
        return {"title": title, "note": note, "columns": [{"key": k, "label": l} for k, l, _, _, _ in cols], "rows": rows}

    # ① 全棟電錶＋全棟水錶（同版型：欄位在上）
    elec = grid("全棟電錶", [
        ("mof", "MOF（台電帳單）", v("bill.mof_kwh"), v("bill.kwh"), "valueOnly"),
        ("ACB1", "商場錶 ACB1", v("usage.ACB1"), v("cal1.ACB1"), "valueOnly"),
        ("CAM", "總空調 CAM", v("usage.CAM"), v("cal1.CAM"), "valueOnly"),
        ("ACB3", "飯店錶 ACB3", v("usage.ACB3"), v("cal1.ACB3"), "valueOnly")], None)
    water = grid("全棟水錶", [
        ("bill", "台水帳單", None, v("w.bill_kwh"), "valueOnly"),
        ("mall", "商場水錶", v("w.mall_raw"), v("w.mall_kwh"), "valueOnly"),
        ("hotel", "飯店水錶（含泰市場）", v("w.hotel_raw"), v("w.hotel_cal"), "valueOnly"),
        ("thai", "泰市場水錶", v("w.thai_raw"), v("w.thai_kwh"), "valueOnly"),
        ("diff", "差異（帳單－商場－飯店）", v("w.diff"), None, "valueOnly")], None)

    # ② MOF（第一段）：ACB1、CAM、ACB3、加總、MOF、差異
    sum1_raw = add(v("usage.ACB1"), v("usage.CAM"), v("usage.ACB3"))
    b1 = grid("總電錶 MOF（第一段校正）", [
        ("ACB1", "商場錶 ACB1", v("usage.ACB1"), v("cal1.ACB1")),
        ("CAM", "總空調 CAM", v("usage.CAM"), v("cal1.CAM")),
        ("ACB3", "飯店錶 ACB3", v("usage.ACB3"), v("cal1.ACB3")),
        ("sum", "加總", sum1_raw, sv("G29")),
        ("MOF", "MOF（台電）", v("bill.mof_kwh"), None, "valueOnly"),
        ("diff", "差異（MOF－加總）", v("cal1.diff"), None, "valueOnly")], sum1_raw)

    # ③ 飯店使用度數（第二段）：同 Excel 欄序
    thai_raw = v("cal2.thai_raw")
    # 加總（校正後）＝ M＋N＋4AHR＋4HARF 的校正值；任一缺值則為 None（顯示缺讀值）
    _cal_parts = [sv("M37"), sv("N37"), sv("K37"), sv("L37")]
    sum2_cal = None if any(x is None for x in _cal_parts) else sum(_cal_parts)
    resid_raw = minus(v("usage.ACB3"), thai_raw)
    resid_cal = minus(v("cal1.ACB3"), v("cal2.thai"))
    b2 = grid("飯店使用度數（第二段校正）", [
        ("ACB3", "飯店大表 ACB3", v("usage.ACB3"), v("cal1.ACB3")),
        ("4HEPA", "4HEPA 內外場 - 泰市場", v("usage.4HEPA"), sv("E37")),
        ("4HEPB", "4HEPB 外場", v("usage.4HEPB"), sv("F37")),
        ("4HERD", "4HERD 廚房內場", v("usage.4HERD"), sv("G37")),
        ("4HERE", "4HERE 廚房內外場 - 泰市場", v("usage.4HERE"), sv("H37")),
        ("B1HELD", "B1HELD 點心房", v("usage.B1HELD"), sv("I37")),
        ("THAI-EXT", "THAI-EXT 泰市場另接 - 廚房", v("usage.THAI-EXT"), sv("J37")),
        ("4AHR", "4AHR 玖尹宴會廳", v("usage.4AHR"), sv("K37")),
        ("4HARF", "4HARF 戶外花園", v("usage.4HARF"), sv("L37")),
        ("M", "飯店－泰市場 使用度數", resid_raw, sv("M37")),
        ("N", "泰市場使用度數", thai_raw, sv("N37")),
        ("sum", "加總（ACB3＋4AHR＋4HARF）", v("cal2.base"), sum2_cal),
        ("ACB3度數", "ACB3 度數", v("usage.ACB3"), v("cal1.ACB3"), "valueOnly"),
        ("diff", "差異", v("cal2.diff"), None, "valueOnly")],
        v("cal2.base"), "度數校正取自「電錶記錄及費用計算」")

    # ④ 總空調 CAM（第三段）
    acmp2_raw = v("usage.ACMP2")
    raw10 = None if acmp2_raw is None else acmp2_raw * 0.10
    raw90 = None if acmp2_raw is None else acmp2_raw * 0.90
    acmp2_cal = v("cal3.ACMP2")
    if acmp2_cal is None:
        acmp2_cal = add(v("cal3.ACMP2_THAI"), v("cal3.ACMP2_HOTEL"))
    sum3_raw = add(v("usage.ACMP1"), v("usage.01L01"), v("usage.03L01"), acmp2_raw)
    b3 = grid("總空調 CAM（第三段校正）", [
        ("ACMP1", "商場空調 ACMP1", v("usage.ACMP1"), v("cal3.ACMP1")),
        ("01L01", "商場 1F 水洗機 01L01", v("usage.01L01"), v("cal3.01L01")),
        ("03L01", "商場 3F 靜電機 03L01", v("usage.03L01"), v("cal3.03L01")),
        ("ACMP2", "飯店空調 ACMP2", acmp2_raw, acmp2_cal),
        ("T10", "泰市場 ×10%", raw10, v("cal3.ACMP2_THAI")),
        ("H90", "飯店 ×90%", raw90, v("cal3.ACMP2_HOTEL")),
        ("sum", "加總", sum3_raw, sv("J44")),
        ("CAM", "CAM 度數", v("usage.CAM"), v("cal1.CAM"), "valueOnly"),
        ("diff", "差異（CAM－加總）", v("cal3.diff"), None, "valueOnly")], sum3_raw)

    # ⑤ 商場與飯店總度數（分攤）：同 Excel 第 48～49 列
    pub = v("pub.total")
    pub65 = None if pub is None else pub * 0.65
    mall_raw = add(v("usage.ACB1"), None if pub65 is None else -pub65, v("usage.ACMP1"), v("usage.01L01"),
                   v("usage.03L01"), thai_raw, raw10)
    hotel_raw = add(v("usage.ACB3"), pub65, None if thai_raw is None else -thai_raw, raw90)
    combo = grid("商場與飯店總度數（分攤）", [
        ("ACB1", "ACB1 度數", v("usage.ACB1"), v("cal1.ACB1"), "valueOnly"),
        ("pub", "公共用電（扣除飯店 65%）", None if pub65 is None else -pub65, None if pub65 is None else -pub65, "valueOnly"),
        ("ACMP1", "ACMP1", v("usage.ACMP1"), v("cal3.ACMP1"), "valueOnly"),
        ("01L01", "01L01", v("usage.01L01"), v("cal3.01L01"), "valueOnly"),
        ("03L01", "03L01", v("usage.03L01"), v("cal3.03L01"), "valueOnly"),
        ("thai", "泰市場使用度數", thai_raw, sv("I49"), "valueOnly"),
        ("T10", "泰市場空調 ACMP2×10%", raw10, v("cal3.ACMP2_THAI"), "valueOnly"),
        ("sum", "商場總度數", mall_raw, sv("K49"), "valueOnly"),
        ("op1", "+", None, None, "valueOnly"),
        ("ACB3_h", "ACB3 度數", v("usage.ACB3"), v("cal1.ACB3"), "valueOnly"),
        ("pub_h", "公共用電（飯店 65%）", pub65, pub65, "valueOnly"),
        ("thai_h", "泰市場度數扣除", None if thai_raw is None else -thai_raw, neg(sv("O49")), "valueOnly"),
        ("H90", "飯店空調 ACMP2×90%", raw90, v("cal3.ACMP2_HOTEL"), "valueOnly"),
        ("sum_h", "飯店總度數", hotel_raw, sv("Q49"), "valueOnly"),
        ("op2", "=", None, None, "valueOnly"),
        ("bill", "電費單度數", None, sv("S49"), "valueOnly")], None)

    return {"period": period, "screens": [
        {"title": "① 全棟電錶＋全棟水錶", "sections": [elec, water]},
        {"title": "② 總電錶 MOF（第一段）", "sections": [b1]},
        {"title": "③ 飯店使用度數（第二段）", "sections": [b2]},
        {"title": "④ 總空調 CAM（第三段）", "sections": [b3]},
        {"title": "⑤ 商場與飯店總度數（分攤）", "sections": [combo]},
        basic_screen,
    ]}


@router.get("/meter-sheet", dependencies=[Depends(_need(*VIEW))])
def meter_sheet(period: str = Query(...), db: Session = Depends(get_db)):
    return _meter_sheet_data(db, period)


@router.get("/meter-sheet/export", dependencies=[Depends(_need(*VIEW))])
def meter_sheet_export(period: str = Query(...), db: Session = Depends(get_db)):
    """匯出 .xlsx：版型與公式與現行 Excel 相同；輸入格為 Portal 數值，公式格保留 Excel 公式（開啟時由 Excel 重算）。"""
    import io
    from openpyxl import Workbook
    from app.core.excel_utils import xlsx_safe
    from app.services.utility_sheet_style import apply_sheet_style

    data = _meter_sheet_data(db, period)
    wb = Workbook()
    wb.remove(wb.active)
    for name in (US.SHEET_A, US.SHEET_B):
        ws = wb.create_sheet(US.sheet_title(name, period))
        for cell, d in data["sheets"][name].items():
            if d.get("err"):
                # 依賴缺讀值的公式：不寫公式（Excel 會把空白當 0 算出錯誤數字），改寫出原因
                ws[cell] = "缺讀值" if d["err"] == "缺讀值" else "計算錯誤"
            elif d.get("f"):
                ws[cell] = d["f"]
            elif d.get("missing"):
                ws[cell] = "未對應"
            elif d.get("t") is not None:
                ws[cell] = xlsx_safe(d["t"])
            elif d.get("v") is not None:
                ws[cell] = xlsx_safe(d["v"])
        apply_sheet_style(ws, name)
        if name == US.SHEET_A:  # 列 17~22 不呈現（隱藏而非刪除，保留列號與公式位置）
            for r in range(17, 23):
                ws.row_dimensions[r].hidden = True
    wb.calculation.fullCalcOnLoad = True
    buf = io.BytesIO()
    wb.save(buf)
    filename = f"utility_meter_fee_{period}.xlsx"
    return Response(content=buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ── 飯店商場電費指標總表（utility/reports 新 TAB，2026-12-09） ─────────────────────
from app.services import utility_kpi as KPI  # noqa: E402


@router.get("/kpi", dependencies=[Depends(_need(*VIEW))])
def get_kpi(db: Session = Depends(get_db)):
    """2019–2025 讀匯入值；2026 讀計算引擎（月結者讀快照）。樣式與版型同 Excel 原檔。"""
    return KPI.build(db)


@router.get("/kpi/export", dependencies=[Depends(_need(*VIEW))])
def export_kpi(db: Session = Depends(get_db)):
    """匯出 .xlsx：第一張為原版型（顏色、框線、欄寬），第二張為年度合計。"""
    filename = "飯店商場電費指標總表.xlsx"
    from urllib.parse import quote
    return Response(content=KPI.export_xlsx(db),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


class KpiEditIn(BaseModel):
    values: dict[str, Any]


@router.put("/kpi/{year}/{month}")
def put_kpi(year: int, month: int, body: KpiEditIn, db: Session = Depends(get_db),
            user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    """編輯指標總表的一個月份：寫入資料庫並留下異動紀錄；匯出與畫面都以資料庫為準。"""
    try:
        KPI.save_row(db, year, month, body.values, _uname(user))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ok": True}


# ── 2026 水電分析六張表（utility/reports 新 TAB，2026-12-09） ──────────────────────
from app.services import utility_sheets2026 as S26  # noqa: E402


@router.get("/s2026/{tab}", dependencies=[Depends(_need(*VIEW))])
def get_s2026(tab: str, year: int = Query(2026), db: Session = Depends(get_db)):
    """2026 年 1～12 月；每格標示來源：db（資料庫）／manual（手動）／missing（未在資料庫）／calc（計算）。"""
    try:
        return S26.build(db, tab, year)
    except ValueError as e:
        raise HTTPException(404, str(e))


class S26ItemIn(BaseModel):
    period: str
    k: str = Field(..., max_length=40)
    value: Optional[float] = None
    text: Optional[str] = Field(None, max_length=300)


@router.put("/s2026/{tab}")
def put_s2026(tab: str, items: list[S26ItemIn], year: int = Query(2026), db: Session = Depends(get_db),
              user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    """寫入手動欄位（資料庫無值時使用）；月結月份不可改。"""
    for it in items:
        _guard_open(db, _period(it.period))
    try:
        S26.save_manual(db, tab, [it.model_dump() for it in items], _uname(user))
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    return get_s2026(tab, year, db)


@router.get("/s2026/{tab}/export", dependencies=[Depends(_need(*VIEW))])
def export_s2026(tab: str, year: int = Query(2026), db: Session = Depends(get_db)):
    from urllib.parse import quote
    try:
        content = S26.export_xlsx(db, tab, year)
    except ValueError as e:
        raise HTTPException(404, str(e))
    filename = f"utility_{year}_{tab}.xlsx"
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


# ── 電表請款（月結與請款 → 電表請款 TAB，2026-12-19）：依 2026年電表 列結構，整年 12 個月 ─────
from app.services import utility_meter_billing as MB  # noqa: E402


@router.get("/claim-meter", dependencies=[Depends(_need(*VIEW))])
def claim_meter(year: int = Query(2026), db: Session = Depends(get_db)):
    return MB.build_year(db, year)


@router.get("/claim-meter/export", dependencies=[Depends(_need(*VIEW))])
def claim_meter_export(year: int = Query(2026), db: Session = Depends(get_db)):
    from urllib.parse import quote
    content = MB.export_xlsx(db, year)
    filename = f"電表請款_{year}.xlsx"
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


# ── 水費請款（月結與請款 → 水費請款 TAB，2026-12-20）：依 2026年水費 櫃位列結構，整年 12 個月 ─────
from app.services import utility_water_billing as WB  # noqa: E402


@router.get("/claim-water", dependencies=[Depends(_need(*VIEW))])
def claim_water(year: int = Query(2026), db: Session = Depends(get_db)):
    return WB.build_year(db, year)


@router.get("/claim-water/export", dependencies=[Depends(_need(*VIEW))])
def claim_water_export(year: int = Query(2026), db: Session = Depends(get_db)):
    from urllib.parse import quote
    content = WB.export_xlsx(db, year)
    filename = f"水費請款_{year}.xlsx"
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})

# ── 水電統計及請款附件五張表（utility/reports 新 TAB，2026-12-31）：讀 utility_report_cells ─────
from app.services import utility_report_book as RB  # noqa: E402


@router.get("/report-book-years", dependencies=[Depends(_need(*VIEW))])
def get_report_book_years(db: Session = Depends(get_db)):
    """請款附件已有的年度與預設年度；新年度於第一次有抄表、帳單或輸入資料時建立。"""
    RB.ensure_ready(db)
    return {"years": RB.active_years(db), "current": RB.current_year(db)}


@router.get("/report-book/{sheet}", dependencies=[Depends(_need(*VIEW))])
def get_report_book(sheet: str, db: Session = Depends(get_db)):
    """附件版型與逐格資料；2026 年起的值於抄表、帳單等存檔後寫入資料庫，這裡不重新計算分攤。"""
    try:
        return RB.build(db, RB.check_sheet(sheet))
    except ValueError as e:
        raise HTTPException(404, str(e))


class ReportCellIn(BaseModel):
    cell: str = Field(..., pattern=r"^[A-Z]{1,2}[1-9]\d{0,2}$")
    value: float | str | None = None


@router.put("/report-book/{sheet}/cell")
def put_report_cell(sheet: str, body: ReportCellIn, db: Session = Depends(get_db),
                    user: User = Depends(_need("utility_bill_entry", "utility_admin"))):
    """手動輸入沒有 Portal 來源的格（2026 年起；計費期間、備註等）；已月結的月份不可改。"""
    if isinstance(body.value, str) and len(body.value) > 200:
        raise HTTPException(422, "文字不可超過 200 字")
    try:
        period = RB.save_manual(db, RB.check_sheet(sheet), body.cell, body.value, _uname(user))
        _guard_open(db, period)
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    db.commit()
    return RB.build(db, sheet)


@router.get("/report-book/{sheet}/export", dependencies=[Depends(_need(*VIEW))])
def export_report_book(sheet: str, db: Session = Depends(get_db)):
    from urllib.parse import quote
    try:
        content = RB.export_xlsx(db, RB.check_sheet(sheet))
    except ValueError as e:
        raise HTTPException(404, str(e))
    filename = f"{RB.sheet_title(sheet).strip()}.xlsx"
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})
