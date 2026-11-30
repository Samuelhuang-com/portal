"""商場與飯店水電管理：歷次月結版本表 utility_close_versions（2026-11-29）

Revision ID: utl2
Revises: utl1
Create Date: 2026-11-29

每次月結存一版快照，解鎖時記錄解鎖人與原因，供「月結與請款」頁比較歷次差異。
對應 app/models/utility.py UtilityCloseVersion。PostgreSQL 方言，冪等；只新增表。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "utl2"
down_revision: Union[str, None] = "utl1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "utility_close_versions" in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "utility_close_versions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True, comment="該次月結的計算結果快照（nodes）"),
        sa.Column("closed_by", sa.String(length=120), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("close_note", sa.Text(), nullable=True, comment="月結說明（選填）"),
        sa.Column("reopened_by", sa.String(length=120), nullable=True),
        sa.Column("reopened_at", sa.DateTime(), nullable=True),
        sa.Column("reopen_reason", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("period", "version_no", name="uq_utility_close_ver"),
    )
    op.create_index("ix_utility_close_ver_period", "utility_close_versions", ["period"])


def downgrade() -> None:
    if "utility_close_versions" in inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_utility_close_ver_period", table_name="utility_close_versions")
        op.drop_table("utility_close_versions")
