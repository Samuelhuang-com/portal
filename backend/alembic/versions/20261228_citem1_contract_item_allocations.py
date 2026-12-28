"""contract_items 增加項目分攤欄位

Revision ID: citem1
Revises: pinsp1
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa

revision = "citem1"
down_revision = "pinsp1"
branch_labels = None
depends_on = None


def _has_column() -> bool:
    cols = sa.inspect(op.get_bind()).get_columns("contract_items")
    return any(c["name"] == "allocations" for c in cols)


def upgrade() -> None:
    if not _has_column():
        op.add_column("contract_items", sa.Column("allocations", sa.JSON(), nullable=True, comment="項目分攤"))


def downgrade() -> None:
    if _has_column():
        op.drop_column("contract_items", "allocations")
