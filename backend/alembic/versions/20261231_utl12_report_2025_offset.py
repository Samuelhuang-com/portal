"""電費分析-請款附件：2025 年 2～12 月空調、專櫃電費改用當月度數（utl12，2026-12-31）

附件 AB54:AC64 引用上個月的度數（錯位一個月），改為當月；並重算這兩欄、公區電費（AA）與合計（第 65 列）。
downgrade 不還原資料。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl12"
down_revision: Union[str, None] = "utl11"
branch_labels = None
depends_on = None

WHY = "附件公式已修正：2025 年引用的度數錯位一個月"


def upgrade() -> None:
    from app.services.utility_report_book import Evaluator

    bind = op.get_bind()
    t = sa.table("utility_report_cells", *[sa.column(c) for c in ("sheet", "cell", "formula", "value_num", "value_text", "note")],
                 sa.column("updated_at", sa.DateTime))
    rows = bind.execute(sa.select(t.c.cell, t.c.formula, t.c.value_num, t.c.value_text).where(t.c.sheet == "power")).all()
    cells = {c: (f, n, x) for c, f, n, x in rows}
    if not cells:
        return

    def put(cell: str, **kw) -> None:
        bind.execute(t.update().where(t.c.sheet == "power", t.c.cell == cell).values(**kw, updated_at=sa.func.now()))

    for r in range(54, 65):
        q = r + 90
        for col, src in (("AB", "NOS"), ("AC", "GHM")):
            f = f'=IFERROR(({"+".join(f"{c}{q}" for c in src)})*U{r}/1.05,"")'
            cells[f"{col}{r}"] = (f, None, None)
            put(f"{col}{r}", formula=f, note=WHY)
    ev = Evaluator(cells, "power")
    for r in range(54, 66):
        for col in ("AA", "AB", "AC"):
            v = ev.value(f"{col}{r}")
            put(f"{col}{r}", value_num=None if isinstance(v, str) else v, value_text=v if isinstance(v, str) else None)


def downgrade() -> None:
    pass
