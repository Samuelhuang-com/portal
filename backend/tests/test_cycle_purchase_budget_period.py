# -*- coding: utf-8 -*-
"""
週期採購 — 預算期別（2026-12-31）

period_label＝預算期別（本月起往後 3 個月可選）；請購單開單當月有效
（開單月份取自請購單號 PR-YYYY-MM-NNN）。DB 用記憶體 SQLite（純規則判斷）。
"""
from __future__ import annotations

from datetime import date

import pytest

from app.models.cycle_purchase_request import CyclePurchaseRequest, CyclePurchaseRequestItem
from app.models.cycle_purchase_summary import CyclePurchaseSummary
from app.models.cycle_purchase_company import CyclePurchaseCompany
from app.services import cycle_purchase_request_service as svc
from app.services import cycle_purchase_summary_service as summary_svc
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.cycle_purchase_database import CyclePurchaseBase
from app.models.cycle_purchase_cycle import CyclePurchaseCycle
from app.models.cycle_purchase_item import CyclePurchaseItem, CyclePurchaseItemMapping
from app.models.cycle_purchase_reference import CyclePurchaseDepartment
import app.models.cycle_purchase_vendor      # noqa: F401  （建表需要）
import app.models.cycle_purchase_category    # noqa: F401
import app.models.cycle_purchase_po          # noqa: F401
import app.models.cycle_purchase_receiving   # noqa: F401
import app.models.cycle_purchase_payment     # noqa: F401
import app.models.cycle_purchase_audit       # noqa: F401


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    CyclePurchaseBase.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _last_month() -> str:
    t = date.today()
    y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    return f"{y:04d}-{m:02d}"


@pytest.fixture()
def world(db):
    if not db.get(CyclePurchaseCompany, "HO"):
        db.add(CyclePurchaseCompany(code="HO", name="智選"))
        db.flush()
    dept = CyclePurchaseDepartment(company="智選", company_code="HO", dept_code="D1", dept_name="工務部", is_active=True)
    db.add(dept)
    db.flush()
    item = CyclePurchaseItem(company_code="HO", item_code="A001", item_name="品項A001", category="文具", is_active=True)
    db.add(item)
    db.flush()
    db.add(CyclePurchaseItemMapping(item_id=item.id, company="智選", company_code="HO",
                                    department_id=dept.id, original_unit_price=Decimal("10")))
    cycle = CyclePurchaseCycle(cycle_code="C1", cycle_name="週期C1", frequency="monthly",
                               applicable_categories="文具", status="active")
    db.add(cycle)
    db.flush()
    return dept, item, cycle


def _fill_and_close(db, req, item, qty=2):
    db.add(CyclePurchaseRequestItem(
        request_id=req.id, item_id=item.id, item_code=item.item_code,
        item_name=item.item_name, request_qty=qty, unit_price=10, subtotal=10 * qty,
    ))
    req.is_closed = True
    db.flush()


def test_allowed_periods_are_current_plus_three():
    labels = svc.allowed_period_labels()
    assert len(labels) == 4 and labels[0] == svc._current_period_label()
    assert labels == sorted(labels)


def test_generate_creates_one_request_per_period_and_is_idempotent(db, world):
    dept, _item_, cycle = world
    two = svc.allowed_period_labels()[1:3]
    created, _ = svc.generate_requests_for_period(db, cycle.id, None, two)
    assert sorted(r.period_label for r in created) == two
    assert {svc.open_month_of(r) for r in created} == {svc._current_period_label()}
    again, _ = svc.generate_requests_for_period(db, cycle.id, None, two)
    assert {r.id for r in again} == {r.id for r in created}
    assert db.query(CyclePurchaseRequest).count() == 2


def test_past_and_too_far_periods_rejected(db, world):
    _d, _i, cycle = world
    for bad in (_last_month(), "2099-01"):
        with pytest.raises(svc.RequestServiceError):
            svc.generate_requests_for_period(db, cycle.id, None, [bad])


def test_future_period_opened_last_month_is_expired(db, world):
    dept, item, cycle = world
    future = svc.allowed_period_labels()[2]
    created, _ = svc.generate_requests_for_period(db, cycle.id, None, [future])
    req = created[0]
    req.request_no = f"PR-{_last_month()}-001"
    db.flush()
    assert [r.id for r in svc.auto_close_expired_requests(db)] == [req.id]
    _fill_and_close(db, req, item)
    with pytest.raises(summary_svc.SummaryServiceError, match="開單月份已過"):
        summary_svc.generate_summary_from_requests(db, [req.id])
    # 逾期且沒彙整的單不算「已有」，可以重新開單
    again, _ = svc.generate_requests_for_period(db, cycle.id, None, [future])
    assert again[0].id != req.id


