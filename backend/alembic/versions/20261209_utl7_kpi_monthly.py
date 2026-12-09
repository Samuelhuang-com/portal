"""飯店商場電費指標總表：utility_kpi_monthly 與 2019–2025 匯入（utl7，2026-12-09）

1. 建立 utility_kpi_monthly（year、month 唯一；data 為 JSON）。
2. 匯入 app/services/utility_kpi_seed.json 內 2019/9～2025/12 共 76 個月的 Excel 快取值（可重複執行，已存在者略過）。
2026 不匯入：由計算引擎即時算出，月結後以月結快照為準。downgrade 僅刪表。
"""
import json
from pathlib import Path
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl7"
down_revision: Union[str, None] = "utl6"
branch_labels = None
depends_on = None

_SEED = Path(__file__).resolve().parents[2] / "app" / "services" / "utility_kpi_seed.json"


def upgrade() -> None:
    bind = op.get_bind()
    if "utility_kpi_monthly" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "utility_kpi_monthly",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("year", sa.Integer, nullable=False),
            sa.Column("month", sa.Integer, nullable=False),
            sa.Column("data", sa.JSON, nullable=False),
            sa.Column("source", sa.String(60), nullable=False, server_default="excel-import"),
            sa.UniqueConstraint("year", "month", name="uq_kpi_year_month"),
        )
    seed = json.loads(_SEED.read_text(encoding="utf-8"))
    for r in seed["rows"]:
        exists = bind.execute(sa.text(
            "SELECT 1 FROM utility_kpi_monthly WHERE year = :y AND month = :m"),
            {"y": r["year"], "m": r["month"]}).first()
        if exists is None:
            bind.execute(sa.text(
                "INSERT INTO utility_kpi_monthly (year, month, data, source) VALUES (:y, :m, CAST(:d AS JSON), 'excel-import')"),
                {"y": r["year"], "m": r["month"], "d": json.dumps(r["data"], ensure_ascii=False)})


def downgrade() -> None:
    op.drop_table("utility_kpi_monthly")
