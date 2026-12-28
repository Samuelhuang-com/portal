"""合約月結 contract_settlements

Revision ID: citem2
Revises: citem1
Create Date: 2026-12-28

後端啟動時的 create_all 可能已先建表；checkfirst 讓本 migration 可重跑。
"""
from alembic import op

revision = "citem2"
down_revision = "citem1"
branch_labels = None
depends_on = None


def _table():
    from app.models.contract import ContractSettlement
    return ContractSettlement.__table__


def upgrade() -> None:
    _table().create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    _table().drop(op.get_bind(), checkfirst=True)
