"""2026 水電分析六張表的常數（utl8，2026-12-09）

寫入 utility_params（生效 2026-01，可重複執行，已存在者略過）：
  tax_factor        含稅係數 1.05（原表 ×1.05）
  water_basic_fee   水費基本費 1273 元（原表「基本費:1273元」）
其餘常數 water_kpo_price 25.5、ext_price_base_station 7.17、ev_price 6.13 已由既有參數提供，不重複寫入。
downgrade 只刪除本次新增的兩筆。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "utl8"
down_revision: Union[str, None] = "utl7"
branch_labels = None
depends_on = None

_ROWS = [
    ("tax_factor", 1.05, "含稅係數（2026 水電分析：未稅×1.05）"),
    ("water_basic_fee", 1273, "水費基本費（元，2026 水費分析）"),
]


def upgrade() -> None:
    bind = op.get_bind()
    for key, val, label in _ROWS:
        exists = bind.execute(sa.text(
            "SELECT 1 FROM utility_params WHERE key = :k AND effective_from = '2026-01'"),
            {"k": key}).first()
        if exists is None:
            bind.execute(sa.text(
                "INSERT INTO utility_params (key, effective_from, value_num, label, source_ref, updated_by) "
                "VALUES (:k, '2026-01', :v, :l, '2026水電費用統計及請款單.xlsx', 'migration-utl8')"),
                {"k": key, "v": val, "l": label})


def downgrade() -> None:
    bind = op.get_bind()
    for key, _val, _label in _ROWS:
        bind.execute(sa.text(
            "DELETE FROM utility_params WHERE key = :k AND effective_from = '2026-01' "
            "AND updated_by = 'migration-utl8'"), {"k": key})
