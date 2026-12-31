"""週期附加設定：可預開月數（週採資料庫，2026-12-31）

Revision ID: cpcyc1
Revises: cpstk8
Create Date: 2026-12-31

新增 cycle_purchase_cycle_settings。可重複執行（啟動時 create_all 可能已建好）。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "cpcyc1"
down_revision: Union[str, None] = "cpstk8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not inspect(op.get_bind()).has_table("cycle_purchase_cycle_settings"):
        op.create_table(
            "cycle_purchase_cycle_settings",
            sa.Column("cycle_id", sa.Integer(),
                      sa.ForeignKey("cycle_purchase_cycles.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("budget_months_ahead", sa.Integer(), nullable=False,
                      comment="可預開月數：本月之後最多可選幾個月的預算期別"),
        )


def downgrade() -> None:
    op.drop_table("cycle_purchase_cycle_settings")
