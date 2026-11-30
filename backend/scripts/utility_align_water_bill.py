"""
台水計費（water_bill）讀數依全棟（building）校正（2026-11-30 裁示）。
背景：6、7 月台水讀數與全棟同一支錶的讀數錯位（飯店／商場／4F 對調），造成「讀數小於上次」。
規則：同一支水錶、同一抄表日，若兩任務都有讀數且不一致，以全棟為準，改寫台水讀數（面值與累計值），
      重新判定狀態，並寫入稽核紀錄。已月結期間略過；台水沒有對應全棟日期的讀數不動。

用法（backend 目錄）：
    python scripts/utility_align_water_bill.py            # 預覽
    python scripts/utility_align_water_bill.py --apply    # 實際寫入
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.database import SessionLocal  # noqa: E402
from app.models.utility import UtilityAuditLog, UtilityClose, UtilityMeter, UtilityReading, UtilitySession  # noqa: E402
from app.services import utility_service as S  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        closed = {c.period for c in db.query(UtilityClose).filter(UtilityClose.status == "closed").all()}
        water = db.query(UtilityMeter).filter(UtilityMeter.kind == "water").all()
        changed = skipped_closed = no_match = 0
        for mt in water:
            wb = (db.query(UtilityReading, UtilitySession)
                  .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
                  .filter(UtilityReading.meter_id == mt.id, UtilitySession.task_type == "water_bill").all())
            for rd, ss in wb:
                bd = (db.query(UtilityReading)
                      .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
                      .filter(UtilityReading.meter_id == mt.id, UtilitySession.task_type == "building",
                              UtilitySession.read_date == ss.read_date).first())
                if bd is None:
                    no_match += 1
                    continue
                if rd.face_value == bd.face_value and rd.cumulative_value == bd.cumulative_value:
                    continue
                if ss.period in closed:
                    skipped_closed += 1
                    print(f"略過已月結 {ss.period}：{mt.code} {ss.read_date}")
                    continue
                old = f"面值 {rd.face_value}／累計 {rd.cumulative_value}"
                new = f"面值 {bd.face_value}／累計 {bd.cumulative_value}"
                print(f"{mt.code} {mt.name}  {ss.read_date}  {old}  →  {new}")
                changed += 1
                if args.apply:
                    rd.face_value = bd.face_value
                    rd.cumulative_value = bd.cumulative_value
                    rd.source_ref = "依全棟校正（台水錯欄）"
                    rd.entered_by = "script:utility_align_water_bill"
                    rd.entered_at = datetime.now()
                    db.add(UtilityAuditLog(entity="reading", entity_id=str(rd.id), field="face_value",
                                           old_value=old, new_value=new,
                                           reason="台水讀數依全棟校正（6–7 月錯欄）",
                                           user_name="script:utility_align_water_bill"))
        if args.apply:
            db.flush()
            # 重新判定狀態（同一抄表類別內比對前一筆）
            for mt in water:
                for rd, ss in (db.query(UtilityReading, UtilitySession)
                               .join(UtilitySession, UtilitySession.id == UtilityReading.session_id)
                               .filter(UtilityReading.meter_id == mt.id, UtilitySession.task_type == "water_bill").all()):
                    if ss.period in closed:
                        continue
                    params = S.get_params(db, ss.period)
                    st, codes = S.evaluate_reading(db, mt, ss, rd, params)
                    rd.status = st
                    rd.warn_codes = ",".join(codes) or None
            db.commit()
            print(f"已寫入：校正 {changed} 格；略過已月結 {skipped_closed} 格；無對應全棟日期 {no_match} 格")
        else:
            db.rollback()
            print(f"預覽：將校正 {changed} 格；略過已月結 {skipped_closed} 格；無對應全棟日期 {no_match} 格（未寫入，加 --apply 才會寫入）")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
