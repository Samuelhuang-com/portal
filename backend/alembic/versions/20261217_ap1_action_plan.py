"""行動計劃模組資料表（ap1，2026-12-17）

新增 action_plan_versions / action_plan_items / action_plan_item_months / action_plan_change_logs。
downgrade 會刪除這四張表。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "ap1"
down_revision: Union[str, None] = "utl9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = sa.inspect(bind).get_table_names()
    if "action_plan_versions" in existing:
        return
    op.create_table(
        "action_plan_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("plan_year", sa.Integer(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("based_on_version_id", sa.Integer(), sa.ForeignKey("action_plan_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("published_by", sa.String(64), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("plan_year", "version_no", name="uq_action_plan_version_no"),
    )
    op.create_index("ix_action_plan_versions_plan_year", "action_plan_versions", ["plan_year"])

    op.create_table(
        "action_plan_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("action_plan_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_key", sa.String(64), nullable=False),
        sa.Column("section", sa.String(20), nullable=False),
        sa.Column("item_no", sa.String(16), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("weight", sa.String(16), nullable=True),
        sa.Column("need_dept", sa.String(64), nullable=True),
        sa.Column("vendor", sa.String(128), nullable=True),
        sa.Column("approval_date", sa.String(32), nullable=True),
        sa.Column("owner", sa.String(128), nullable=True),
        sa.Column("members", sa.Text(), nullable=True),
        sa.Column("owner_dept", sa.String(64), nullable=True),
        sa.Column("remark", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("version_id", "item_key", name="uq_action_plan_item_key"),
    )
    op.create_index("ix_action_plan_items_version_id", "action_plan_items", ["version_id"])

    op.create_table(
        "action_plan_item_months",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("action_plan_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ym", sa.String(7), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.UniqueConstraint("item_id", "ym", name="uq_action_plan_item_month"),
    )
    op.create_index("ix_action_plan_item_months_item_id", "action_plan_item_months", ["item_id"])
    op.create_index("ix_action_plan_item_month_ym", "action_plan_item_months", ["ym"])

    op.create_table(
        "action_plan_change_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("action_plan_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_key", sa.String(64), nullable=False),
        sa.Column("field", sa.String(64), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("dept", sa.String(64), nullable=True),
        sa.Column("changed_by", sa.String(64), nullable=True),
        sa.Column("changed_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_action_plan_change_logs_version_id", "action_plan_change_logs", ["version_id"])


def downgrade() -> None:
    op.drop_table("action_plan_change_logs")
    op.drop_table("action_plan_item_months")
    op.drop_table("action_plan_items")
    op.drop_table("action_plan_versions")
