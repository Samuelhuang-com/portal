"""電費分析-請款附件：發票張數改用正確數字（utl11，2026-12-31）

附件「電費分析」2025、2026 年的發票張數（Y 欄）與泰市場張數（Z 欄）照抄 2024 年：
1. 2026 年 Y 欄：改用每月輸入的發票張數（invoice_count），之後存檔自動更新。
2. 2025 年 Y 欄：改用附件「水費分析」2025 年同月數字。
3. 2025、2026 年 Z 欄：清空。
只改仍為附件值的格，手動輸入過的不動。沒有公式引用這兩欄。downgrade 不還原資料。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl11"
down_revision: Union[str, None] = "utl10"
branch_labels = None
depends_on = None

INVOICES_2025 = ("21918+1497", "18971+1385", "23575+1565", "20977+1515", "23660+1648", "21999+1381",
                 "23010+786", "26528+1799", "23786+1844", "23566+1186", "23468+1299", "24265+1441")
WHY = "附件公式已修正：發票張數照抄 2024 年，改用水費分析 2025 年數字"


def upgrade() -> None:
    bind = op.get_bind()
    cols = ("sheet", "cell", "period", "formula", "value_num", "value_text", "source", "portal_num", "note")
    t = sa.table("utility_report_cells", *[sa.column(c) for c in cols], sa.column("updated_at", sa.DateTime))
    i = sa.table("utility_monthly_inputs", *[sa.column(c) for c in ("period", "key", "value_num")])
    rows = {c: (src, num) for c, src, num in bind.execute(sa.select(t.c.cell, t.c.source, t.c.value_num).where(t.c.sheet == "power"))}
    if not rows:
        return

    def put(cell: str, **kw) -> None:
        kw["updated_at"] = sa.func.now()
        if cell not in rows:
            bind.execute(t.insert().values(sheet="power", cell=cell, **{"source": "attachment", **kw}))
        elif rows[cell][0] == "attachment":
            bind.execute(t.update().where(t.c.sheet == "power", t.c.cell == cell).values(**kw))

    for k, f in enumerate(INVOICES_2025):
        put(f"Y{53 + k}", formula=f"={f}", value_num=float(sum(map(int, f.split("+")))), value_text=None, note=WHY)
    for r in (*range(55, 62), *range(72, 79)):
        put(f"Z{r}", formula=None, value_num=None, value_text=None)
    inv = dict(bind.execute(sa.select(i.c.period, i.c.value_num).where(i.c.key == "invoice_count", i.c.period.like("2026-%"))).all())
    for m in range(1, 13):
        cell, p = f"Y{69 + m}", f"2026-{m:02d}"
        old = rows.get(cell, (None, None))[1]
        if inv.get(p) is not None:
            new = float(inv[p])
            put(cell, period=p, formula=None, value_num=new, value_text=None, source="portal", portal_num=new,
                note=f"原附件值 {old:,.2f}" if old is not None and abs(old - new) > 0.5 else None)
        elif cell in rows:
            put(cell, period=p)


def downgrade() -> None:
    pass
