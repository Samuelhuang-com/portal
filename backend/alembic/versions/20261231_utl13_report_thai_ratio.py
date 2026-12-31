"""請款附件：2025、2026 年 1、2 月的空調用電比、專櫃用水比加上泰市場（utl13，2026-12-31）

電費分析 V143、V144、V161、V162 與水費分析 G53、G54、G70、G71 漏加泰市場；改為與 3 月以後相同，
並重算這 8 格與水費分析的公共用水比（I 欄）。downgrade 不還原資料。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl13"
down_revision: Union[str, None] = "utl12"
branch_labels = None
depends_on = None

FIXES = {
    "power": ({f"V{r}": f'=IFERROR((N{r}+O{r}+S{r})/D{r},"")' for r in (143, 144, 161, 162)}, (), "空調用電比漏加泰市場"),
    "water": ({f"G{r}": f'=IFERROR((E{r}+F{r})/C{r},"")' for r in (53, 54, 70, 71)}, ("I53", "I54", "I70", "I71"), "專櫃用水比漏加泰市場"),
}


def upgrade() -> None:
    from app.services.utility_report_book import Evaluator

    bind = op.get_bind()
    t = sa.table("utility_report_cells", *[sa.column(c) for c in ("sheet", "cell", "formula", "value_num", "value_text", "note")],
                 sa.column("updated_at", sa.DateTime))
    for sheet, (formulas, also, why) in FIXES.items():
        rows = bind.execute(sa.select(t.c.cell, t.c.formula, t.c.value_num, t.c.value_text).where(t.c.sheet == sheet)).all()
        cells = {c: (f, n, x) for c, f, n, x in rows}
        if not cells:
            continue
        cells.update({c: (f, None, None) for c, f in formulas.items()})
        ev = Evaluator(cells, sheet)
        for c in (*formulas, *also):
            v = ev.value(c)
            kw = {"formula": formulas[c], "note": f"附件公式已修正：{why}"} if c in formulas else {}
            bind.execute(t.update().where(t.c.sheet == sheet, t.c.cell == c).values(
                value_num=None if isinstance(v, str) else v, value_text=v if isinstance(v, str) else None, updated_at=sa.func.now(), **kw))


def downgrade() -> None:
    pass
