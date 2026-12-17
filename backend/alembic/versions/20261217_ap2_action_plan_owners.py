"""行動計劃：專案負責人改為多筆（ap2，2026-12-17）

新增 action_plan_item_owners（人員、執行項目）。
既有 action_plan_items.owner 字串會依「& 、 , ， /」與空白拆開，各建一筆（執行項目留空）。
downgrade 只刪除此表。
"""
import re
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "ap2"
down_revision: Union[str, None] = "ap1"
branch_labels = None
depends_on = None

_SPLIT = re.compile(r"[&、，,/\s]+")


def _split_people(raw):
    if not raw:
        return []
    cleaned = raw.replace("\n", " ")
    return [p for p in (x.strip() for x in _SPLIT.split(cleaned)) if p]


def upgrade() -> None:
    bind = op.get_bind()
    if "action_plan_item_owners" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "action_plan_item_owners",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("action_plan_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("person", sa.String(64), nullable=False),
        sa.Column("task", sa.String(200), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_action_plan_item_owners_item_id", "action_plan_item_owners", ["item_id"])

    items = sa.table(
        "action_plan_items",
        sa.column("id", sa.Integer), sa.column("owner", sa.Text),
    )
    owners = sa.table(
        "action_plan_item_owners",
        sa.column("item_id", sa.Integer), sa.column("person", sa.String),
        sa.column("task", sa.String), sa.column("sort_order", sa.Integer),
    )
    rows = bind.execute(sa.select(items.c.id, items.c.owner)).fetchall()
    payload = []
    for item_id, raw in rows:
        for idx, person in enumerate(_split_people(raw)):
            payload.append({"item_id": item_id, "person": person[:64], "task": None, "sort_order": idx})
    if payload:
        op.bulk_insert(owners, payload)


def downgrade() -> None:
    op.drop_index("ix_action_plan_item_owners_item_id", table_name="action_plan_item_owners")
    op.drop_table("action_plan_item_owners")
