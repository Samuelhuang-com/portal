"""營業與其他資料項目表（utl9，2026-12-09）

新增 utility_input_items：項目名稱覆寫、顯示順序、使用者新增的項目（custom:*）。
預設項目由 app 在第一次讀取時補齊（S.INPUT_FIELDS），此遷移只建表。
downgrade 會刪除此表。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl9"
down_revision: Union[str, None] = "utl8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = sa.inspect(bind).get_table_names()
    if "utility_input_items" in existing:
        return
    op.create_table(
        "utility_input_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(60), nullable=False, unique=True),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("default_label", sa.String(120), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_custom", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(120), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("utility_input_items")
