"""
水電抄表：修正「上年 12 月」被匯入成「當年 12 月」的抄表日（2026-12-28）。

原因：utility_import_excel_period.py 匯入 1 月份時，上月起算日用了當年份，
例如 2025-12-25 的讀數被存成 2026-12-25（期別仍是 2025-12），
造成 2026-12 抄表工作台輸入 12/25 後看不到資料。

做法：
  1. 2026-12-28 之後在這些場次上被覆蓋的讀數，依異動紀錄改回原值
  2. 抄表日改回上一年
  3. 重算受影響電錶的累計值並重新驗證

用法（backend 目錄）：
    py -3.11 scripts\\utility_fix_prev_dec_sessions.py           # 只預覽，不寫入
    py -3.11 scripts\\utility_fix_prev_dec_sessions.py --apply   # 確認後寫入（請先備份）
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.database import SessionLocal, engine  # noqa: E402
from app.models.utility import UtilityAuditLog, UtilityMeter, UtilityReading, UtilitySession  # noqa: E402
from app.services import utility_service as S  # noqa: E402

OVERWRITE_SINCE = datetime(2026, 12, 28)
USER = "資料修正腳本"


def is_wrong(s: UtilitySession) -> bool:
    return (s.period.endswith("-12") and s.read_date.month == 12
            and s.read_date.year == int(s.period[:4]) + 1)


def run(db) -> int:
    """在目前的交易中修正（不 commit），回傳處理的場次數。"""
    fixed, affected = 0, {}   # affected：{(meter_id, task_type): 起算日}
    before: dict[int, object] = {}
    for s in db.query(UtilitySession).order_by(UtilitySession.task_type, UtilitySession.read_date).all():
        if not is_wrong(s):
            continue
        old_date, new_date = s.read_date, s.read_date.replace(year=s.read_date.year - 1)
        if db.query(UtilitySession).filter(UtilitySession.task_type == s.task_type,
                                           UtilitySession.read_date == new_date).first():
            print(f"略過 {s.task_type} {old_date}：{new_date} 已有另一筆場次，需人工確認")
            continue
        print(f"{s.task_type}：抄表日 {old_date} → {new_date}（期別 {s.period}）")
        for rd in db.query(UtilityReading).filter(UtilityReading.session_id == s.id).all():
            mt = db.get(UtilityMeter, rd.meter_id)
            affected[(mt.id, s.task_type)] = new_date
            for r in db.query(UtilityReading).filter(UtilityReading.meter_id == mt.id).all():
                before.setdefault(r.id, S.f(r.cumulative_value))
            log = (db.query(UtilityAuditLog)
                   .filter(UtilityAuditLog.entity == "reading", UtilityAuditLog.entity_id == str(rd.id),
                           UtilityAuditLog.field == "face_value", UtilityAuditLog.at >= OVERWRITE_SINCE)
                   .order_by(UtilityAuditLog.id).first())
            if log is not None and log.old_value is not None:
                original = float(log.old_value)
                if S.f(rd.face_value) != original:
                    print(f"  {mt.code}：讀數 {S.f(rd.face_value)} 改回 {original}")
                    S.audit(db, "reading", rd.id, "face_value", S.f(rd.face_value), original, "改回被覆蓋前的原值", USER)
                    rd.face_value = original
            elif rd.entered_at and rd.entered_at >= OVERWRITE_SINCE:
                print(f"  注意：{mt.code} 有一筆 {rd.entered_at:%m-%d %H:%M} 輸入的讀數 {S.f(rd.face_value)}，"
                      f"會一起移到 {new_date}，請確認")
        S.audit(db, "session", f"{s.task_type}@{old_date}", "read_date", old_date.isoformat(), new_date.isoformat(),
                "匯入年份錯誤修正", USER)
        s.read_date = new_date
        fixed += 1
    db.flush()
    for (mid, task), start in affected.items():
        S.rechain_meter(db, db.get(UtilityMeter, mid), task, start)
    if fixed:
        for p in sorted({p for (p,) in db.query(UtilitySession.period).distinct().all() if p}):
            S.revalidate_readings(db, p)
    db.flush()
    changed = [(rid, old) for rid, old in before.items() if S.f(db.get(UtilityReading, rid).cumulative_value) != old]
    print(f"場次 {fixed} 筆；累計值有變動的讀數 {len(changed)} 筆")
    for rid, old in changed[:40]:
        rd = db.get(UtilityReading, rid)
        ss = db.get(UtilitySession, rd.session_id)
        print(f"  {db.get(UtilityMeter, rd.meter_id).code} {ss.read_date}：累計 {old} → {S.f(rd.cumulative_value)}")
    return fixed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="寫入資料庫（預設只預覽）")
    args = ap.parse_args()
    engine.echo = False
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    db = SessionLocal()
    try:
        run(db)
        if args.apply:
            db.commit()
            print("已寫入。")
        else:
            db.rollback()
            print("僅預覽，未寫入。確認無誤後加上 --apply 執行。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
