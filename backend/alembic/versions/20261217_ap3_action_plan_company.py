"""行動計劃：新增公司別欄位（ap3，2026-12-17）

action_plan_items 新增 company（VARCHAR 100，可空）。downgrade 移除此欄。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "ap3"
down_revision: Union[str, None] = "ap2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("action_plan_items")}
    if "company" not in cols:
        op.add_column("action_plan_items", sa.Column("company", sa.String(100), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("action_plan_items") as b:
        b.drop_column("company")
