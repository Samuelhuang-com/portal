"""
合約月結：依合約項目與當月實際數量算出金額與各公司分攤，並產生／撤銷請款。

規則
- 類別「用量」：金額＝當月數量 × 單價。其他類別：帶合約項目金額（可改）。
- 分攤：項目分攤優先；沒設定用合約的「比例」分攤；未滿 100% 的部分列為未指定。
- 請款：每家公司「應付」「應收（負數）」各一筆，金額含稅。
- 已產生請款的月份鎖定；撤銷（僅限全部待審核）後才能重算。
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ContractNotFound, InvalidInputData
from app.core.time import twnow
from app.models.contract import (
    Contract, ContractClaim, ContractCostAllocation, ContractItem, ContractSettlement,
)

USAGE = "用量"
NOT_DEFAULT = ("年費", "一次性")   # 不是每月都有，預設不勾
CENT = Decimal("0.01")


def _d(v) -> Decimal:
    return Decimal(str(v if v is not None else 0))


def _round(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def _split(amount: Decimal, allocations: List[dict]) -> List[Dict[str, Any]]:
    """把金額依百分比拆給各公司；尾差歸最後一份，加總一定等於原金額。company 為 None ＝未指定。"""
    parts = [(a["company_name"], _d(a["value"])) for a in allocations]
    rest = Decimal("100") - sum((p for _, p in parts), Decimal("0"))
    if rest > CENT:
        parts.append((None, rest))
    result, used = [], Decimal("0")
    for i, (company, pct) in enumerate(parts):
        share = amount - used if i == len(parts) - 1 else _round(amount * pct / Decimal("100"))
        used += share
        result.append({"company_name": company, "percent": float(pct), "amount": float(share)})
    return result


def _contract(db: Session, contract_id: str) -> Contract:
    contract = db.query(Contract).filter(Contract.contract_id == contract_id).first()
    if not contract:
        raise ContractNotFound(contract_id)
    return contract


def _saved(db: Session, contract_id: str, period: str, lock: bool = False) -> Optional[ContractSettlement]:
    q = db.query(ContractSettlement).filter(
        ContractSettlement.contract_id == contract_id, ContractSettlement.period == period
    )
    if lock:
        q = q.with_for_update()
    return q.first()


def _claims(db: Session, row: Optional[ContractSettlement]) -> List[ContractClaim]:
    if not row or not row.claim_ids:
        return []
    return (
        db.query(ContractClaim)
        .filter(ContractClaim.id.in_(row.claim_ids), ContractClaim.contract_id == row.contract_id)
        .order_by(ContractClaim.id)
        .all()
    )


def build_lines(db: Session, contract_id: str, inputs: Dict[int, dict]) -> List[dict]:
    """依目前的合約項目與使用者輸入（item_id → included／quantity／amount_tax_excluded）計算明細"""
    items = (
        db.query(ContractItem)
        .filter(ContractItem.contract_id == contract_id)
        .order_by(ContractItem.item_seq, ContractItem.id)
        .all()
    )
    contract_allocs = [
        {"company_name": a.company_name, "value": float(a.value)}
        for a in db.query(ContractCostAllocation)
        .filter(
            ContractCostAllocation.contract_id == contract_id,
            ContractCostAllocation.allocation_type == "percentage",
        )
        .order_by(ContractCostAllocation.id)
        .all()
    ]

    lines = []
    for item in items:
        given = inputs.get(item.id, {})
        is_usage = item.item_category == USAGE
        included = given.get("included", item.item_category not in NOT_DEFAULT)
        rate = _d(item.tax_rate)
        price = item.unit_price_tax_excluded
        quantity, excluded, total, problem = None, None, None, None

        if is_usage:
            quantity = given.get("quantity")
            if price is None:
                problem = "合約項目未填單價"
            elif quantity is None:
                problem = "未填數量"
            else:
                excluded = _round(_d(quantity) * _d(price))
                total = _round(excluded * (1 + rate / 100))
        else:
            typed = given.get("amount_tax_excluded")
            own = _d(item.amount_tax_excluded)
            if typed is None or _d(typed) == own:
                excluded = own
                # 沿用項目的含稅金額；沒填含稅時依稅率算
                total = _d(item.amount_tax_included)
                if total == 0 and own != 0:
                    total = _round(own * (1 + rate / 100))
                elif own == 0 and total != 0:
                    excluded = _round(total / (1 + rate / 100))
            else:
                excluded = _round(_d(typed))
                total = _round(excluded * (1 + rate / 100))

        allocations = item.allocations or contract_allocs
        lines.append({
            "item_id": item.id,
            "item_name": item.item_name,
            "item_category": item.item_category,
            "is_usage": is_usage,
            "unit": item.unit,
            "unit_price_tax_excluded": float(price) if price is not None else None,
            "tax_rate": float(rate),
            "included": bool(included),
            "quantity": float(quantity) if quantity is not None else None,
            "amount_tax_excluded": float(excluded) if excluded is not None else None,
            "amount_tax_included": float(total) if total is not None else None,
            "shares": _split(total, allocations) if total is not None else [],
            "problem": problem,
        })
    return lines


def summarize(lines: List[dict]) -> List[dict]:
    """各公司的應付（正）與應收（負）含稅合計"""
    totals: Dict[Optional[str], Dict[str, Decimal]] = {}
    for line in lines:
        if not line["included"]:
            continue
        for share in line["shares"]:
            t = totals.setdefault(share["company_name"], {"payable": Decimal("0"), "receivable": Decimal("0")})
            amount = _d(share["amount"])
            t["payable" if amount > 0 else "receivable"] += amount
    return [
        {"company_name": name, "payable": float(t["payable"]), "receivable": float(t["receivable"])}
        for name, t in totals.items()
    ]


def _inputs_from(lines: List[dict]) -> Dict[int, dict]:
    return {
        l["item_id"]: {
            "included": l["included"],
            "quantity": l["quantity"],
            # 固定項目沿用當時金額；用量項目由數量重算
            "amount_tax_excluded": None if l["is_usage"] else l["amount_tax_excluded"],
        }
        for l in lines
    }


def _response(db: Session, period: str, lines: List[dict], row: Optional[ContractSettlement]) -> dict:
    claims = _claims(db, row)
    return {
        "period": period,
        "saved": row is not None,
        "locked": bool(claims),
        "lines": lines,
        "summary": summarize(lines),
        "claims": [
            {
                "id": c.id, "status": c.status, "amount": float(c.amount),
                "cost_company": c.cost_company, "remarks": c.remarks,
            }
            for c in claims
        ],
    }


def get_settlement(db: Session, contract_id: str, period: str) -> dict:
    _contract(db, contract_id)
    row = _saved(db, contract_id, period)
    if row and _claims(db, row):
        return _response(db, period, row.lines, row)     # 已請款：看快照
    inputs = _inputs_from(row.lines) if row else {}
    return _response(db, period, build_lines(db, contract_id, inputs), row)


def preview(db: Session, contract_id: str, period: str, inputs: Dict[int, dict]) -> dict:
    _contract(db, contract_id)
    return _response(db, period, build_lines(db, contract_id, inputs), _saved(db, contract_id, period))


def _write(db: Session, contract_id: str, period: str, inputs: Dict[int, dict], user: str) -> ContractSettlement:
    row = _saved(db, contract_id, period, lock=True)
    if _claims(db, row):
        raise InvalidInputData("period", f"{period} 已產生請款，請先撤銷才能修改")
    if row is None:
        row = ContractSettlement(contract_id=contract_id, period=period, claim_ids=[])
        db.add(row)
    row.lines = build_lines(db, contract_id, inputs)
    row.claim_ids = []
    row.created_by = user
    row.updated_at = twnow()
    return row


def save(db: Session, contract_id: str, period: str, inputs: Dict[int, dict], user: str) -> dict:
    _contract(db, contract_id)
    row = _write(db, contract_id, period, inputs, user)
    db.commit()
    return _response(db, period, row.lines, row)


def create_claims(
    db: Session, contract_id: str, period: str, inputs: Dict[int, dict], claim_date: str, user: str
) -> dict:
    """儲存月結並產生請款（同一個交易）"""
    _contract(db, contract_id)
    row = _write(db, contract_id, period, inputs, user)
    bad = [f"{l['item_name']}（{l['problem']}）" for l in row.lines if l["included"] and l["problem"]]
    if bad:
        db.rollback()
        raise InvalidInputData("lines", "無法產生請款：" + "、".join(bad))

    claims = []
    now = twnow()
    for s in summarize(row.lines):
        for kind, label in (("payable", "應付"), ("receivable", "應收")):
            if not s[kind]:
                continue
            note = f"月結 {period} {label}" + ("" if s["company_name"] else "（未指定分攤）")
            claim = ContractClaim(
                contract_id=contract_id, claim_type="請款", claim_date=claim_date,
                amount=s[kind], status="待審核", cost_company=s["company_name"],
                remarks=note, created_at=now, updated_at=now,
            )
            db.add(claim)
            claims.append(claim)
    if not claims:
        db.rollback()
        raise InvalidInputData("lines", "沒有可請款的金額")
    db.flush()
    row.claim_ids = [c.id for c in claims]
    db.commit()
    return _response(db, period, row.lines, row)


def revoke_claims(db: Session, contract_id: str, period: str) -> dict:
    """撤銷本次月結產生的請款；只要有一筆不是待審核就不動"""
    _contract(db, contract_id)
    row = _saved(db, contract_id, period, lock=True)
    claims = _claims(db, row)
    if not claims:
        raise InvalidInputData("period", f"{period} 沒有可撤銷的請款")
    done = [f"#{c.id}（{c.status}）" for c in claims if c.status != "待審核"]
    if done:
        raise InvalidInputData("period", "已審核的請款不能撤銷：" + "、".join(done))
    for c in claims:
        db.delete(c)
    row.claim_ids = []
    db.commit()
    return get_settlement(db, contract_id, period)
