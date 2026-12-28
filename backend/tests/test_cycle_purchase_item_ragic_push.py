"""料號主檔 → Ragic 比對規則（純函式，不連 Ragic、不連資料庫）。"""
from app.services import cycle_purchase_item_ragic_push as m


def _item(code, name, **kw):
    return {"item_code": code, "item_name": name, "spec": None, "category": None,
            "maker": None, "price": None, **kw}


def _row(code, name, **kw):
    return {m.F_CODE: code, m.F_NAME: name, **kw}


def test_create_only_sends_non_empty_fields():
    plan = m.build_plan([_item("CH-E1", "燈", price=0, spec=" ")], {})
    assert plan["create"][0]["data"] == {m.F_CODE: "CH-E1", m.F_NAME: "燈"}


def test_existing_row_fills_blank_and_never_overwrites():
    plan = m.build_plan(
        [_item("CH-E1", "燈", spec="15W", price="420.0000", maker="甲")],
        {"1": _row("CH-E1", "燈", **{m.F_SPEC: "", m.F_PRICE: "420", m.F_MAKER: "乙"})},
    )
    assert plan["create"] == []
    assert plan["fill"][0]["data"] == {m.F_SPEC: "15W"}
    assert [d["field"] for d in plan["diff"][0]["fields"]] == ["製造商"]


def test_identical_row_is_untouched():
    plan = m.build_plan([_item("CH-E1", "燈")], {"1": _row("CH-E1", "燈")})
    assert plan["same_count"] == 1 and not plan["create"] and not plan["fill"]


def test_suspected_duplicates_are_not_created():
    ragic = {"1": _row("E1106001", "2M軌道"), "2": _row("X-9", "同名")}
    items = [_item("CH-E1106001", "2M軌道"), _item("CH-E2", "同名"),
             _item("CH-E3", "雙胞胎"), _item("CH-E4", "雙胞胎")]
    plan = m.build_plan(items, ragic)
    assert plan["create"] == [] and len(plan["suspect"]) == 4


def test_second_run_creates_nothing():
    items = [_item("CH-E1", "燈", price="1857.1429")]
    first = m.build_plan(items, {})
    second = m.build_plan(items, {"1": first["create"][0]["data"]})
    assert not second["create"] and not second["fill"] and second["same_count"] == 1
