"""商場／全棟週期巡檢：periodic_insp_batch、periodic_insp_item、periodic_insp_worklog（pinsp1，2026-12-25）

Revision ID: pinsp1
Revises: reqf1

後端啟動時的 create_all 可能已先建表；checkfirst 讓本 migration 可重跑。
"""
from typing import Union

from alembic import op

revision: str = "pinsp1"
down_revision: Union[str, None] = "reqf1"
branch_labels = None
depends_on = None


def _tables():
    from app.models.periodic_inspection import PeriodicInspBatch, PeriodicInspItem, PeriodicInspWorklog
    return [PeriodicInspBatch.__table__, PeriodicInspItem.__table__, PeriodicInspWorklog.__table__]


def upgrade() -> None:
    bind = op.get_bind()
    for t in _tables():
        t.create(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    for t in reversed(_tables()):
        t.drop(bind, checkfirst=True)
