"""
抄表工作台：空白抄表日可存檔、期別不符要擋下、上年 12 月年份修正（2026-12-28）。
使用獨立的 SQLite 記憶體資料庫。
"""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import utility as M
from app.services import utility_matrix_service as MX
from scripts import utility_fix_prev_dec_sessions as FIX


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine, tables=[t for n, t in Base.metadata.tables.items() if n.startswith("utility_")])
    s = sessionmaker(bind=engine, autoflush=False)()
    s.add(M.UtilityMeter(code="T-E:1-01:MGL", name="1-01 MGL", kind="tenant_power", route="tenant", side="mall",
                         tenant_code="1-01", route_seq=1))
    s.commit()
    yield s
    s.close()


def _save(db, rows, deletes=()):
    stat = MX.save_matrix(db, "2026-12", "tenant_power", rows, [], list(deletes), "tester")
    db.commit()
    return stat


def _dates(db):
    return [r["date"] for r in MX.get_matrix(db, "2026-12", "tenant_power")["rows"]]


def test_blank_date_is_kept_then_fillable_and_deletable(db):
    assert _save(db, [{"date": "2026-12-25", "keep": True, "cells": {}}])["blank"] == 1
    m = MX.get_matrix(db, "2026-12", "tenant_power")
    assert [r["date"] for r in m["rows"]] == ["2026-12-25"]
    assert m["last_date"] is None
    assert not any(s["done"] for s in m["suggested"])
    mid = str(db.query(M.UtilityMeter).one().id)
    assert _save(db, [{"date": "2026-12-25", "cells": {mid: {"face": 10}}}])["set"] == 1
    assert _dates(db) == ["2026-12-25"]
    _save(db, [], deletes=["2026-12-25"])
    assert _dates(db) == []


def test_empty_row_without_keep_is_not_kept(db):
    _save(db, [{"date": "2026-12-25", "cells": {}}])
    assert _dates(db) == []


def test_wrong_period_is_rejected_and_fix_script_repairs_it(db):
    bad = M.UtilitySession(task_type="tenant_power", read_date=date(2026, 12, 25), period="2025-12")
    db.add(bad)
    db.flush()
    mid = db.query(M.UtilityMeter).one().id
    db.add(M.UtilityReading(session_id=bad.id, meter_id=mid, face_value=80000, cumulative_value=80000))
    db.commit()
    row = [{"date": "2026-12-25", "cells": {str(mid): {"face": 12345}}}]
    with pytest.raises(ValueError):
        _save(db, row)
    db.rollback()
    # 模擬舊程式已覆蓋原值
    rd = db.query(M.UtilityReading).one()
    MX.S.audit(db, "reading", rd.id, "face_value", 80000.0, 12345.0, None, "tester")
    rd.face_value = 12345
    db.commit()
    db.query(M.UtilityAuditLog).update({"at": FIX.OVERWRITE_SINCE})
    assert FIX.run(db) == 1
    db.commit()
    assert db.query(M.UtilitySession).one().read_date == date(2025, 12, 25)
    assert float(db.query(M.UtilityReading).one().face_value) == 80000
    assert _save(db, row)["set"] == 1
    assert _dates(db) == ["2026-12-25"]
