"""utility tenant prices：專櫃單價版本表（utl4，2026-11-30）

建表並把既有專櫃電錶上的單價寫成 2000-01 起的第一個版本（不改電錶欄位、不動讀數）。可重複執行。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl4"
down_revision: Union[str, None] = "utl3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    if "utility_tenant_prices" not in tables:
        op.create_table(
            "utility_tenant_prices",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("tenant_code", sa.String(40), nullable=False, index=True),
            sa.Column("effective_from", sa.String(7), nullable=False),
            sa.Column("price_summer", sa.Numeric(10, 4), nullable=True),
            sa.Column("price_nonsummer", sa.Numeric(10, 4), nullable=True),
            sa.Column("water_price", sa.Numeric(10, 4), nullable=True),
            sa.Column("updated_by", sa.String(120), nullable=True),
            sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        )
    if "utility_meters" not in tables:
        return
    rows = bind.execute(sa.text(
        "SELECT tenant_code, kind, price_summer, price_nonsummer FROM utility_meters "
        "WHERE tenant_code IS NOT NULL ORDER BY route_seq, code")).fetchall()
    seed: dict[str, dict] = {}
    for tc, kind, ps, pn in rows:
        d = seed.setdefault(tc, {"s": None, "n": None, "w": None})
        if kind == "tenant_water" and d["w"] is None:
            d["w"] = ps
        if kind == "tenant_power" and d["s"] is None:
            d["s"], d["n"] = ps, pn
    for tc, d in seed.items():
        exists = bind.execute(sa.text("SELECT 1 FROM utility_tenant_prices WHERE tenant_code = :c LIMIT 1"),
                              {"c": tc}).first()
        if exists is None and (d["s"] is not None or d["w"] is not None):
            bind.execute(sa.text(
                "INSERT INTO utility_tenant_prices (tenant_code, effective_from, price_summer, price_nonsummer, water_price, updated_by) "
                "VALUES (:c, '2000-01', :s, :n, :w, 'migration utl4')"),
                {"c": tc, "s": d["s"], "n": d["n"], "w": d["w"]})


def downgrade() -> None:
    if "utility_tenant_prices" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("utility_tenant_prices")
