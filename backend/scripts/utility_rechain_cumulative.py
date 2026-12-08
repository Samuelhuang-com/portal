"""
水電累計值一次性重算（2026-12-08）：依面值與錶頭最大值重算所有電錶的累計鏈。

用於修正「錶頭歸零未換算」之前已存錯的累計值（例：3-06 負用量）。
可重複執行；只改 cumulative_value，不改面值、勾選旗標與使用者輸入。

用法（backend 目錄）：
    python scripts/utility_rechain_cumulative.py            # 全部電錶
    python scripts/utility_rechain_cumulative.py --code 3-06 # 僅某電錶代碼包含該字串
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.database import SessionLocal  # noqa: E402
from app.models.utility import UtilityMeter, UtilityReading, UtilitySession  # noqa: E402
from app.services import utility_service as S  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default=None, help="只重算電錶代碼包含此字串者")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        q = db.query(UtilityMeter)
        if args.code:
            q = q.filter(UtilityMeter.code.contains(args.code))
        meters = q.all()
        for mt in meters:
            task = (db.query(UtilitySession.task_type)
                    .join(UtilityReading, UtilityReading.session_id == UtilitySession.id)
                    .filter(UtilityReading.meter_id == mt.id).first())
            if task is None:
                continue
            S.rechain_meter(db, mt, task[0], date(1900, 1, 1))
            print(f"重算 {mt.code}（{task[0]}）")
        # 累計值變動後，各月的讀數狀態（V-R）需重新驗證
        periods = sorted({p for (p,) in db.query(UtilitySession.period).distinct().all() if p})
        for p in periods:
            S.revalidate_readings(db, p)
        print(f"已重新驗證 {len(periods)} 個月份的讀數狀態。")
        db.commit()
        print(f"完成，共 {len(meters)} 支電錶檢查。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
