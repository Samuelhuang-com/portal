"""
變更專櫃代碼（2026-12-10）：允許已月結專櫃改代碼；電錶代碼、收費群組、名稱版本一併更新；新代碼重複則拒絕。
直接呼叫 router 函式（不經 HTTP），使用獨立的 SQLite 記憶體資料庫。
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.utility import (
    UtilityAuditLog, UtilityClose, UtilityMeter, UtilityTenantName, UtilityTenantPrice, UtilityTenantWaterPrice,
)
from app.routers import utility as R


class _User:
    email = "tester@example.com"
    full_name = None


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine, tables=[
        UtilityMeter.__table__, UtilityClose.__table__, UtilityAuditLog.__table__,
        UtilityTenantName.__table__, UtilityTenantPrice.__table__, UtilityTenantWaterPrice.__table__,
    ])
    session = sessionmaker(bind=engine)()
    session.add(UtilityMeter(code="T-E:3-06:MGL", name="3-06 MGL", kind="tenant_power", route="tenant", side="mall",
                             tenant_code="3-06", brand_name="X", billing_group="3-06", route_seq=1,
                             active_from="2026-01", active_to=None))
    session.add(UtilityMeter(code="TW:3-06", name="3-06 水", kind="tenant_water", route="tenant", side="mall",
                             tenant_code="3-06", brand_name="X", billing_group="3-06", route_seq=2,
                             active_from="2026-01", active_to=None))
    session.add(UtilityTenantName(tenant_code="3-06", effective_from="2026-01", brand_name="X"))
    session.add(UtilityTenantPrice(tenant_code="3-06", effective_from="2026-01", price_summer=7.0, price_nonsummer=6.0))
    session.add(UtilityClose(period="2026-09", status="closed"))   # 已月結也允許改代碼
    session.commit()
    yield session
    session.close()


def test_rename_updates_meters_names_and_prices_even_when_closed(db):
    res = R.rename_tenant_code("3-06", R.TenantCodeIn(new_code="3-07"), db, _User())
    assert res["tenant_code"] == "3-07" and res["meters"] == 2
    codes = sorted(m.code for m in db.query(UtilityMeter).all())
    assert codes == ["T-E:3-07:MGL", "TW:3-07"]
    assert all(m.tenant_code == "3-07" and m.billing_group == "3-07" for m in db.query(UtilityMeter).all())
    assert db.query(UtilityTenantName).filter(UtilityTenantName.tenant_code == "3-07").count() == 1
    assert db.query(UtilityTenantPrice).filter(UtilityTenantPrice.tenant_code == "3-07").count() == 1
    assert db.query(UtilityTenantName).filter(UtilityTenantName.tenant_code == "3-06").count() == 0


def test_rename_refuses_existing_code(db):
    db.add(UtilityMeter(code="T-E:3-07:MGL", name="other", kind="tenant_power", route="tenant", side="mall",
                        tenant_code="3-07", brand_name="Y", billing_group="3-07", route_seq=9,
                        active_from="2026-01", active_to=None))
    db.commit()
    with pytest.raises(HTTPException) as e:
        R.rename_tenant_code("3-06", R.TenantCodeIn(new_code="3-07"), db, _User())
    assert e.value.status_code == 422
    assert db.query(UtilityMeter).filter(UtilityMeter.tenant_code == "3-06").count() == 2   # 未改動


def test_rename_does_not_touch_similar_tenant_code_segment(db):
    db.add(UtilityMeter(code="T-E:3-06A:MGL", name="3-06A", kind="tenant_power", route="tenant", side="mall",
                        tenant_code="3-06A", brand_name="Z", billing_group="3-06A", route_seq=3,
                        active_from="2026-01", active_to=None))
    db.commit()
    R.rename_tenant_code("3-06", R.TenantCodeIn(new_code="3-07"), db, _User())
    assert db.query(UtilityMeter).filter(UtilityMeter.code == "T-E:3-06A:MGL").count() == 1   # 別的專櫃不受影響
