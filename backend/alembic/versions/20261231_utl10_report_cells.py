"""水電統計及請款附件：utility_report_cells 與附件匯入（utl10，2026-12-31）

1. 建立 utility_report_cells（sheet、cell 唯一）。
2. 匯入 app/services/utility_report_template.xlsx 五張工作表的值與公式（表內已有資料則略過）。
2026 年的 Portal 值不在此寫入：第一次開啟報表時寫入，之後於抄表、帳單等存檔後更新。downgrade 僅刪表。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl10"
down_revision: Union[str, None] = "citem2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "utility_report_cells" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "utility_report_cells",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("sheet", sa.String(20), nullable=False),
            sa.Column("cell", sa.String(10), nullable=False),
            sa.Column("period", sa.String(7), nullable=True),
            sa.Column("formula", sa.Text, nullable=True),
            sa.Column("value_num", sa.Float, nullable=True),
            sa.Column("value_text", sa.Text, nullable=True),
            sa.Column("source", sa.String(12), nullable=False, server_default="attachment"),
            sa.Column("portal_num", sa.Float, nullable=True),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("updated_by", sa.String(120), nullable=True),
            sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("sheet", "cell", name="uq_utility_report_cell"),
        )
        op.create_index("ix_utility_report_cell_period", "utility_report_cells", ["period"])
    t = sa.table("utility_report_cells", *[sa.column(c) for c in ("sheet", "cell", "period", "formula", "value_num", "value_text", "source", "note")])
    if bind.execute(sa.select(sa.func.count()).select_from(t)).scalar() == 0:
        from app.services.utility_report_book import seed_rows
        op.bulk_insert(t, seed_rows())


def downgrade() -> None:
    op.drop_table("utility_report_cells")
