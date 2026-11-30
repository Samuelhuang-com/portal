"""
移除「專櫃季節加抄」（task_type=tenant_mid）的抄表資料（2026-11-30 裁示：不納入計費與分析）。
讀數與抄表日會刪除，並寫入稽核紀錄（utility_audit_logs）。已月結期間略過，不刪除。

用法（backend 目錄）：
    python scripts/utility_purge_tenant_mid.py           # 預覽，不寫入
    python scripts/utility_purge_tenant_mid.py --apply   # 實際刪除
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.database import SessionLocal  # noqa: E402
from app.models.utility import UtilityAuditLog, UtilityClose, UtilityReading, UtilitySession  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="實際刪除（未加則只預覽）")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        sessions = (db.query(UtilitySession).filter(UtilitySession.task_type == "tenant_mid")
                    .order_by(UtilitySession.period, UtilitySession.read_date).all())
        closed = {c.period for c in db.query(UtilityClose).filter(UtilityClose.status == "closed").all()}
        by_period: dict[str, list[UtilitySession]] = defaultdict(list)
        for s in sessions:
            by_period[s.period].append(s)
        n_sessions = n_readings = 0
        skipped = []
        for period in sorted(by_period):
            if period in closed:
                skipped.append(period)
                continue
            for s in by_period[period]:
                q = db.query(UtilityReading).filter(UtilityReading.session_id == s.id)
                n = q.count()
                n_sessions += 1
                n_readings += n
                print(f"{period}  {s.read_date}  讀數 {n} 筆  (session #{s.id})")
                if args.apply:
                    q.delete(synchronize_session=False)
                    db.add(UtilityAuditLog(
                        entity="session", entity_id=f"tenant_mid@{s.read_date.isoformat()}", field="delete",
                        old_value=f"{n} 筆讀數", new_value=None,
                        reason="移除專櫃季節加抄（不納入計費與分析）", user_name="script:utility_purge_tenant_mid"))
                    db.delete(s)
        if skipped:
            print("略過已月結期間（不刪除）：", ", ".join(skipped))
        if args.apply:
            db.commit()
            print(f"已刪除：{n_sessions} 個抄表日、{n_readings} 筆讀數")
        else:
            db.rollback()
            print(f"預覽：將刪除 {n_sessions} 個抄表日、{n_readings} 筆讀數（未寫入，加 --apply 才會刪除）")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
