"""utility tenant split：專櫃電／專櫃水拆分（utl5，2026-12-01）

1. 建立 utility_tenant_water_prices（水單價＝日期生效）；既有 utility_tenant_prices.water_price 逐版搬入（生效月 → 該月 1 日）。
2. 既有 task_type='tenant' 場次依讀數的電錶種類拆開：
   - 只有電 → task_type 改為 tenant_power
   - 只有水 → task_type 改為 tenant_water
   - 電與水都有 → 原場次留給電（tenant_power），水的讀數搬到同日期的新 tenant_water 場次
可重複執行（已無 task_type='tenant' 的場次時不動）。downgrade 不做：拆分後無法無損還原。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl5"
down_revision: Union[str, None] = "utl4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()

    if "utility_tenant_water_prices" not in tables:
        op.create_table(
            "utility_tenant_water_prices",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("tenant_code", sa.String(40), nullable=False, index=True),
            sa.Column("effective_date", sa.Date, nullable=False),
            sa.Column("water_price", sa.Numeric(10, 4), nullable=True),
            sa.Column("updated_by", sa.String(120), nullable=True),
            sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("tenant_code", "effective_date", name="uq_tenant_water_price_from"),
        )

    if "utility_tenant_prices" in tables:
        rows = bind.execute(sa.text(
            "SELECT tenant_code, effective_from, water_price, updated_by, updated_at "
            "FROM utility_tenant_prices WHERE water_price IS NOT NULL")).fetchall()
        for tc, ef, wp, by, at in rows:
            d = f"{ef}-01"
            if bind.execute(sa.text("SELECT 1 FROM utility_tenant_water_prices WHERE tenant_code = :c AND effective_date = :d"),
                            {"c": tc, "d": d}).first() is None:
                bind.execute(sa.text(
                    "INSERT INTO utility_tenant_water_prices (tenant_code, effective_date, water_price, updated_by, updated_at) "
                    "VALUES (:c, :d, :w, :b, COALESCE(:a, now()))"),
                    {"c": tc, "d": d, "w": wp, "b": by, "a": at})

    if "utility_sessions" not in tables or "utility_readings" not in tables:
        return
    old_sessions = bind.execute(sa.text(
        "SELECT id, read_date FROM utility_sessions WHERE task_type = 'tenant' ORDER BY id")).fetchall()
    for sid, rd in old_sessions:
        kinds = dict(bind.execute(sa.text(
            "SELECT m.kind, COUNT(*) FROM utility_readings r JOIN utility_meters m ON m.id = r.meter_id "
            "WHERE r.session_id = :s GROUP BY m.kind"), {"s": sid}).fetchall())
        has_power = bool(kinds.get("tenant_power"))
        has_water = bool(kinds.get("tenant_water"))
        if has_water and not has_power:          # 只有水：整筆改為 tenant_water
            bind.execute(sa.text("UPDATE utility_sessions SET task_type = 'tenant_water' WHERE id = :s"), {"s": sid})
            continue
        if has_water:                            # 電與水都有：水複製成同日期的新場次，讀數搬過去
            clash = bind.execute(sa.text(
                "SELECT id FROM utility_sessions WHERE task_type = 'tenant_water' AND read_date = :d"), {"d": rd}).first()
            if clash is not None:
                raise RuntimeError(f"utl5 中止：tenant_water 在 {rd} 已有場次，請先人工確認")
            new_id = bind.execute(sa.text(
                "INSERT INTO utility_sessions (period, task_type, read_date, is_month_end, status, submitted_by, "
                "submitted_at, notes, created_at) "
                "SELECT period, 'tenant_water', read_date, is_month_end, status, submitted_by, submitted_at, notes, created_at "
                "FROM utility_sessions WHERE id = :s RETURNING id"), {"s": sid}).scalar()
            bind.execute(sa.text(
                "UPDATE utility_readings SET session_id = :n WHERE session_id = :s AND meter_id IN "
                "(SELECT id FROM utility_meters WHERE kind = 'tenant_water')"), {"n": new_id, "s": sid})
        bind.execute(sa.text("UPDATE utility_sessions SET task_type = 'tenant_power' WHERE id = :s"), {"s": sid})


def downgrade() -> None:
    # 拆分後無法無損還原（場次已分開），僅保留資料表不刪除。
    pass
