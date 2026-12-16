"""
錶頭歸零換算（2026-12-08）：設定錶頭最大值後，面值變小自動視為跨輪；跨輪後的後續讀數累計不可斷鏈。
直接呼叫 service（不經 HTTP），使用獨立的 SQLite 記憶體資料庫。
"""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.utility import UtilityAuditLog, UtilityMeter, UtilityReading, UtilitySession
from app.services import utility_service as S


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine, tables=[
        UtilityMeter.__table__, UtilitySession.__table__, UtilityReading.__table__, UtilityAuditLog.__table__,
    ])
    session = sessionmaker(bind=engine)()
    session.add(UtilityMeter(code="M1", name="M1", kind="tenant_power", route="tenant", side="mall",
                             tenant_code="3-06", brand_name="X", billing_group="3-06", route_seq=1,
                             max_reading=99999, active_from="2026-01", active_to=None))
    session.commit()
    yield session
    session.close()


def _sess(db, d: date) -> UtilitySession:
    s = db.query(UtilitySession).filter(UtilitySession.read_date == d).first()
    if s is None:
        s = UtilitySession(task_type="tenant_power", read_date=d, period=d.strftime("%Y-%m"),
                           is_month_end=False, status="submitted")
        db.add(s)
        db.flush()
    return s


def _cum(db, meter_id: int, d: date):
    rd = (db.query(UtilityReading).join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
          .filter(UtilityReading.meter_id == meter_id, UtilitySession.read_date == d).one())
    return float(rd.cumulative_value)


def _put(db, mt, d: date, face, rollover=False):
    S.apply_reading(db, mt, _sess(db, d), face, rollover=rollover, params={"thr_daily_ratio": 3.0})
    db.flush()


def test_auto_wrap_without_checkbox_keeps_chain(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 10, 1), 99990)
    _put(db, mt, date(2026, 10, 5), 5)          # 面值變小 → 自動視為跨輪（未勾選）
    _put(db, mt, date(2026, 10, 10), 40)        # 跨輪後的下一筆不可回到原始面值
    assert _cum(db, mt.id, date(2026, 10, 1)) == 99990
    assert _cum(db, mt.id, date(2026, 10, 5)) == 100005   # 99990 + (100000-99990) + 5
    assert _cum(db, mt.id, date(2026, 10, 10)) == 100040


def test_editing_earlier_reading_reflows_later_readings(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 10, 1), 99990)
    _put(db, mt, date(2026, 10, 5), 5)
    _put(db, mt, date(2026, 10, 10), 40)
    _put(db, mt, date(2026, 10, 1), 99900)      # 修正第一筆，後面要跟著重算
    assert _cum(db, mt.id, date(2026, 10, 5)) == 99900 + (100000 - 99900) + 5
    assert _cum(db, mt.id, date(2026, 10, 10)) == _cum(db, mt.id, date(2026, 10, 5)) + 35


def test_no_negative_usage_after_wrap(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 10, 1), 99990)
    _put(db, mt, date(2026, 10, 5), 33589)      # 面值變小，應換算為正用量
    rd = db.query(UtilityReading).join(UtilitySession).filter(UtilitySession.read_date == date(2026, 10, 5)).one()
    assert rd.status != "error"
    assert _cum(db, mt.id, date(2026, 10, 5)) - _cum(db, mt.id, date(2026, 10, 1)) > 0

def test_decimal_max_wraps_by_one_decimal_step(db):
    mt = db.query(UtilityMeter).one()
    mt.max_reading = 99999.9                      # 錶頭最大值為一位小數：歸零後下一刻度是 0.1，不是 1
    db.flush()
    _put(db, mt, date(2026, 10, 1), 99990.5)
    _put(db, mt, date(2026, 10, 5), 5.3)          # 面值變小 → 跨輪
    _put(db, mt, date(2026, 10, 10), 40.2)
    assert _cum(db, mt.id, date(2026, 10, 5)) == pytest.approx(100005.3)   # 99990.5 + (99999.9+0.1-99990.5) + 5.3 = 100005.3
    assert _cum(db, mt.id, date(2026, 10, 10)) == pytest.approx(100040.2)


def _rd(db, meter_id: int, d: date):
    return (db.query(UtilityReading).join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
            .filter(UtilityReading.meter_id == meter_id, UtilitySession.read_date == d).one())


def test_valid_wrap_99999_to_12_keeps_step_one(db):
    # 2026-12-16：有效換算維持不變（99999 → 00012，刻度 1）
    mt = db.query(UtilityMeter).one()
    mt.max_reading = 99999
    db.flush()
    _put(db, mt, date(2026, 11, 1), 99999)
    _put(db, mt, date(2026, 11, 5), 12)
    assert _cum(db, mt.id, date(2026, 11, 5)) == 100012
    assert "R10" not in (_rd(db, mt.id, date(2026, 11, 5)).warn_codes or "")


def test_increase_without_rollover_is_plain_difference(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 11, 1), 100)
    _put(db, mt, date(2026, 11, 5), 150)
    assert _cum(db, mt.id, date(2026, 11, 5)) == 150
    assert "R10" not in (_rd(db, mt.id, date(2026, 11, 5)).warn_codes or "")


def test_previous_face_above_max_skips_wrap_and_raises_r10(db):
    # 2026-12-16：上期面值 202731 超過最大值 99999 → 不套用換算，改一般差額並標 R10
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 12, 25), 202731)
    _put(db, mt, date(2027, 1, 25), 108146)
    assert _cum(db, mt.id, date(2027, 1, 25)) == 108146   # 202731 + (108146 - 202731)
    rd = _rd(db, mt.id, date(2027, 1, 25))
    assert "R10" in (rd.warn_codes or "")
    assert "R03" in (rd.warn_codes or "")                 # 一般差額為負 → 既有 R03 錯誤規則照常觸發
    assert rd.status == "error"


def test_zero_to_zero_usage_is_zero(db):
    mt = db.query(UtilityMeter).one()
    _put(db, mt, date(2026, 12, 25), 0)
    _put(db, mt, date(2027, 1, 25), 0)
    assert _cum(db, mt.id, date(2027, 1, 25)) - _cum(db, mt.id, date(2026, 12, 25)) == 0
