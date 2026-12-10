#!/usr/bin/env python3
"""匯入 CPMS 充電樁 CSV（Period、能量（千瓦時））到 utility_ev_daily（充電椿 TAB）。

預設 dry-run：只列出與現有資料的差異。加 --confirm 才寫入。
解析與寫入邏輯與設定頁「同步充電樁」共用 app/services/utility_ev_sync.py。

用法（在 backend 目錄）：
  python scripts/utility_import_ev_csv.py --csv "C:\\path\\to\\file.csv"
  python scripts/utility_import_ev_csv.py --csv "C:\\path\\to\\file.csv" --confirm
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.database import SessionLocal  # noqa: E402
from app.services import utility_ev_sync as EVS  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--period", help="可選，YYYY-MM；若提供必須與 CSV 月份相符")
    ap.add_argument("--confirm", action="store_true", help="確認寫入（未加此參數只做 dry-run）")
    ap.add_argument("--user", default="cpms-import")
    a = ap.parse_args()

    with open(a.csv, "rb") as f:
        daily, skipped = EVS.parse_csv_text(EVS.decode_csv_bytes(f.read()))
    if skipped:
        print(f"略過 {len(skipped)} 列：{skipped[:10]}")
    if not daily:
        raise SystemExit("CSV 沒有任何有效資料列")
    period = EVS.derive_period(daily.keys(), a.period)

    db = SessionLocal()
    try:
        plan = EVS.build_plan(db, period, daily)
        print(f"期間 {period}：來源 {plan['days_in_source']} 天，月總度數 {plan['new_total']} kWh（Portal 現有 {plan['old_total']} kWh）")
        print(f"{'日期':<12}{'Portal現有':>12}{'來源':>12}  動作")
        for r in plan["rows"]:
            if r["action"] != "不變":
                print(f"{r['day']:<12}{'' if r['old'] is None else r['old']:>12}{'' if r['new'] is None else r['new']:>12}  {r['action']}")
        print("摘要：" + "、".join(f"{k} {v}" for k, v in plan["counts"].items()))
        if not a.confirm:
            print("\ndry-run，未寫入。確認無誤後加上 --confirm 執行。")
            return
        n = EVS.apply_daily(db, period, daily, f"CPMS CSV {os.path.basename(a.csv)}", a.user)
        print(f"\n已寫入 {n} 筆（{period}）。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
