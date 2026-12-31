"""泰市場請款度數改用校正後（2026-12-31 Samuel 同意）。

2026-01～10 的「人工覆寫：泰市場請款度數」（override.thai_kwh）存的是未校正的原始度數；清空覆寫值後，
計算引擎改用校正後度數（與 2026-11 一致），商場與飯店電費會跟著變。已月結的月份不動。

用法（backend 目錄）：
    python scripts/utility_thai_use_calibrated.py            # 只列出前後差異，不寫入
    python scripts/utility_thai_use_calibrated.py --apply    # 寫入，並留下異動紀錄（原值可由紀錄還原）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")

from app.core.database import SessionLocal  # noqa: E402
from app.models.utility import UtilityAuditLog, UtilityClose, UtilityMonthlyInput  # noqa: E402
from app.services import utility_calc_service as calc  # noqa: E402
from app.services import utility_report_book as RB  # noqa: E402
from app.services import utility_service as S  # noqa: E402

KEY = "override.thai_kwh"
PERIODS = [f"2026-{m:02d}" for m in range(1, 11)]


def main(apply: bool) -> None:
    db = SessionLocal()
    try:
        closed = {c.period for c in db.query(UtilityClose).filter(UtilityClose.status == "closed")}
        print("月份      覆寫值 → 校正後    商場電費 → 新值              飯店電費 → 新值")
        n = 0
        for r in db.query(UtilityMonthlyInput).filter(UtilityMonthlyInput.key == KEY, UtilityMonthlyInput.period.in_(PERIODS)).order_by(UtilityMonthlyInput.period):
            if r.value_num is None:
                continue
            if r.period in closed:
                print(f"{r.period}  已月結，略過")
                continue
            ci = S.build_calc_input(db, r.period)
            old = calc.calculate(ci)
            ci.inputs = {k: v for k, v in ci.inputs.items() if k != KEY}
            new = calc.calculate(ci)
            v = lambda d, k: d[k].value or 0  # noqa: E731
            print(f"{r.period}  {float(r.value_num):>8,.0f} → {v(new, 'b.thai'):>8,.0f}  "
                  f"{v(old, 'fee.mall'):>11,.0f} → {v(new, 'fee.mall'):>11,.0f}  {v(old, 'fee.hotel'):>11,.0f} → {v(new, 'fee.hotel'):>11,.0f}")
            n += 1
            if apply:
                db.add(UtilityAuditLog(entity="input", entity_id=r.period, field=KEY, old_value=str(r.value_num), new_value=None,
                                       reason="泰市場請款度數改用校正後", user_name="utility_thai_use_calibrated"))
                r.value_num = None
        if apply:
            db.commit()
            RB.ensure_ready(db)   # 把變動寫進報表資料庫（utility_report_cells）
        print(f"{'已更新' if apply else '試算（未寫入）'} {n} 個月")
    finally:
        db.close()


if __name__ == "__main__":
    main("--apply" in sys.argv[1:])