def test_open_future_period_is_not_auto_closed_this_month(db, world):
    _d, _i, cycle = world
    svc.generate_requests_for_period(db, cycle.id, None, [svc.allowed_period_labels()[3]])
    assert svc.auto_close_expired_requests(db) == []


def test_each_period_summarizes_separately(db, world):
    _d, item, cycle = world
    two = svc.allowed_period_labels()[:2]
    created, _ = svc.generate_requests_for_period(db, cycle.id, None, two)
    for r in created:
        _fill_and_close(db, r, item)
    with pytest.raises(summary_svc.SummaryServiceError, match="不一致"):
        summary_svc.generate_summary_from_requests(db, [r.id for r in created])
    for r in created:
        rows = summary_svc.generate_summary_from_requests(db, [r.id])
        assert [x.period_label for x in rows] == [r.period_label]
        assert rows[0].is_overdue is False


def test_pushed_period_cannot_be_opened_or_summarized_again(db, world):
    dept, item, cycle = world
    future = svc.allowed_period_labels()[1]
    created, _ = svc.generate_requests_for_period(db, cycle.id, None, [future])
    _fill_and_close(db, created[0], item)
    rows = summary_svc.generate_summary_from_requests(db, [created[0].id])
    rows[0].ragic_pushed = True
    db.flush()
    payload = type("P", (), {"cycle_id": cycle.id, "department_id": dept.id,
                             "cost_center_id": None, "period_label": future})
    with pytest.raises(svc.RequestServiceError, match="只拋一次"):
        svc.create_request(db, payload)
    # 其他預算期別不受影響
    payload.period_label = svc.allowed_period_labels()[2]
    assert svc.create_request(db, payload).period_label == payload.period_label


def test_stale_unpushed_summary_blocks_new_summary(db, world):
    _d, item, cycle = world
    future = svc.allowed_period_labels()[1]
    old, _ = svc.generate_requests_for_period(db, cycle.id, None, [future])
    _fill_and_close(db, old[0], item)
    rows = summary_svc.generate_summary_from_requests(db, [old[0].id])
    old[0].request_no = f"PR-{_last_month()}-001"
    db.flush()
    assert summary_svc._rows_overdue(db, rows) is True
    new, _ = svc.generate_requests_for_period(db, cycle.id, None, [future])
    # 已彙整的舊單仍算「已有」，要手動新增
    assert new[0].id == old[0].id
    payload = type("P", (), {"cycle_id": cycle.id, "department_id": old[0].department_id,
                             "cost_center_id": None, "period_label": future})
    extra = svc.create_request(db, payload)
    _fill_and_close(db, extra, item)
    with pytest.raises(summary_svc.SummaryServiceError, match="退回"):
        summary_svc.generate_summary_from_requests(db, [extra.id])
    assert db.query(CyclePurchaseSummary).one().demand_qty == 2


def test_push_sends_budget_period_to_each_form():
    from app.services.cycle_purchase_ragic_push import build_payload
    for code, field_id in (("LQ", "1024117"), ("OU", "1024115"), ("HO", "1024116")):
        payload = build_payload({"company_code": code, "period_label": "2027-02", "lines": []})
        assert payload[field_id] == "2027-02"


def test_months_ahead_is_set_per_cycle_and_defaults_to_three(db, world):
    from app.schemas.cycle_purchase_cycle import CycleCreate, CycleOut, CycleUpdate
    from app.services import cycle_purchase_service as cp_svc
    _d, _i, cycle = world
    assert cycle.budget_months_ahead == 3

    cp_svc.update_cycle(db, cycle.id, CycleUpdate(budget_months_ahead=5))
    db.commit()
    db.expire_all()
    assert CycleOut.model_validate(cycle).budget_months_ahead == 5
    far = svc.allowed_period_labels(5)[5]
    created, _ = svc.generate_requests_for_period(db, cycle.id, None, [far])
    assert [r.period_label for r in created] == [far]

    cp_svc.update_cycle(db, cycle.id, CycleUpdate(budget_months_ahead=0))
    with pytest.raises(svc.RequestServiceError):
        svc.generate_requests_for_period(db, cycle.id, None, [svc.allowed_period_labels(1)[1]])

    other = cp_svc.create_cycle(db, CycleCreate(cycle_code="C2", cycle_name="C2", frequency="monthly"))
    assert other.budget_months_ahead == 3
