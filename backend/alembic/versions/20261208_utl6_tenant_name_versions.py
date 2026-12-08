"""utility tenant name versions：專櫃名稱依生效月份（utl6，2026-12-08）

1. 建立 utility_tenant_names（tenant_code、effective_from YYYY-MM、brand_name）。
2. 回填：每個既有專櫃建一筆版本，生效月份＝其電錶最早的生效月份（無生效月份者用 2000-01），名稱＝目前電錶上的名稱。
可重複執行（已有版本的專櫃不再回填）。downgrade 僅刪表。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl6"
down_revision: Union[str, None] = "utl5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    if "utility_tenant_names" not in tables:
        op.create_table(
            "utility_tenant_names",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("tenant_code", sa.String(40), nullable=False, index=True),
            sa.Column("effective_from", sa.String(7), nullable=False),
            sa.Column("brand_name", sa.String(120), nullable=True),
            sa.Column("updated_by", sa.String(120), nullable=True),
            sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("tenant_code", "effective_from", name="uq_tenant_name_from"),
        )
    rows = bind.execute(sa.text(
        "SELECT tenant_code, MIN(COALESCE(active_from, '2000-01')) AS eff, "
        "MAX(brand_name) AS brand FROM utility_meters "
        "WHERE tenant_code IS NOT NULL GROUP BY tenant_code"
    )).fetchall()
    for code, eff, brand in rows:
        exists = bind.execute(sa.text(
            "SELECT 1 FROM utility_tenant_names WHERE tenant_code = :c"), {"c": code}).first()
        if exists is None:
            bind.execute(sa.text(
                "INSERT INTO utility_tenant_names (tenant_code, effective_from, brand_name, updated_by) "
                "VALUES (:c, :e, :b, 'migration utl6')"), {"c": code, "e": eff, "b": brand})


def downgrade() -> None:
    op.drop_table("utility_tenant_names")
