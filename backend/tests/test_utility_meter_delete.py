"""
刪除電錶（2026-12-08）：已月結月份有讀數者不可刪除（保留結帳後歷史）；未結帳讀數隨電錶刪除並寫稽核。
直接呼叫 router 函式（不經 HTTP），使用獨立的 SQLite 記憶體資料庫。
"""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.utility import UtilityAuditLog, UtilityClose, UtilityMeter, UtilityReading, UtilitySession
from app.routers import utility as R
from app.services import utility_service as S


class _User:
    email = "tester@example.com"
    full_name = None


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine, tables=[
        UtilityMeter.__table__, UtilitySession.__table__, UtilityReading.__table__,
        UtilityClose.__table__, UtilityAuditLog.__table__,
    ])
    session = sessionmaker(bind=engine)()
    session.add(UtilityMeter(code="M1", name="M1", kind="tenant_power", route="tenant", side="mall",
                             tenant_code="3-06", brand_name="X", billing_group="3-06", route_seq=1,
                             max_reading=99999, active_from="2026-01", active_to=None))
    session.commit()
    yield session
    session.close()


def _put(db, mt, d: date, face):
    s = db.query(UtilitySession).filter(UtilitySession.read_date == d).first()
    if s is None:
        s = UtilitySession(task_type="tenant_power", read_date=d, period=d.strftime("%Y-%m"),
                           is_month_end=False, status="submitted")
        db.add(s)
        db.flush()
    S.apply_reading(db, mt, s, face, params={"thr_daily_ratio": 3.0})
    db.flush()


def test_cannot_delete_meter_with_closed_period_readings(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 9, 25), 1000)
    db.add(UtilityClose(period="2026-09", status="closed"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        R.delete_tenant_meter("3-06", mt.id, db, _User())
    assert e.value.status_code == 422
    assert db.query(UtilityMeter).count() == 1          # 電錶與歷史讀數保留


def test_delete_open_period_meter_removes_readings_and_logs(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 10, 25), 1000)
    db.add(UtilityClose(period="2026-09", status="closed"))
    db.commit()
    res = R.delete_tenant_meter("3-06", mt.id, db, _User())
    assert res["deleted_readings"] == 1
    assert db.query(UtilityMeter).count() == 0
    assert db.query(UtilityReading).count() == 0
    assert db.query(UtilityAuditLog).filter(UtilityAuditLog.entity == "meter").count() == 1
