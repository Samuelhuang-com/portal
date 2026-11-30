"""utility tenant master：電錶生效／停用月份（utl3，2026-11-30）

只新增兩個可為空的欄位，不改既有資料；可重複執行。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl3"
down_revision: Union[str, None] = "utl2"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "utility_meters" not in sa.inspect(op.get_bind()).get_table_names():
        return
    cols = _cols("utility_meters")
    if "active_from" not in cols:
        op.add_column("utility_meters", sa.Column("active_from", sa.String(7), nullable=True))
    if "active_to" not in cols:
        op.add_column("utility_meters", sa.Column("active_to", sa.String(7), nullable=True))


def downgrade() -> None:
    if "utility_meters" not in sa.inspect(op.get_bind()).get_table_names():
        return
    cols = _cols("utility_meters")
    if "active_to" in cols:
        op.drop_column("utility_meters", "active_to")
    if "active_from" in cols:
        op.drop_column("utility_meters", "active_from")
