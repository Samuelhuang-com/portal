"""
商場與飯店水電：專櫃名稱／電錶依生效月份（2026-12-08）

驗證：名稱時間軸、電錶生效月份同步抄表工作台（route_meters）、月結鎖定、已有讀數不可被隱藏。
直接呼叫 router 函式（不經 HTTP），使用獨立的 SQLite 記憶體資料庫。
"""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.utility import UtilityAuditLog, UtilityClose, UtilityMeter, UtilityReading, UtilitySession, UtilityTenantName
from app.routers import utility as R
from app.services import utility_matrix_service as MX
from app.services import utility_service as S


class _User:
    email = "tester@example.com"
    full_name = None


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine, tables=[
        UtilityMeter.__table__, UtilitySession.__table__, UtilityReading.__table__, UtilityClose.__table__,
        UtilityTenantName.__table__, UtilityAuditLog.__table__,
    ])
    session = sessionmaker(bind=engine)()
    # 專櫃 A：2026-01 生效，名稱 A
    session.add(UtilityMeter(code="T-E:3-03:MGL", name="3-03 A MGL", kind="tenant_power", route="tenant", side="mall",
                             tenant_code="3-03", brand_name="A", billing_group="3-03", route_seq=1,
                             active_from="2026-01", active_to=None))
    session.add(UtilityTenantName(tenant_code="3-03", effective_from="2026-01", brand_name="A"))
    session.commit()
    yield session
    session.close()


def _meter(db):
    return db.query(UtilityMeter).filter(UtilityMeter.tenant_code == "3-03").one()


def test_name_timeline_a_then_b(db):
    """A 2026-01 生效，B 2026-06 生效 → 2026-01～05 名稱為 A。"""
    R.put_tenant_name("3-03", R.TenantNameIn(brand_name="B", effective_from="2026-06"), db, _User())
    names = S.tenant_name_map(db, "2026-01")
    assert names["3-03"] == "A"
    assert S.tenant_name_map(db, "2026-05")["3-03"] == "A"
    assert S.tenant_name_map(db, "2026-06")["3-03"] == "B"
    assert S.tenant_name_map(db, "2026-12")["3-03"] == "B"
    assert _meter(db).brand_name == "B"          # 電錶欄位＝最新版本
    hist = R.tenant_history("3-03", db)
    assert [v["effective_from"] for v in hist["name_versions"]] == ["2026-06", "2026-01"]
    assert any(c["entity"] == "tenant_name" for c in hist["changes"])


def test_name_before_first_version_uses_earliest(db):
    names = S.tenant_name_map(db, "2025-07")
    assert names["3-03"] == "A"


def test_name_locked_after_month_close(db):
    db.add(UtilityClose(period="2026-03", status="closed"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        R.put_tenant_name("3-03", R.TenantNameIn(brand_name="X", effective_from="2026-03"), db, _User())
    assert e.value.status_code == 422
    # 月結後的月份仍可設定之後的名稱
    R.put_tenant_name("3-03", R.TenantNameIn(brand_name="C", effective_from="2026-04"), db, _User())
    assert S.tenant_name_map(db, "2026-04")["3-03"] == "C"


def test_meter_effective_month_syncs_to_readings(db):
    """電錶生效月份改為 2026-03：抄表工作台（route_meters）2026-02 不顯示，2026-03 起顯示。"""
    m = _meter(db)
    R.set_tenant_meter_effective("3-03", m.id, R.MeterEffectiveIn(active_from="2026-03"), db, _User())
    assert all(x.id != m.id for x in MX.route_meters(db, "tenant_power", "2026-02"))
    assert any(x.id == m.id for x in MX.route_meters(db, "tenant_power", "2026-03"))


def test_meter_move_blocked_when_closed_or_has_readings(db):
    m = _meter(db)
    db.add(UtilityClose(period="2026-02", status="closed"))
    db.commit()
    with pytest.raises(HTTPException):   # 影響已月結的 2026-02 以前
        R.set_tenant_meter_effective("3-03", m.id, R.MeterEffectiveIn(active_from="2026-03"), db, _User())
    db.query(UtilityClose).delete()
    sess = UtilitySession(period="2026-02", task_type="tenant_power", read_date=date(2026, 2, 25), status="submitted")
    db.add(sess)
    db.flush()
    db.add(UtilityReading(session_id=sess.id, meter_id=m.id, face_value=100, cumulative_value=100, status="ok"))
    db.commit()
    with pytest.raises(HTTPException) as e:   # 2026-02 已有讀數，不可往後移
        R.set_tenant_meter_effective("3-03", m.id, R.MeterEffectiveIn(active_from="2026-04"), db, _User())
    assert e.value.status_code == 422
