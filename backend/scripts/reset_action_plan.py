"""清空行動計劃資料（只動 action_plan_* 四類資料表，不動其他模組）。

用法（在 backend 目錄）：
    python scripts/reset_action_plan.py --confirm
不加 --confirm 只會列出將刪除的筆數，不會刪除。
刪除後請接著執行：python scripts/import_action_plan_seed.py --year 2027
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402

# 依外鍵相依順序由子到父刪除
TABLES = [
    "action_plan_change_logs",
    "action_plan_item_owners",
    "action_plan_item_months",
    "action_plan_items",
    "action_plan_versions",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm", action="store_true", help="確認執行刪除")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        counts = {t: db.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in TABLES}
        for t, n in counts.items():
            print(f"{t}: {n} 筆")
        if not args.confirm:
            print("未加 --confirm，未刪除任何資料。")
            return
        for t in TABLES:
            db.execute(text(f"DELETE FROM {t}"))
        db.commit()
        print("已清空。請接著執行 scripts/import_action_plan_seed.py --year 2027")
    finally:
        db.close()


if __name__ == "__main__":
    main()
